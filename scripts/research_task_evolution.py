"""Task evolution cho agent giao dịch VN30: lấy những lần agent lỗ làm kịch bản học mới, qua hai vòng.

Ý tưởng từ "Recursive Task Evolution" (arXiv 2612.10994): dựng tác vụ huấn luyện mới từ chỗ agent thất bại và từ
các trạng thái trung gian quanh đó, vòng sau dựng trên vòng trước. Câu hỏi: ở tài chính, cách này học được điều
dùng được cho tháng sau, hay chỉ học thuộc những ngày lỗ?

Bản chạy được miễn phí (khai báo 22/12 trước khi chạy, không đổi sau khi xem kết quả):
- Fine-tune Qwen3-4B cần GPU (máy GitHub và máy làm việc chỉ có CPU). Bản này thay agent LLM bằng một agent học máy
  nhỏ (gradient boosting) để kiểm đúng câu hỏi trên với cùng quy trình; bản Qwen3-4B thật cần GPU Kaggle của Duy.
- Dữ liệu: giá ngày đã điều chỉnh của 27 mã VN30 hiện tại (Yahoo, đuôi .VN), 10 năm. Có thiên lệch sống sót: chỉ có
  các mã còn trong rổ hôm nay.
- Agent: mỗi 5 phiên chấm xác suất "5 phiên tới lãi hơn phí" cho từng mã; mua tối đa 3 mã có xác suất > 0,55, chia đều,
  giữ 5 phiên; không có thì để tiền. Phí mua bán và thuế 0,4% mỗi vòng. Chỉ mua (thị trường VN không bán khống).
- Vòng 0: học trên mọi mẫu trước tháng kiểm tra (cách 5 phiên). Ngày lỗ = mẫu huấn luyện mà agent (dự đoán chéo theo
  thời gian, 3 phần, không phải dự đoán trên chính dữ liệu đã học) chọn mua nhưng 5 phiên sau lỗ.
- Vòng 1: thêm kịch bản mới từ mỗi ngày lỗ: chính ngày đó và các trạng thái trung gian ±2 phiên của cùng mã, gấp đôi
  trọng số, rồi học lại. Vòng 2: lấy ngày lỗ của agent vòng 1 (dự đoán chéo lại), thêm tiếp lên trên vòng 1.
- Học lại mỗi 3 tháng, chấm từng tháng (walk-forward). 2019–2023 là giai đoạn phát triển, 2024 → nay giữ riêng để
  kiểm tra. Không tham số nào được chỉnh theo kết quả.
- So sánh: vòng 0, vòng 1, vòng 2, luật VN hiện tại của web (RSI14 cắt lên 30 trên SMA200, bán khi RSI > 70, lỗ 7% hoặc
  giữ 30 phiên, mỗi lúc 1 mã), giữ đều 27 mã.
- Cổng: chỉ coi là hơn nếu ở giai đoạn giữ riêng, lợi nhuận tháng của vòng 2 hơn vòng 0 với p một phía < 0,05 và
  Sharpe cao hơn.
- Bổ sung 22/12 sau lần thử trên dữ liệu nhiễu tổng hợp (chưa chạy dữ liệu thật): trên chuỗi giá ngẫu nhiên cổng trên vẫn
  qua do may (p 0,027), nên thêm điều kiện vòng 2 cũng phải hơn vòng 0 ở giai đoạn phát triển (chênh lệch tháng > 0).
Kết quả: web/data/task_evolution.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data" / "task_evolution.json"
TICKERS = ["VCB", "BID", "CTG", "TCB", "MBB", "VPB", "ACB", "STB", "HDB", "TPB", "FPT", "HPG", "VNM", "MSN", "MWG", "VIC",
           "VHM", "VRE", "GAS", "PLX", "POW", "SSI", "VJC", "SAB", "GVR", "BVH", "VIB"]
H = 5
COST = 0.004
THR = 0.55
TOPK = 3
START = "2019-01-01"
HOLDOUT = "2024-01-01"
ALPHA = 0.05


def fetch(sym: str, client) -> pd.DataFrame | None:
    r = client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}.VN", params={"range": "10y", "interval": "1d"})
    if r.status_code != 200:
        return None
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"close": adj, "raw": q["close"], "volume": q["volume"]},
                      index=pd.to_datetime(res["timestamp"], unit="s").normalize())
    df = df.dropna(subset=["close"])
    df = df[df["close"] > 0]
    return df[~df.index.duplicated(keep="last")]


def load(synthetic: bool) -> dict[str, pd.DataFrame]:
    if synthetic:
        rng = np.random.default_rng(1)
        idx = pd.bdate_range("2016-01-01", "2026-12-18")
        out = {}
        for s in TICKERS:
            r = rng.normal(0.0003, 0.02, len(idx))
            c = 20 * np.exp(np.cumsum(r))
            out[s] = pd.DataFrame({"close": c, "raw": c, "volume": rng.integers(1e5, 1e6, len(idx))}, index=idx)
        return out
    import httpx
    out = {}
    with httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0 (research job)"}) as cl:
        for s in TICKERS:
            d = fetch(s, cl)
            if d is not None and len(d) > 500:
                out[s] = d
            time.sleep(0.3)
    return out


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def panel(px: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    C = pd.DataFrame({s: d["close"] for s, d in px.items()}).sort_index().ffill(limit=3)
    V = pd.DataFrame({s: d["volume"] for s, d in px.items()}).reindex(C.index)
    mkt = C.pct_change().mean(axis=1).fillna(0).add(1).cumprod()
    rows = []
    for s in C.columns:
        c = C[s]
        f = pd.DataFrame(index=C.index)
        for k in (1, 5, 20, 60):
            f[f"r{k}"] = c.pct_change(k)
        f["rsi14"], f["rsi2"] = rsi(c, 14), rsi(c, 2)
        for k in (20, 50, 200):
            f[f"d{k}"] = c / c.rolling(k).mean() - 1
        f["vol20"] = c.pct_change().rolling(20).std()
        f["vratio"] = V[s] / V[s].rolling(20).mean()
        f["m5"], f["m20"] = mkt.pct_change(5), mkt.pct_change(20)
        f["m_up"] = (mkt > mkt.rolling(200).mean()).astype(float)
        f["dow"] = C.index.dayofweek.astype(float)
        f["fwd"] = c.shift(-H) / c - 1
        f["sym"] = s
        f["t"] = np.arange(len(c))
        rows.append(f)
    P = pd.concat(rows).dropna(subset=["r60", "d200", "rsi14"])
    P = P.replace([np.inf, -np.inf], np.nan)
    P["y"] = (P["fwd"] > COST).astype(float).where(P["fwd"].notna())
    return P, C


FEATS = ["r1", "r5", "r20", "r60", "rsi14", "rsi2", "d20", "d50", "d200", "vol20", "vratio", "m5", "m20", "m_up", "dow"]


def gbm() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(max_iter=150, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=100,
                                          l2_regularization=1.0, random_state=0)


def fit(tr: pd.DataFrame, w: np.ndarray | None = None):
    m = gbm()
    m.fit(tr[FEATS], tr["y"].astype(int), sample_weight=w)
    return m


def crossfit_losses(tr: pd.DataFrame, w: np.ndarray) -> pd.Index:
    """Ngày lỗ của agent trên dữ liệu huấn luyện, chấm bằng dự đoán chéo theo thời gian (3 phần liền nhau)."""
    dates = np.sort(tr.index.unique())
    cuts = np.array_split(dates, 3)
    lost = []
    for part in cuts:
        lo, hi = part[0], part[-1]
        gap = pd.Timedelta(days=10)
        mask_te = (tr.index >= lo) & (tr.index <= hi)
        mask_tr = (tr.index < lo - gap) | (tr.index > hi + gap)
        if mask_tr.sum() < 2000 or mask_te.sum() == 0:
            continue
        m = fit(tr[mask_tr], w[mask_tr])
        te = tr[mask_te]
        p = m.predict_proba(te[FEATS])[:, 1]
        bad = te[(p > THR) & (te["fwd"] < 0)]
        lost.append(bad.index.to_series().astype(str) + "|" + bad["sym"])
    return pd.Index(pd.concat(lost)) if lost else pd.Index([])


def evolve(tr: pd.DataFrame, w: np.ndarray, keys: pd.Index) -> tuple[pd.DataFrame, np.ndarray, int]:
    """Thêm kịch bản mới: mỗi ngày lỗ và các trạng thái trung gian ±2 phiên của cùng mã, trọng số 2."""
    if not len(keys):
        return tr, w, 0
    k = pd.Series(keys).str.split("|", expand=True)
    k.columns = ["d", "sym"]
    k["d"] = pd.to_datetime(k["d"])
    tr_r = tr.reset_index().rename(columns={"index": "date"})
    tr_r.columns = ["date"] + list(tr_r.columns[1:])
    base = tr_r.drop_duplicates(["sym", "date"])
    lookup = dict(zip(zip(base["sym"], base["date"]), base["t"]))
    want = set()
    for sym, d in zip(k["sym"], k["d"]):
        t0 = lookup.get((sym, d))
        if t0 is None:
            continue
        for dt in range(-2, 3):
            want.add((sym, int(t0) + dt))
    sel = base[[(s, int(t)) in want for s, t in zip(base["sym"], base["t"])]]
    new = sel.set_index("date")
    return pd.concat([tr, new]), np.concatenate([w, np.full(len(new), 2.0)]), len(keys)


def portfolio(P: pd.DataFrame, probs: pd.Series, C: pd.DataFrame) -> pd.Series:
    """Mỗi 5 phiên mua tối đa TOPK mã có xác suất > THR, chia đều, giữ 5 phiên. Trả lợi nhuận ngày."""
    dates = C.index[C.index >= START]
    R = C.pct_change().reindex(dates).fillna(0.0)
    ret = pd.Series(0.0, index=dates)
    have = set(probs.index.get_level_values(0))
    for i in range(0, len(dates) - 1, H):
        d = dates[i]
        if d not in have:
            continue
        today = probs.xs(d, level=0)
        pick = today[today > THR].sort_values(ascending=False).head(TOPK)
        if pick.empty:
            continue
        syms = list(pick.index)
        span = dates[i + 1:i + 1 + H]
        ret.loc[span] += R.loc[span, syms].mean(axis=1)
        ret.loc[span[0]] -= COST / 2
        ret.loc[span[-1]] -= COST / 2
    return ret


def vn_rule(C: pd.DataFrame) -> pd.Series:
    dates = C.index
    r14 = C.apply(lambda s: rsi(s, 14))
    sma = C.rolling(200).mean()
    R = C.pct_change().fillna(0.0)
    ret = pd.Series(0.0, index=dates)
    held, entry, age = None, 0.0, 0
    for i in range(1, len(dates)):
        d = dates[i]
        if held is not None:
            ret.iloc[i] = R[held].iloc[i]
            age += 1
            px = C[held].iloc[i]
            if r14[held].iloc[i] > 70 or px <= entry * 0.93 or age >= 30:
                ret.iloc[i] -= COST / 2
                held = None
            continue
        sig = (r14.iloc[i - 1] < 30) & (r14.iloc[i] >= 30) & (C.iloc[i] > sma.iloc[i])
        if sig.any():
            held = r14.iloc[i][sig].idxmin()
            entry, age = C[held].iloc[i], 0
            ret.iloc[i] -= COST / 2
    return ret[ret.index >= START]


def stats(r: pd.Series) -> dict:
    if len(r) < 20:
        return {}
    eq = (1 + r).cumprod()
    yrs = max((r.index[-1] - r.index[0]).days / 365.25, 1e-9)
    sd = r.std()
    return {"total_pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "cagr_pct": round((float(eq.iloc[-1]) ** (1 / yrs) - 1) * 100, 1),
            "max_dd_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 1), "sharpe": round(float(r.mean() / sd * math.sqrt(252)), 2) if sd > 0 else None}


def paired(a: pd.Series, b: pd.Series) -> dict:
    ma = (1 + a).groupby(a.index.to_period("M")).prod() - 1
    mb = (1 + b).groupby(b.index.to_period("M")).prod() - 1
    d = (ma - mb).dropna()
    n = len(d)
    if n < 6 or d.std() == 0:
        return {"n": n, "p": None}
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(n)))
    return {"n": n, "mean_diff_pct": round(float(d.mean()) * 100, 2), "p": round(0.5 * math.erfc(t / math.sqrt(2)), 4)}


def walk_probs(P: pd.DataFrame, C: pd.DataFrame) -> tuple[dict, list]:
    """Xác suất walk-forward của agent vòng 0, 1, 2 (học lại mỗi quý)."""
    months = pd.period_range(START, C.index[-1], freq="M")
    refits = [m for i, m in enumerate(months) if i % 3 == 0]
    probs = {0: [], 1: [], 2: []}
    log = []
    for j, m0 in enumerate(refits):
        start = m0.start_time
        end = refits[j + 1].start_time if j + 1 < len(refits) else C.index[-1] + pd.Timedelta(days=1)
        tr = P[(P.index < start - pd.Timedelta(days=10)) & P["y"].notna()]
        te = P[(P.index >= start) & (P.index < end)]
        if len(te) == 0:
            continue
        w = np.ones(len(tr))
        k0 = crossfit_losses(tr, w)
        tr1, w1, n0 = evolve(tr, w, k0)
        k1 = crossfit_losses(tr1, w1)
        tr2, w2, n1 = evolve(tr1, w1, k1)
        for rnd, (T, W) in enumerate(((tr, w), (tr1, w1), (tr2, w2))):
            mdl = fit(T, W)
            probs[rnd].append(pd.Series(mdl.predict_proba(te[FEATS])[:, 1], index=pd.MultiIndex.from_arrays([te.index, te["sym"]])))
        log.append({"from": str(start.date()), "train": int(len(tr)), "loss_days_r0": int(n0), "loss_days_r1": int(n1), "added_r1": int(len(tr1) - len(tr)), "added_r2": int(len(tr2) - len(tr1))})
        print("Vòng học", log[-1], flush=True)
    return {k: pd.concat(v) for k, v in probs.items()}, log


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true")
    a = ap.parse_args()
    px = load(a.synthetic)
    print(f"Mã có dữ liệu: {len(px)}/{len(TICKERS)}")
    P, C = panel(px)
    probs_s, log = walk_probs(P, C)
    R = {}
    for rnd in (0, 1, 2):
        R[f"vong_{rnd}"] = portfolio(P, probs_s[rnd], C)
    R["luat_vn"] = vn_rule(C)
    dates = R["vong_0"].index
    R["giu_deu"] = C.pct_change().reindex(dates).mean(axis=1).fillna(0.0)
    df = pd.DataFrame(R).reindex(dates).fillna(0.0)
    dev, hold = df[df.index < HOLDOUT], df[df.index >= HOLDOUT]
    out = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "n_tickers": len(px), "period": [str(dates[0].date()), str(dates[-1].date())],
           "holdout_from": HOLDOUT, "full": {k: stats(df[k]) for k in df}, "dev": {k: stats(dev[k]) for k in df}, "holdout": {k: stats(hold[k]) for k in df},
           "gate": {"r2_vs_r0_holdout": paired(hold["vong_2"], hold["vong_0"]), "r1_vs_r0_holdout": paired(hold["vong_1"], hold["vong_0"]),
                    "r2_vs_r0_dev": paired(dev["vong_2"], dev["vong_0"]), "r2_vs_rule_holdout": paired(hold["vong_2"], hold["luat_vn"]),
                    "r2_vs_hold_holdout": paired(hold["vong_2"], hold["giu_deu"])},
           "rounds": log, "yearly": [{"year": int(y), **{k: round(float(g[k].add(1).prod() - 1) * 100, 1) for k in df}} for y, g in df.groupby(df.index.year)],
           "synthetic": bool(a.synthetic)}
    g = out["gate"]["r2_vs_r0_holdout"]
    gd = out["gate"]["r2_vs_r0_dev"]
    out["passed"] = bool(g.get("p") is not None and g["p"] < ALPHA and (out["holdout"]["vong_2"].get("sharpe") or -9) > (out["holdout"]["vong_0"].get("sharpe") or -9)
                         and (gd.get("mean_diff_pct") or -1) > 0)
    out["synthetic_noise_check"] = "Trên giá ngẫu nhiên, cổng một điều kiện qua do may (p 0,027); điều kiện giai đoạn phát triển chặn được."
    for part in ("dev", "holdout"):
        for k, v in out[part].items():
            print("Kết quả", part, k, v)
    print("Cổng", json.dumps(out["gate"], ensure_ascii=False), "qua:", out["passed"])
    if not a.synthetic:
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
