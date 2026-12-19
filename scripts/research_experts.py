"""Thêm dự báo của chuyên gia và tổ chức lớn có làm engine dự báo tốt hơn không? Kiểm chứng khoá.

Chạy trong GitHub Actions (cần mạng tới philadelphiafed.org, eia.gov, fred.stlouisfed.org).

Bước 1, tải dữ liệu công khai, miễn phí, có ngày phát hành từng bản (xem src/trading_channels/market/experts.py):
  - SPF của Fed Philadelphia (trung vị khoảng 30–40 nhà kinh tế, mỗi quý): lợi suất 10 năm, lãi suất 3 tháng, CPI, thất nghiệp.
  - STEO của EIA (mỗi tháng): giá dầu WTI dự báo theo tháng.
  Lưu vào data/experts/*.csv, mỗi dòng có ngày phát hành và đường dẫn tệp gốc.

Bước 2, chấm thẳng: dự báo của chuyên gia có sai ít hơn "giữ nguyên mức hiện tại" không?

Bước 3, phép thử khoá cho engine: dựng lại các bản dự báo 4 tháng hằng tháng của VN-Index và vàng, một lần không có
và một lần có yếu tố chuyên gia, cùng quy tắc với web. Chỉ bật yếu tố chuyên gia cho chuỗi nào mà bản có chuyên gia
sai ít hơn bản không có, kiểm định một phía p < 0,05 chia 2 (hai chuỗi), số mẫu hiệu dụng chia 4 vì các bản chồng nhau.
Quy tắc này viết trước khi chạy và không đổi theo kết quả.

Kết quả: web/data/experts_research.json
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.market import experts as ex  # noqa: E402
from trading_channels.market import factor_model as fm  # noqa: E402
from trading_channels.market import forecast as fcm  # noqa: E402
from trading_channels.market import guard  # noqa: E402
from trading_channels.market.export import load_macro  # noqa: E402
from trading_channels.market.macro import fetch_fred  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (trading-web research job; public data)"}
ALPHA = 0.05 / 2
OUT = ROOT / "web" / "data" / "experts_research.json"


# ---------- bước 1: tải ----------
def fetch_spf(client: httpx.Client) -> pd.DataFrame:
    r = client.get(ex.SPF_URL)
    r.raise_for_status()
    d = ex.parse_spf(io.BytesIO(r.content))
    print(f"SPF: {len(d)} dòng, biến {sorted(d['var'].unique()) if len(d) else []}")
    return d


def fetch_eia(client: httpx.Client, start: int = 2005) -> pd.DataFrame:
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    frames, miss = [], []
    for y in range(start, now.year + 1):
        for m in range(1, 13):
            v = pd.Timestamp(year=y, month=m, day=1)
            if v > now:
                break
            exts = ("xlsx", "xls") if y >= 2014 else ("xls", "xlsx")
            got = False
            for e in exts:
                url = ex.EIA_URL.format(mon=ex.MONTHS[m - 1], yy=f"{y % 100:02d}", ext=e)
                try:
                    r = client.get(url)
                except httpx.HTTPError:
                    continue
                if r.status_code != 200 or len(r.content) < 5000:
                    continue
                try:
                    d = ex.parse_steo(io.BytesIO(r.content), v, url)
                except Exception as err:  # noqa: BLE001
                    print(f"STEO {v:%Y-%m} đọc lỗi: {str(err)[:80]}")
                    continue
                if len(d):
                    frames.append(d)
                    got = True
                    break
            if not got:
                miss.append(v.strftime("%Y-%m"))
            time.sleep(0.25)
    print(f"STEO: {len(frames)} bản, thiếu {len(miss)}: {miss[:12]}{'…' if len(miss) > 12 else ''}")
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ---------- bước 2: chấm thẳng ----------
def _summ(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    pr = guard.paired([(r["err_base"], r["err_exp"]) for r in rows])
    hits = [r["hit"] for r in rows if r["hit"] is not None]
    return {"n": len(rows), "mae_exp": round(float(np.mean([r["err_exp"] for r in rows])), 3),
            "mae_base": round(float(np.mean([r["err_base"] for r in rows])), 3),
            "skill": round(1 - np.mean([r["err_exp"] for r in rows]) / max(np.mean([r["err_base"] for r in rows]), 1e-9), 3),
            "dir_hit": round(float(np.mean(hits)), 3) if hits else None, "dir_n": len(hits), "p": pr.get("p")}


def direct_spf(spf: pd.DataFrame, daily: pd.Series, var: str, h: int, tol: float = 0.05) -> dict:
    g = spf[spf["var"] == var]
    last_day = daily.index[-1]
    rows = []
    for _, r in g.iterrows():
        f = r[f"h{h}"]
        if pd.isna(f):
            continue
        avail = pd.Timestamp(r["avail"])
        before = daily[daily.index < avail]
        if before.empty or (avail - before.index[-1]).days > 10:
            continue
        base = float(before.iloc[-1])
        qs = pd.Period(year=int(r["year"]), quarter=int(r["quarter"]), freq="Q") + (h - 2)
        if qs.end_time.normalize() > last_day:
            continue
        a = daily[(daily.index >= qs.start_time) & (daily.index <= qs.end_time)]
        if len(a) < 40:
            continue
        act = float(a.mean())
        hit = None if abs(f - base) < tol or abs(act - base) < 1e-9 else bool(np.sign(f - base) == np.sign(act - base))
        rows.append({"avail": avail, "err_exp": abs(f - act), "err_base": abs(base - act), "hit": hit})
    return {"all": _summ(rows), "since2016": _summ([x for x in rows if x["avail"] >= pd.Timestamp("2016-01-01")]),
            "from": rows[0]["avail"].strftime("%Y-%m") if rows else None}


def direct_eia(eia: pd.DataFrame, wti: pd.Series, ahead: int) -> dict:
    last_day = wti.index[-1]
    rows = []
    for vin, g in eia.groupby("vintage"):
        v = pd.Timestamp(vin + "-01")
        tgt = (v + pd.DateOffset(months=ahead)).strftime("%Y-%m")
        s = g.set_index("target")["wti"]
        if tgt not in s:
            continue
        p = pd.Period(tgt, freq="M")
        if p.end_time.normalize() > last_day:
            continue
        avail = ex.eia_avail(v)
        before = wti[wti.index < avail]
        a = wti[(wti.index >= p.start_time) & (wti.index <= p.end_time)]
        if before.empty or len(a) < 12:
            continue
        base, act, f = float(before.iloc[-1]), float(a.mean()), float(s[tgt])
        if min(base, act, f) <= 0:
            continue  # tháng 4/2020 giá WTI giao ngay âm
        e = lambda x: abs(np.log(x / act)) * 100  # noqa: E731
        hit = None if abs(np.log(f / base)) < 0.01 else bool(np.sign(f - base) == np.sign(act - base))
        rows.append({"avail": avail, "err_exp": e(f), "err_base": e(base), "hit": hit})
    return {"all": _summ(rows), "since2016": _summ([x for x in rows if x["avail"] >= pd.Timestamp("2016-01-01")]),
            "from": rows[0]["avail"].strftime("%Y-%m") if rows else None}


# ---------- bước 3: phép thử khoá cho engine ----------
def exog_from(macro: dict[str, pd.DataFrame], gold: bool) -> dict[str, pd.Series]:
    e = {}
    for k in ("US10Y", "REAL10Y", "BREAKEVEN", "FEDFUNDS", "DXY", "EURUSD", "USDVND", "OIL", "COPPER",
              "VIX", "SPX", "EEM", "BTC", "SILVER", "GDX"):
        if k in macro:
            e[k] = macro[k]["close"]
    if "GOLD_FUT" in macro and not gold:
        e["GOLD"] = macro["GOLD_FUT"]["close"]
    return e


def build(s: pd.Series, key: str, ex_: dict, use: bool, months: int) -> list[dict]:
    fm.EXPERT_TARGETS = (key,) if use else ()
    prov = fm.BlendProvider(s, ex_, key)
    spec = fcm.SPECS[key]
    out: list[dict] = []
    for d in fcm.month_starts(s, months):
        if s.index[0] > d - pd.DateOffset(years=3):
            continue
        fc = fcm.calibrated_issue(s, spec, d, out, extra=prov)
        out.append(fc)
    used = [c for c in prov.lin.X.columns if prov.lin.topic.get(c) == "chuyen_gia"]
    return out, used


def factor_test(s: pd.Series, key: str, ex_: dict, months: int) -> dict:
    off, _ = build(s, key, ex_, False, months)
    on, used = build(s, key, ex_, True, months)
    fm.EXPERT_TARGETS = ()
    rows, end_rows, med_rows, hits = [], [], [], {"off": [], "on": []}
    for a, b in zip(off, on):
        if "yeu_to" not in a["points"] or "yeu_to" not in b["points"]:
            continue
        ck = fcm.compare(a, s)
        if not ck.get("done"):
            continue
        act = ck["actual"]
        e_off = fcm._path_err(a["points"]["yeu_to"], act, a["kind"])
        e_on = fcm._path_err(b["points"]["yeu_to"], act, b["kind"])
        e_med = fcm._path_err(b["points"]["trung_vi"], act, b["kind"])
        rows.append((e_off, e_on))
        med_rows.append((e_med, e_on))
        end = act[-1]["actual"]
        end_rows.append((abs(np.log(end / a["points"]["yeu_to"][-1])) * 100, abs(np.log(end / b["points"]["yeu_to"][-1])) * 100))
        for k, v in (("off", a), ("on", b)):
            p = v["points"]["yeu_to"][-1]
            if abs(p / v["last"] - 1) > 1e-4:
                hits[k].append(bool(np.sign(end - v["last"]) == np.sign(p - v["last"])))
    vs_off = guard.paired(rows)
    return {"key": key, "name": fcm.SPECS[key].name, "n": len(rows), "factors": used,
            "from": off[0]["issued"] if off else None,
            "mae_path_off": vs_off.get("err_base"), "mae_path_on": vs_off.get("err_red"),
            "mae_end_off": round(float(np.mean([x for x, _ in end_rows])), 2) if end_rows else None,
            "mae_end_on": round(float(np.mean([y for _, y in end_rows])), 2) if end_rows else None,
            "dir_off": round(float(np.mean(hits["off"])), 3) if hits["off"] else None,
            "dir_on": round(float(np.mean(hits["on"])), 3) if hits["on"] else None,
            "vs_off": vs_off, "vs_median": guard.paired(med_rows),
            "adopt": bool(used) and vs_off.get("n", 0) >= 24 and (vs_off.get("gain") or 0) > 0 and (vs_off.get("p") or 1) < ALPHA}


def latest_views(spf: pd.DataFrame, eia: pd.DataFrame) -> dict:
    out = {}
    if len(spf):
        last = spf.sort_values(["year", "quarter"]).iloc[-1]
        sv = spf[(spf["year"] == last["year"]) & (spf["quarter"] == last["quarter"])]
        out["spf"] = {"survey": last["survey"], "avail": str(pd.Timestamp(last["avail"]).date()), "source": last["source"],
                      "vars": {r["var"]: [None if pd.isna(r[f"h{h}"]) else round(float(r[f"h{h}"]), 2) for h in range(2, 7)]
                               for _, r in sv.iterrows()}}
    if len(eia):
        vin = sorted(eia["vintage"].unique())[-1]
        g = eia[eia["vintage"] == vin].sort_values("target")
        v = pd.Timestamp(vin + "-01")
        nxt = g[g["target"] >= v.strftime("%Y-%m")].head(13)
        out["eia"] = {"vintage": vin, "avail": str(ex.eia_avail(v).date()), "source": g["source"].iloc[0],
                      "wti": [[r["target"], round(float(r["wti"]), 2)] for _, r in nxt.iterrows()]}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=72)
    ap.add_argument("--skip-fetch", action="store_true")
    a = ap.parse_args()
    ex.DATA.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers=UA, timeout=60, follow_redirects=True) as client:
        if not a.skip_fetch:
            try:
                spf = fetch_spf(client)
                if len(spf):
                    spf.to_csv(ex.SPF_CSV, index=False)
            except Exception as err:  # noqa: BLE001
                print("SPF lỗi:", str(err)[:120])
            eia = fetch_eia(client)
            if len(eia):
                eia.to_csv(ex.EIA_CSV, index=False)
        fred = {}
        for k, sid in (("DGS10", "DGS10"), ("DTB3", "DTB3"), ("WTI", "DCOILWTICO")):
            try:
                fred[k] = fetch_fred(sid, client)["close"]
            except Exception as err:  # noqa: BLE001
                print(f"FRED {sid} lỗi:", str(err)[:80])
    spf, eia = ex.load_spf(), ex.load_eia()
    print(f"Đã có: SPF {len(spf)} dòng, STEO {eia['vintage'].nunique() if len(eia) else 0} bản")

    direct = []
    if len(spf):
        for var, k, lab in (("TBOND", "DGS10", "Lợi suất Mỹ 10 năm"), ("TBILL", "DTB3", "Lãi suất tín phiếu 3 tháng")):
            if k in fred:
                for h, hl in ((3, "quý tới"), (6, "4 quý tới")):
                    direct.append({"source": "SPF", "var": var, "label": lab, "horizon": hl, "unit": "điểm %",
                                   **direct_spf(spf, fred[k], var, h)})
    if len(eia) and "WTI" in fred:
        for m, hl in ((4, "4 tháng tới"), (12, "12 tháng tới")):
            direct.append({"source": "EIA", "var": "WTI", "label": "Giá dầu WTI", "horizon": hl, "unit": "%",
                           **direct_eia(eia, fred["WTI"], m)})
    for d in direct:
        print("Chấm thẳng", d["source"], d["var"], d["horizon"], d["all"], "| từ 2016:", d["since2016"])

    macro = load_macro(ROOT / "data" / "macro")
    factor = []
    for key, mk, gold in (("VNINDEX", "VNINDEX", False), ("XAUUSD", "XAUUSD_D", True)):
        if mk not in macro:
            continue
        t0 = time.time()
        r = factor_test(macro[mk]["close"], key, exog_from(macro, gold), a.months)
        print(f"Engine {key}: {r['n']} bản, yếu tố chuyên gia {r['factors']}, không {r['mae_path_off']} / có {r['mae_path_on']},"
              f" p={r['vs_off'].get('p')}, bật={r['adopt']} ({time.time() - t0:.0f}s)")
        factor.append(r)

    sources = []
    if len(spf):
        sources.append({"name": "Survey of Professional Forecasters (Fed Philadelphia)", "url": ex.SPF_URL,
                        "who": "Trung vị khoảng 30–40 nhà kinh tế ở ngân hàng, quỹ và công ty tư vấn", "freq": "mỗi quý",
                        "first": spf.sort_values("avail")["survey"].iloc[0], "last": spf.sort_values("avail")["survey"].iloc[-1],
                        "rows": int(len(spf))})
    if len(eia):
        sources.append({"name": "Short-Term Energy Outlook (EIA, Mỹ)", "url": "https://www.eia.gov/outlooks/steo/outlook.php",
                        "who": "Cơ quan Thông tin Năng lượng Mỹ", "freq": "mỗi tháng",
                        "first": min(eia["vintage"]), "last": max(eia["vintage"]), "rows": int(eia["vintage"].nunique())})
    res = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "alpha": ALPHA,
           "rule": "Bật yếu tố chuyên gia cho một chuỗi chỉ khi bản có chuyên gia sai ít hơn bản không có, p một phía < 0,025, từ 24 bản trở lên.",
           "sources": sources, "direct": direct, "factor": factor, "latest": latest_views(spf, eia),
           "not_available": "Dự báo giá vàng của chuyên gia: không có nguồn miễn phí lưu từng bản theo ngày (khảo sát LBMA chỉ mỗi năm một lần; "
                            "dự báo của ngân hàng nằm rải rác trong bài báo). Mạng X cần API trả phí, đang tắt."}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("Ghi", OUT)


if __name__ == "__main__":
    main()
