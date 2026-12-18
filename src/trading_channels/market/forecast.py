"""Engine dự báo vĩ mô 4 tháng có kiểm chứng.

Mỗi tháng (phiên đầu tháng) engine phát hành một "bản dự báo" cho từng chuỗi: đường trung vị và các
dải 10/25/75/90% cho 84 phiên tới (khoảng 4 tháng). Bản dự báo chỉ dùng dữ liệu tới ngày phát hành,
và một khi đã phát hành thật thì được đóng băng trong sổ `data/forecasts/ledger.json`, không tính lại.
Sau đó giá thực tế được so với bản dự báo từng phiên: lệch bao nhiêu so với trung vị, có nằm trong
dải hay không. Các bản trước ngày phát hành thật đầu tiên được dựng lại theo cùng quy tắc
(walk-forward), ghi rõ là "dựng lại".

Mô hình cố ý đơn giản, để dễ kiểm chứng:
- giá, chỉ số, tỷ giá: bước ngẫu nhiên trên log giá, xu hướng bằng nửa lợi nhuận trung bình 5 năm,
  độ rộng dải lấy từ phân phối lợi nhuận h phiên trong 5 năm, co giãn theo biến động gần đây (EWMA);
- lãi suất, lợi suất: thay đổi theo điểm %, không giả định xu hướng;
- VIX: quay về mức trung bình (AR(1) trên log), vì VIX không đi mãi một chiều.

Sau đó độ rộng dải được hiệu chỉnh theo kết quả thật của các bản cũ đã kết thúc trước ngày phát hành
(conformal): nếu dải trước đây quá hẹp thì nới ra, quá rộng thì thu lại.

Ngoài dải, mỗi bản còn có một "đường đỏ": dự báo điểm của mô hình có sai số thấp nhất trong các bản cũ
đã kết thúc trước ngày phát hành, chọn trong vài mô hình đơn giản (giữ nguyên giá, trung vị, động lượng
6 tháng, quay về SMA200). Việc chọn chỉ dùng quá khứ nên không nhìn trước.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import guard

QS = (0.10, 0.25, 0.50, 0.75, 0.90)
H_TRADING = 84      # khoảng 4 tháng phiên giao dịch
H_CALENDAR = 122    # tiền số giao dịch cả tuần


@dataclass
class SeriesSpec:
    key: str
    name: str
    kind: str = "price"   # price | rate | vol
    unit: str = ""
    daily_calendar: bool = False   # True: giao dịch mọi ngày (tiền số)


SPECS: dict[str, SeriesSpec] = {s.key: s for s in [
    SeriesSpec("VNINDEX", "Chỉ số đại diện Việt Nam", unit="điểm"),
    SeriesSpec("XAUUSD", "Vàng XAUUSD", unit="USD/oz"),
    SeriesSpec("GLD", "Vàng (quỹ GLD)", unit="USD"),
    SeriesSpec("SPY", "S&P 500 (SPY)", unit="USD"),
    SeriesSpec("EEM", "Thị trường mới nổi (EEM)", unit="USD"),
    SeriesSpec("USDVND", "Tỷ giá USD/VND", unit="đồng"),
    SeriesSpec("DXY", "Chỉ số USD (DXY)", unit="điểm"),
    SeriesSpec("US10Y", "Lợi suất Mỹ 10 năm", kind="rate", unit="%"),
    SeriesSpec("REAL10Y", "Lợi suất thực 10 năm", kind="rate", unit="%"),
    SeriesSpec("BREAKEVEN", "Lạm phát kỳ vọng 10 năm", kind="rate", unit="%"),
    SeriesSpec("FEDFUNDS", "Lãi suất Fed", kind="rate", unit="%"),
    SeriesSpec("OIL", "Dầu WTI", unit="USD/thùng"),
    SeriesSpec("VIX", "VIX", kind="vol", unit="điểm"),
    SeriesSpec("BTC", "Bitcoin", unit="USD", daily_calendar=True),
]}


def _clean(s: pd.Series) -> pd.Series:
    s = s.dropna().astype(float)
    s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s[s > 0] if (s > 0).mean() > 0.99 else s


def _horizon_changes(x: pd.Series, H: int) -> np.ndarray:
    """Ma trận (số cửa sổ, H): thay đổi tích luỹ 1..H bước của chuỗi x (log giá hoặc mức lãi suất)."""
    v = x.to_numpy()
    n = len(v) - H
    if n < 50:
        raise ValueError("chuỗi quá ngắn để dựng phân phối")
    idx = np.arange(n)[:, None] + np.arange(1, H + 1)[None, :]
    return v[idx] - v[:n, None]


def issue(series: pd.Series, spec: SeriesSpec, asof: pd.Timestamp | None = None, lookback_years: int = 5) -> dict:
    """Phát hành một bản dự báo chỉ bằng dữ liệu tới ngày `asof` (gồm cả ngày đó)."""
    s = _clean(series)
    if asof is not None:
        s = s[s.index <= asof]
    H = H_CALENDAR if spec.daily_calendar else H_TRADING
    hist = s[s.index > s.index[-1] - pd.DateOffset(years=lookback_years)]
    last = float(s.iloc[-1])
    h = np.arange(1, H + 1)
    if spec.kind == "rate":
        x = hist
        ch = _horizon_changes(x, H)
        ch = ch - ch.mean(axis=0)
        d1 = x.diff().dropna()
        scale = _vol_scale(d1)
        qs = np.quantile(ch, QS, axis=0) * scale
        paths = last + qs
        center_note = "không giả định xu hướng"
    elif spec.kind == "vol":
        x = np.log(hist)
        m = float(x.mean())
        y, xl = x.iloc[1:].to_numpy() - m, x.iloc[:-1].to_numpy() - m
        phi = float(np.clip((xl @ y) / (xl @ xl), 0.0, 0.999))
        center = m + (np.log(last) - m) * phi ** h
        ch = _horizon_changes(x, H)
        ch = ch - ch.mean(axis=0)
        # Phần dao động quanh đường quay về trung bình: trừ phần quay về đã có trong mẫu lịch sử.
        qs = np.quantile(ch, QS, axis=0) * 0.8
        paths = np.exp(center[None, :] + qs - np.quantile(ch, 0.5, axis=0)[None, :])
        center_note = f"quay về mức trung bình 5 năm ({np.exp(m):.1f}), hệ số {phi:.3f} mỗi phiên"
    else:
        x = np.log(hist)
        r = x.diff().dropna()
        mu = 0.5 * float(r.mean())
        ch = _horizon_changes(x, H)
        ch = ch - ch.mean(axis=0)
        scale = _vol_scale(r)
        qs = np.quantile(ch, QS, axis=0) * scale
        paths = last * np.exp(mu * h[None, :] + qs)
        center_note = f"xu hướng {mu * 252 * 100:+.1f}%/năm (nửa mức 5 năm qua)"
    paths = np.maximum.accumulate(paths, axis=0)  # giữ thứ tự q10 <= ... <= q90
    freq = "D" if spec.daily_calendar else "B"
    dates = pd.date_range(s.index[-1] + pd.Timedelta(days=1), periods=H, freq=freq)
    prob_up = None
    if spec.kind == "price":
        end = mu * H + ch[:, -1] * scale
        prob_up = round(float((end > 0).mean()), 3)
    return {
        "issued": s.index[-1].strftime("%Y-%m-%d"), "last": round(last, 4), "horizon": H, "kind": spec.kind,
        "note": center_note, "prob_up": prob_up,
        "path": [[d.strftime("%Y-%m-%d"), *[round(float(v), 4) for v in paths[:, i]]] for i, d in enumerate(dates)],
    }


POINT_MODELS = {
    "giu_nguyen": "Giữ nguyên giá",
    "trung_vi": "Trung vị của dải",
    "dong_luong": "Động lượng 6 tháng",
    "ve_sma200": "Quay về SMA200",
    "yeu_to": "Mô hình yếu tố (RSI, lãi suất, đô la, hàng hoá, rủi ro)",
    "ket_hop": "Kết hợp đều 5 mô hình",
}


def point_paths(series: pd.Series, spec: SeriesSpec, fc: dict, extra=None) -> dict[str, list[float]]:
    """Dự báo điểm của từng mô hình đơn giản, chỉ dùng dữ liệu tới ngày phát hành của `fc`."""
    s = _clean(series)
    s = s[s.index <= pd.Timestamp(fc["issued"])]
    H, last = fc["horizon"], float(fc["last"])
    i = np.arange(1, H + 1)
    additive = spec.kind == "rate"
    look = 126 if not spec.daily_calendar else 182
    past = float(s.iloc[-look - 1]) if len(s) > look else float(s.iloc[0])
    target = float(s.iloc[-(260 if spec.daily_calendar else 200):].mean())
    if additive:
        mom = last + 0.5 * (last - past) / look * i
        rev = last + 0.5 * (target - last) * i / H
    else:
        mom = last * np.exp(0.5 * np.log(last / past) / look * i)
        rev = last * np.exp(0.5 * np.log(target / last) * i / H)
    out = {
        "giu_nguyen": np.full(H, last),
        "trung_vi": np.array([r[3] for r in fc["path"]], dtype=float),
        "dong_luong": mom,
        "ve_sma200": rev,
    }
    res = {k: [round(float(v), 4) for v in arr] for k, arr in out.items()}
    if extra is not None:
        # extra là một mô hình yếu tố, hoặc một dict {biến thể: mô hình} để engine tự chọn theo sai số quá khứ
        provs = extra if isinstance(extra, dict) else {"yeu_to": extra}
        for name, prov in provs.items():
            p = prov(pd.Timestamp(fc["issued"]), last, H)
            if p is not None and len(p) == H:
                res[name if name == "yeu_to" else f"yt_{name}"] = p
    return res


def add_factor(fc: dict, past: list[dict], known: pd.Series, additive: bool, recent: int = 24, min_n: int = 6) -> None:
    """Đặt đường yếu tố (yeu_to) và đường kết hợp (ket_hop) vào fc["points"].

    Có nhiều biến thể yt_*: chọn biến thể sai ít nhất trên tối đa 24 bản cũ đã xong trước ngày phát hành
    (cùng cách chọn đường đỏ, không nhìn trước). Chưa đủ 6 bản thì dùng biến thể đầu tiên.
    """
    pts = fc["points"]
    var = [k for k in pts if k.startswith("yt_")]
    if var and "yeu_to" not in pts:
        asof = pd.Timestamp(fc["issued"])
        errs: dict[str, list[float]] = {k: [] for k in var}
        done = []
        for v in past:
            if pd.Timestamp(v["issued"]) >= asof or any(k not in v.get("points", {}) for k in var):
                continue
            ck = compare(v, known)
            if ck.get("done"):
                done.append((v, ck))
        for v, ck in done[-recent:]:
            for k in var:
                errs[k].append(_path_err(v["points"][k], ck["actual"], v["kind"]))
        mean = {k: round(float(np.mean(e)), 3) for k, e in errs.items() if e}
        pick = min(mean, key=mean.get) if len(done[-recent:]) >= min_n else var[0]
        pts["yeu_to"] = pts[pick]
        fc["factor_pick"] = {"variant": pick[3:], "n": len(done[-recent:]), "err": {k[3:]: v for k, v in mean.items()}}
    if "yeu_to" in pts:
        # kết hợp đều 5 mô hình (trung bình nhân với giá, cộng với lãi suất): không chọn trước mô hình nào
        arr = np.array([pts[k] for k in ("giu_nguyen", "trung_vi", "dong_luong", "ve_sma200", "yeu_to")], dtype=float)
        comb = arr.mean(axis=0) if additive else np.exp(np.log(arr).mean(axis=0))
        pts["ket_hop"] = [round(float(v), 4) for v in comb]


def _path_err(points: list[float], actual: list[dict], kind: str) -> float:
    """Sai số tuyệt đối bình quân trên cả đường (% với giá, điểm % với lãi suất)."""
    return float(np.mean([abs(_dev(a["actual"], points[j], kind)) for j, a in enumerate(actual)]))


def pick_best(fc: dict, past: list[dict], known: pd.Series, min_n: int = 6, recent: int = 24) -> dict:
    """Chọn mô hình có sai số thấp nhất trên các bản cũ đã kết thúc trước ngày phát hành của `fc`."""
    asof = pd.Timestamp(fc["issued"])
    models = [k for k in POINT_MODELS if k in fc["points"]]
    errs: dict[str, list[float]] = {k: [] for k in models}
    done = []
    for v in past:
        if pd.Timestamp(v["issued"]) >= asof or "points" not in v:
            continue
        if any(k not in v["points"] for k in models):
            continue  # so các mô hình trên cùng một tập bản cũ
        ck = compare(v, known)
        if ck.get("done"):
            done.append((v, ck))
    for v, ck in done[-recent:]:
        for k in models:
            errs[k].append(_path_err(v["points"][k], ck["actual"], v["kind"]))
    n = len(done[-recent:])
    mean = {k: round(float(np.mean(e)), 3) for k, e in errs.items() if e}
    model = min(mean, key=mean.get) if n >= min_n else "trung_vi"
    return {"model": model, "name": POINT_MODELS[model], "n": n, "err": mean, "path": fc["points"][model]}


def _vol_scale(r: pd.Series, lam: float = 0.94) -> float:
    """Biến động gần đây so với 5 năm: >1 thì dải rộng ra, <1 thì hẹp lại. Giới hạn 0,6–2,0."""
    r = r.dropna()
    if len(r) < 60:
        return 1.0
    ew = float(np.sqrt((r ** 2).ewm(alpha=1 - lam).mean().iloc[-1]))
    return float(np.clip(ew / (float(r.std()) or 1.0), 0.6, 2.0))


def compare(fc: dict, series: pd.Series) -> dict:
    """So giá thực tế sau ngày phát hành với bản dự báo, theo thứ tự phiên (phiên thứ i với bước i)."""
    s = _clean(series)
    after = s[s.index > pd.Timestamp(fc["issued"])].iloc[: fc["horizon"]]
    rows = []
    for i, (d, v) in enumerate(after.items()):
        _, q10, q25, q50, q75, q90 = fc["path"][i]
        rows.append({"date": d.strftime("%Y-%m-%d"), "actual": round(float(v), 4),
                     "dev": _dev(v, q50, fc["kind"]), "in50": bool(q25 <= v <= q75), "in80": bool(q10 <= v <= q90)})
    done = len(rows) >= fc["horizon"]
    out = {"actual": rows, "done": done, "progress": len(rows)}
    if rows:
        end = rows[-1]
        out.update({
            "dev_now": end["dev"], "in50_now": end["in50"], "in80_now": end["in80"],
            "share_in80": round(sum(r["in80"] for r in rows) / len(rows), 3),
            "naive_dev": _dev(end["actual"], fc["last"], fc["kind"]),
        })
        if fc.get("best"):
            out["best_dev_now"] = _dev(end["actual"], fc["best"]["path"][len(rows) - 1], fc["kind"])
        q50 = fc["path"][len(rows) - 1][3]
        if fc["kind"] != "rate" and abs(q50 / fc["last"] - 1) > 1e-4:
            out["dir_hit"] = bool(np.sign(end["actual"] - fc["last"]) == np.sign(q50 - fc["last"]))
    return out


def _dev(v: float, ref: float, kind: str) -> float:
    """Độ lệch: % với giá, điểm % với lãi suất."""
    return round(float(v - ref), 3) if kind == "rate" else round(float((v / ref - 1) * 100), 2)


def score(vintages: list[dict]) -> dict:
    """Chấm điểm các bản đã đủ kỳ hạn."""
    done = [v for v in vintages if v["check"].get("done")]
    if not done:
        return {"n": 0}
    dev = np.array([abs(v["check"]["dev_now"]) for v in done])
    naive = np.array([abs(v["check"]["naive_dev"]) for v in done])
    hits = [v["check"]["dir_hit"] for v in done if "dir_hit" in v["check"]]
    best = [abs(v["check"]["best_dev_now"]) for v in done if "best_dev_now" in v["check"]]
    extra = {"mae_best": round(float(np.mean(best)), 3)} if best else {}
    return {**extra,
        "n": len(done),
        "cover80_end": round(float(np.mean([v["check"]["in80_now"] for v in done])), 3),
        "cover50_end": round(float(np.mean([v["check"]["in50_now"] for v in done])), 3),
        "share_in80": round(float(np.mean([v["check"]["share_in80"] for v in done])), 3),
        "mae": round(float(dev.mean()), 3), "mae_naive": round(float(naive.mean()), 3),
        "dir_hit": round(float(np.mean(hits)), 3) if hits else None,
    }


def month_starts(s: pd.Series, months: int) -> list[pd.Timestamp]:
    """Ngày phát hành: phiên cuối cùng trước mỗi tháng mới (dự báo dùng dữ liệu tới hết tháng trước)."""
    s = _clean(s)
    ends = s.groupby(s.index.to_period("M")).apply(lambda g: g.index[-1])
    return [pd.Timestamp(d) for d in ends.iloc[-months - 1 : -1]]


def _widen(fc: dict, k: float) -> dict:
    """Nới (k>1) hoặc thu (k<1) các dải quanh trung vị; giá nới trong log, lãi suất nới tuyến tính."""
    out = dict(fc)
    rows = []
    for d, *q in fc["path"]:
        q = np.array(q, dtype=float)
        if fc["kind"] == "rate":
            q = q[2] + k * (q - q[2])
        else:
            lq = np.log(q)
            q = np.exp(lq[2] + k * (lq - lq[2]))
        rows.append([d, *[round(float(v), 4) for v in q]])
    out["path"] = rows
    out["calib"] = round(float(k), 3)
    return out


def _z_end(fc: dict, check: dict) -> float | None:
    """Sai số cuối kỳ chia nửa độ rộng dải 80%: |z| <= 1 nghĩa là nằm trong dải."""
    if not check.get("done"):
        return None
    _, q10, _, q50, _, q90 = fc["path"][fc["horizon"] - 1]
    x = check["actual"][-1]["actual"]
    if fc["kind"] == "rate":
        return (x - q50) / ((q90 - q50) if x >= q50 else (q50 - q10) or 1e-9)
    return float(np.log(x / q50) / (np.log(q90 / q50) if x >= q50 else np.log(q50 / q10) or 1e-9))


def calibrated_issue(s: pd.Series, spec: SeriesSpec, asof: pd.Timestamp, past: list[dict], min_n: int = 12, extra=None) -> dict:
    """Phát hành bản dự báo rồi hiệu chỉnh độ rộng dải theo các bản cũ ĐÃ KẾT THÚC trước ngày phát hành.

    Hiệu chỉnh kiểu conformal: chọn hệ số k để 80% bản cũ có kết quả cuối kỳ nằm trong dải 80%.
    Chỉ dùng bản có kết quả trước `asof`, nên không nhìn trước tương lai.
    """
    raw = issue(s, spec, asof=asof)
    known = s[s.index <= asof]
    z = []
    for v in past:
        if pd.Timestamp(v["issued"]) >= asof:
            continue
        zz = _z_end(v["raw"], compare(v["raw"], known))
        if zz is not None:
            z.append(abs(zz))
    k = float(np.clip(np.quantile(z, 0.8), 0.8, 2.5)) if len(z) >= min_n else 1.0
    fc = _widen(raw, k)
    fc["calib_n"] = len(z)
    fc["raw"] = raw
    fc["points"] = point_paths(s, spec, fc, extra)
    add_factor(fc, past, known, spec.kind == "rate")
    fc["best"] = pick_best(fc, past, known)
    return fc


def past_live_all(frozen: list[dict]) -> list[dict]:
    """Bản phát hành thật trong sổ, kèm dải gốc (trước hiệu chỉnh) để chấm hiệu chỉnh cho bản sau."""
    return [dict(v, raw=dict(v, path=v["raw_path"]) if "raw_path" in v else v) for v in frozen]


def run(series_map: dict[str, pd.Series], ledger_path: Path, months_back: int = 24, calib_months: int = 48,
        providers: dict | None = None) -> dict:
    """Dựng lại các bản dự báo cũ, phát hành bản tháng này nếu chưa có, so tất cả với thực tế."""
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else {"vintages": {}}
    out = []
    changed = False
    for key, raw in series_map.items():
        spec = SPECS.get(key, SeriesSpec(key, key))
        extra = (providers or {}).get(key)
        s = _clean(raw)
        if len(s) < 400:
            continue
        frozen = ledger["vintages"].setdefault(key, [])
        live_months = {v["issued"][:7] for v in frozen}
        built: list[dict] = []
        for d in month_starts(s, months_back + calib_months):
            if s.index[0] > d - pd.DateOffset(years=3):
                continue  # cần ít nhất 3 năm dữ liệu trước ngày phát hành
            fc = calibrated_issue(s, spec, d, built, extra=extra)
            fc["origin"] = "dựng lại"
            built.append(fc)
        cur = s.index[-1].strftime("%Y-%m")
        if not any(v["issued"][:7] == cur for v in frozen):
            fc = calibrated_issue(s, spec, s.index[-1], built + past_live_all(frozen), extra=extra)
            fc["origin"] = "phát hành thật"
            frozen.append({k: v for k, v in fc.items() if k != "raw"} | {"raw_path": fc["raw"]["path"], "guard_version": guard.GUARD_VERSION})
            changed = True
        shown = [dict(v) for v in built if v["issued"][:7] not in live_months][-months_back:]
        shown += [dict(v) for v in frozen]
        shown.sort(key=lambda v: v["issued"])
        for v in shown:
            v.pop("raw", None)
            v.pop("raw_path", None)
            v.pop("points", None)
            v["check"] = compare(v, s)
        latest = calibrated_issue(s, spec, s.index[-1], built + past_live_all(frozen), extra=extra)
        latest.pop("raw", None)
        latest_points = latest.pop("points", {})
        factor_path = latest_points.get("yeu_to")
        extra_out = {}
        if extra is not None:
            extra_out["model_eval"] = evaluate(built, s)
            if factor_path:
                provs = extra if isinstance(extra, dict) else {"yeu_to": extra}
                pick = (latest.get("factor_pick") or {}).get("variant") or next(iter(provs))
                chosen = provs.get(pick) or next(iter(provs.values()))
                latest["factor"] = {"path": factor_path, "variant": pick, "pick": latest.pop("factor_pick", None),
                                    **(chosen.explain(s.index[-1]) or {})}
                # bảng trọng số của bộ lọc hai tầng luôn được công khai, kể cả khi đường cam đang dùng biến thể khác
                for name, prov in provs.items():
                    if name != pick and hasattr(prov, "weights"):
                        latest["factor"]["filter"] = prov.explain(s.index[-1])
        # bộ chấm khoá (guard.py): giữ đường đỏ chỉ khi nó thắng trung vị đủ chắc, kẹp các đường điểm vào dải
        latest["guard"] = guard.gate(latest, latest_points, built, frozen, s, compare,
                                     len([k for k in POINT_MODELS if k in latest_points]))
        out.append({**extra_out,
            "key": key, "name": spec.name, "kind": spec.kind, "unit": spec.unit,
            "history": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in s.iloc[-400:].items()],
            "latest": latest, "vintages": shown, "score": score(shown),
        })
    if changed:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {"horizon_trading_days": H_TRADING, "series": out}


def evaluate(built: list[dict], s: pd.Series) -> dict:
    """Kiểm chứng walk-forward các mô hình điểm trên mọi bản dựng lại đã đủ kỳ hạn.

    So mô hình yếu tố với đường đỏ cũ (mô hình đơn giản tốt nhất, chọn chỉ bằng quá khứ), với "giữ nguyên"
    và với việc giữ tài sản. Phép thử giao dịch: mỗi tháng, nắm giữ nếu đường dự báo 1 tháng đi lên, đứng
    ngoài nếu đi xuống; so với giữ suốt kỳ.
    """
    vs = [v for v in built if "points" in v and "yeu_to" in v["points"]]
    if not vs:
        return {"n": 0}
    old = [k for k in POINT_MODELS if k not in ("yeu_to", "ket_hop")]
    rows = []
    for i, v in enumerate(vs):
        ck = compare(v, s)
        if not ck.get("progress"):
            continue
        # đường đỏ cũ tại thời điểm phát hành: mô hình cũ sai ít nhất trên 24 bản đã xong trước đó
        asof = pd.Timestamp(v["issued"])
        known = s[s.index <= asof]
        e: dict[str, list[float]] = {k: [] for k in old}
        done_prev = [w for w in vs[:i] if compare(w, known).get("done")][-24:]
        for w in done_prev:
            a = compare(w, known)["actual"]
            for k in old:
                e[k].append(_path_err(w["points"][k], a, w["kind"]))
        old_best = min(old, key=lambda k: np.mean(e[k])) if len(done_prev) >= 6 else "trung_vi"
        rows.append({"v": v, "ck": ck, "old_best": old_best})
    done = [r for r in rows if r["ck"]["done"]]

    def stats(model_of, done=done):
        if not done:
            return {}
        end = [abs(_dev(r["ck"]["actual"][-1]["actual"], r["v"]["points"][model_of(r)][-1], r["v"]["kind"])) for r in done]
        path = [_path_err(r["v"]["points"][model_of(r)], r["ck"]["actual"], r["v"]["kind"]) for r in done]
        last = [r["v"]["last"] for r in done]
        hit = [np.sign(r["ck"]["actual"][-1]["actual"] - l) == np.sign(r["v"]["points"][model_of(r)][-1] - l)
               for r, l in zip(done, last) if abs(r["v"]["points"][model_of(r)][-1] / l - 1) > 1e-4]
        return {"mae_end": round(float(np.mean(end)), 2), "mae_path": round(float(np.mean(path)), 2),
                "dir_hit": round(float(np.mean(hit)), 3) if hit else None, "dir_n": len(hit), "n": len(done)}

    variants = sorted({k for r in done for k in r["v"]["points"] if k.startswith("yt_")})
    # mỗi biến thể chấm trên các bản mà nó có dự báo (bộ lọc hai tầng cần khoảng 1 năm dự báo ngoài mẫu mới chạy)
    models = {"yeu_to": stats(lambda r: "yeu_to"),
              **{k: stats(lambda r, k=k: k, [r for r in done if k in r["v"]["points"]]) for k in variants},
              "ket_hop": stats(lambda r: "ket_hop"),
              "duong_do_moi": stats(lambda r: r["v"]["best"]["model"]),
              "duong_do_cu": stats(lambda r: r["old_best"]),
              "giu_nguyen": stats(lambda r: "giu_nguyen")}

    # phép thử giao dịch theo tháng
    def trade(sig):
        eq, peak, dd, hold, hpeak, hdd, months = 1.0, 1.0, 0.0, 1.0, 1.0, 0.0, 0
        for a, b in zip(rows[:-1], rows[1:]):
            r = b["v"]["last"] / a["v"]["last"] - 1
            on = sig(a)
            eq *= 1 + (r if on else 0.0)
            hold *= 1 + r
            peak, hpeak = max(peak, eq), max(hpeak, hold)
            dd, hdd = min(dd, eq / peak - 1), min(hdd, hold / hpeak - 1)
            months += 1
        yrs = max(months / 12, 1e-9)
        return {"total_pct": round((eq - 1) * 100, 1), "cagr_pct": round((eq ** (1 / yrs) - 1) * 100, 1),
                "max_dd_pct": round(dd * 100, 1), "hold_total_pct": round((hold - 1) * 100, 1),
                "hold_cagr_pct": round((hold ** (1 / yrs) - 1) * 100, 1), "hold_max_dd_pct": round(hdd * 100, 1),
                "months": months}

    up = lambda r, k: r["v"]["points"][k][20] > r["v"]["last"]  # noqa: E731
    return {
        "n": len(done), "from": vs[0]["issued"], "to": vs[-1]["issued"], "models": models,
        "trade_factor": trade(lambda r: up(r, "yeu_to")), "trade_comb": trade(lambda r: up(r, "ket_hop")),
        **{f"trade_{k}": trade(lambda r, k=k: up(r, k) if k in r["v"]["points"] else up(r, "yeu_to")) for k in variants},
        "trade_new_red": trade(lambda r: up(r, r["v"]["best"]["model"])),
        "trade_old_red": trade(lambda r: up(r, r["old_best"])),
    }
