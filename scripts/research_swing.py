"""Lướt sóng vàng nửa ngày và 1 ngày: pipeline "RSI làm bộ lọc, mô hình lớn hơn quyết định" đúng hướng được bao nhiêu?

Khai báo trước khi chạy (21/12), không đổi sau khi xem kết quả:

Chân trời: 12 giờ (nửa ngày) và 24 giờ (1 ngày), tính từ giá đóng nến H1. Năm kiểm tra 2019 → nay, mỗi năm chỉ huấn
luyện trên dữ liệu kết thúc trước năm đó, cách một khoảng bằng chân trời (walk-forward).

So sánh trên mọi giờ (toàn bộ):
- luon_tang: luôn đoán theo chiều hay gặp nhất của phần huấn luyện.
- bo_phieu: theo chiều bỏ phiếu 4 bot ngày (|phiếu| >= 2), còn lại bỏ qua. Phiếu ngày d dùng từ d + 46 giờ.
- gbm_lon: gradient boosting trên đặc trưng giờ + đặc trưng RSI + phiếu ngày (bản "mô hình lớn hơn" chạy được offline).

Pipeline sự kiện (bộ lọc đầu vào):
- Tầng 1: nến H1 có RSI14 cắt lên 45 khi giá trên EMA200 H1 và phiếu ngày >= 2 (mua), hoặc RSI cắt xuống 55 khi giá
  dưới EMA200 và phiếu <= -2 (bán). Đoán giá đi theo chiều tín hiệu.
- Tầng 2: mô hình phụ (gradient boosting) học trên các sự kiện của những năm trước, chấm xác suất tín hiệu đúng; chỉ giữ
  sự kiện tự tin nhất (50%, 25%, 10%), ngưỡng đặt từ các năm trước.
- Tầng 3 (LLM chấm tin, ví dụ nvidia/nemotron qua OpenRouter): không backtest được cho quá khứ vì (a) không có kho tin
  theo giờ miễn phí cho 2019–2026, (b) mô hình đã đọc dữ liệu tới ngày cắt nên chấm tin cũ là nhìn trước tương lai.
  Chỉ có thể kiểm tra tới (ghi điểm hằng giờ từ nay và chấm sau), cần khoá API của Duy.

Cổng: pipeline được coi là hơn nếu độ đúng trên sự kiện (toàn bộ, hoặc nhóm tự tin có ít nhất 100 sự kiện) hơn
"luôn tăng" trên chính các sự kiện đó với p một phía < 0,05 (kiểm định nhị thức trên số mẫu hiệu dụng n / chân trời).

Kết quả: web/data/swing_research.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import research_direction as RD  # noqa: E402
from research_arena import load as arena_load, vote_series  # noqa: E402

OUT = ROOT / "web" / "data" / "swing_research.json"
HORIZONS = (12, 24)
COVS = (1.0, 0.5, 0.25, 0.1)


def ema(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def build(h: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame, pd.Series]:
    c, f = RD.hourly_frame(h)
    r = RD.rsi(c)
    e200 = ema(c, 200)
    f["rsi_raw"] = r
    f["rsi_slope3"] = r.diff(3)
    f["dist_e200"] = np.log(c / e200)
    f["dist_e50"] = np.log(c / ema(c, 50))
    tr = pd.concat([h["high"] - h["low"], (h["high"] - c.shift()).abs(), (h["low"] - c.shift()).abs()], axis=1).max(axis=1)
    f["atr_pct"] = tr.rolling(14).mean() / c
    g, _ = arena_load()
    v = vote_series(g)
    avail = pd.Series(v.to_numpy(), index=(v.index + pd.Timedelta(hours=46)).tz_localize("UTC"))
    idx = c.index if c.index.tz is not None else c.index.tz_localize("UTC")
    vh = avail.reindex(avail.index.union(idx)).ffill().reindex(idx).fillna(0.0)
    vh.index = c.index
    f["vote"] = vh
    up = (r.shift() < 45) & (r >= 45) & (c > e200) & (vh >= 2)
    dn = (r.shift() > 55) & (r <= 55) & (c < e200) & (vh <= -2)
    sig = pd.Series(np.where(up, 1, np.where(dn, -1, 0)), index=c.index)
    return c, f, sig


def thin_count(idx: pd.DatetimeIndex, h: int) -> int:
    """Số mẫu không chồng nhau: bỏ những điểm cách điểm giữ trước chưa tới h giờ."""
    kept, last = 0, None
    for t in idx.sort_values():
        if last is None or (t - last) >= pd.Timedelta(hours=h):
            kept += 1
            last = t
    return kept


def acc_block(sel: pd.DataFrame, h: int, events: bool = False) -> dict:
    n = len(sel)
    if not n:
        return {"n": 0}
    k = int(sel["ok"].sum())
    n_eff = float(thin_count(sel.index, h)) if events else max(n / h, 1.0)
    lo, hi = RD.wilson(k / n * n_eff, n_eff)
    return {"n": n, "n_eff": round(n_eff, 1), "acc": round(k / n, 4), "ci95": [round(lo, 4), round(hi, 4)]}


def run(c: pd.Series, f: pd.DataFrame, sig: pd.Series, h: int, years: list[int]) -> dict:
    lc = np.log(c)
    fwd = lc.shift(-h) - lc
    y = (fwd > 0).astype(float).where(fwd.notna())
    data = f.replace([np.inf, -np.inf], np.nan).copy()
    cols = list(data.columns)
    data["y"], data["sig"], data["fwd"] = y, sig, fwd
    rows_all, rows_ev = [], []
    for yr in years:
        tz = c.index.tz
        start, end = pd.Timestamp(f"{yr}-01-01", tz=tz), pd.Timestamp(f"{yr + 1}-01-01", tz=tz)
        gap = pd.Timedelta(hours=h + 1)
        tr = data[data.index < start - gap].dropna(subset=["y"])
        te = data[(data.index >= start) & (data.index < end)].dropna(subset=["y"])
        if len(tr) < 2000 or len(te) < 50:
            continue
        up_rate = float(tr["y"].mean())
        gb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=200,
                                            l2_regularization=1.0, random_state=0)
        gb.fit(tr[cols], tr["y"].astype(int))
        p = gb.predict_proba(te[cols])[:, 1]
        vt = te["vote"].to_numpy()
        rows_all.append(pd.DataFrame({"year": yr, "y": te["y"], "p_gbm": p, "maj": 1.0 if up_rate >= 0.5 else 0.0,
                                      "vote_dir": np.where(vt >= 2, 1.0, np.where(vt <= -2, 0.0, np.nan))}, index=te.index))
        # sự kiện: mô hình phụ học trên sự kiện các năm trước
        ev_tr = tr[tr["sig"] != 0]
        ev_te = te[te["sig"] != 0]
        if len(ev_te) == 0:
            continue
        ok_tr = ((ev_tr["sig"] > 0) == (ev_tr["y"] > 0.5)).astype(int)
        if len(ev_tr) >= 60 and ok_tr.nunique() == 2:
            m = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.04, max_leaf_nodes=7, min_samples_leaf=20,
                                               l2_regularization=2.0, random_state=0)
            m.fit(ev_tr[cols], ok_tr)
            q = m.predict_proba(ev_te[cols])[:, 1]
        else:
            q = np.full(len(ev_te), np.nan)
        rows_ev.append(pd.DataFrame({"year": yr, "sig": ev_te["sig"], "y": ev_te["y"], "q": q, "fwd": ev_te["fwd"],
                                     "maj": 1.0 if up_rate >= 0.5 else 0.0}, index=ev_te.index))
    A = pd.concat(rows_all)
    E = pd.concat(rows_ev) if rows_ev else pd.DataFrame()
    out = {"h": h, "n_hours": len(A)}
    # toàn bộ giờ
    gb_rows = A.rename(columns={"p_gbm": "prob"})[["year", "prob", "y"]]
    out["gbm_lon"] = RD.score(gb_rows, h)["by_coverage"]
    out["luon_tang"] = acc_block(A.assign(ok=(A["maj"] == A["y"])), h)
    vsel = A.dropna(subset=["vote_dir"])
    out["bo_phieu"] = {**acc_block(vsel.assign(ok=(vsel["vote_dir"] == vsel["y"])), h),
                       "coverage_pct": round(len(vsel) / len(A) * 100, 1)}
    # sự kiện
    if len(E):
        E = E.assign(ok=((E["sig"] > 0) == (E["y"] > 0.5)))
        out["su_kien"] = {**acc_block(E, h, events=True), "per_year": round(len(E) / E["year"].nunique(), 1),
                          "maj_acc": round(float((E["maj"] == E["y"]).mean()), 4),
                          "long_share": round(float((E["sig"] > 0).mean()) * 100, 1),
                          "avg_move_pct": round(float((E["sig"] * E["fwd"]).mean()) * 100, 3)}
        covs = []
        for cov in COVS:
            if cov >= 1.0:
                sel = E
            else:
                picked = []
                for yr in sorted(E["year"].unique()):
                    cur, past = E[E["year"] == yr], E[(E["year"] < yr) & E["q"].notna()]
                    if len(past) < 30 or cur["q"].isna().all():
                        continue
                    thr = float(past["q"].quantile(1 - cov))
                    picked.append(cur[cur["q"] >= thr])
                sel = pd.concat(picked) if picked else E.iloc[:0]
            b = acc_block(sel, h, events=True)
            if b["n"]:
                k = int(sel["ok"].sum())
                n_eff = b["n_eff"]
                maj_rate = float((sel["maj"] == sel["y"]).mean())
                b["maj_acc"] = round(maj_rate, 4)
                b["p_vs_maj"] = round(float(binomtest(int(round(k / b["n"] * n_eff)), int(round(n_eff)), maj_rate, alternative="greater").pvalue), 4) if n_eff >= 5 else None
                b["avg_move_pct"] = round(float((sel["sig"] * sel["fwd"]).mean()) * 100, 3)
            covs.append({"coverage": cov, **b})
        out["su_kien_theo_do_tin"] = covs
        good = [x for x in covs if x.get("n", 0) >= 100 and x.get("p_vs_maj") is not None and x["p_vs_maj"] < 0.05 and x["acc"] > x["maj_acc"]]
        out["passed"] = bool(good)
        out["by_year"] = {int(yv): {"n": int(len(g)), "acc": round(float(g["ok"].mean()), 3)} for yv, g in E.groupby("year")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", action="store_true", help="dùng data/macro/XAUUSD_H1.csv (từ 2024-07) để thử nhanh")
    a = ap.parse_args()
    if a.local:
        h = pd.read_csv(ROOT / "data/macro/XAUUSD_H1.csv", parse_dates=["date"]).set_index("date").astype(float)
        years = [2025, 2026]
    else:
        h = RD.load_hourly()
        years = list(range(2019, pd.Timestamp.utcnow().year + 1))
    h = h[h.index.dayofweek < 5] if h.index.tz is None else h
    c, f, sig = build(h)
    print(f"Dữ liệu giờ: {len(c)} nến, {c.index[0]} → {c.index[-1]}; sự kiện {int((sig != 0).sum())}")
    res = {"generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "range": [str(c.index[0]), str(c.index[-1])],
           "test_years": years, "local": bool(a.local), "tasks": []}
    for hz in HORIZONS:
        r = run(c, f, sig, hz, years)
        res["tasks"].append(r)
        print("Lướt sóng", hz, "giờ:", json.dumps({k: v for k, v in r.items() if k != "by_year"}, ensure_ascii=False))
    if not a.local:
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        print("(chạy thử, không ghi file)")


if __name__ == "__main__":
    main()
