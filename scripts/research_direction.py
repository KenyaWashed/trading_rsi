"""Kiểm chứng walk-forward: dự báo đúng HƯỚNG giá vàng được bao nhiêu phần trăm?

Chạy trong GitHub Actions (cần mạng tới Hugging Face). So sánh trên cùng các ngày/giờ kiểm tra:
- luôn đoán tăng, động lượng (theo hướng cũ), hồi quy logistic, gradient boosting (scikit-learn),
- Chronos-Bolt (amazon/chronos-bolt-small, Apache-2.0) dự báo không huấn luyện thêm (zero-shot).

Chống nhìn trước: mỗi năm kiểm tra chỉ huấn luyện trên dữ liệu kết thúc trước năm đó, có khoảng
trống bằng chân trời dự báo. Ngưỡng "tự tin" của năm k lấy từ dự báo ngoài mẫu của các năm trước k,
không lấy từ chính năm k. Nhãn chồng nhau khi chân trời > 1, nên số mẫu hiệu dụng = n / chân trời.

Kết quả: web/data/direction_research.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

warnings.filterwarnings("ignore")
COVERAGES = (1.0, 0.5, 0.25, 0.1)
HF60 = "https://huggingface.co/datasets/bunqi/OANDA_XAUUSD_Gold/resolve/main/60/"


# ---------------- dữ liệu ----------------
def load_hourly(start: str = "2015-01-01") -> pd.DataFrame:
    import httpx

    from trading_channels.xauusd.data import load_parquet

    cache = ROOT / "data/xauusd_hf60"
    cache.mkdir(parents=True, exist_ok=True)
    frames = []
    months = pd.period_range(start=start, end=pd.Timestamp.utcnow().strftime("%Y-%m-%d"), freq="M")
    with httpx.Client(follow_redirects=True, timeout=120.0) as client:
        for p in months:
            name = f"OANDA_XAUUSD_Gold_60_{p.start_time:%Y-%m-%d}_to_{p.end_time:%Y-%m-%d}.parquet"
            local = cache / name
            if not local.exists():
                r = client.get(HF60 + name)
                if r.status_code == 404:
                    continue
                r.raise_for_status()
                local.write_bytes(r.content)
            frames.append(load_parquet(local))
    df = pd.concat(frames).sort_index()
    return df[~df.index.duplicated()][["open", "high", "low", "close"]].astype(float)


def read_csv(name: str) -> pd.Series | None:
    f = ROOT / "data/macro" / f"{name}.csv"
    if not f.exists():
        return None
    d = pd.read_csv(f, parse_dates=["date"]).set_index("date")["close"].astype(float)
    return d[d > 0].sort_index()


def rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def price_features(c: pd.Series, lags: tuple[int, ...], vol_n: int) -> pd.DataFrame:
    lc = np.log(c)
    f = pd.DataFrame(index=c.index)
    for k in lags:
        f[f"r{k}"] = lc.diff(k)
    f["rsi14"] = rsi(c) / 100 - 0.5
    f["vol"] = lc.diff().rolling(vol_n).std()
    for k in (lags[-2], lags[-1]):
        f[f"dma{k}"] = lc - lc.rolling(k).mean()
    f["r1_over_vol"] = f[f"r{lags[0]}"] / f["vol"]
    return f


def daily_frame() -> tuple[pd.Series, pd.DataFrame]:
    g = read_csv("XAUUSD_D")
    fut = read_csv("GOLD_FUT")
    if fut is not None and g is not None and fut.index[-1] > g.index[-1]:  # nối phần mới bằng hợp đồng tương lai, chỉnh chênh lệch
        common = g.index.intersection(fut.index)[-20:]
        ratio = float((g.loc[common] / fut.loc[common]).median())
        g = pd.concat([g, fut[fut.index > g.index[-1]] * ratio])
    g = g[g.index >= "2010-01-01"]
    f = price_features(g, (1, 2, 5, 10, 20, 60, 200), 20)
    f["dow"] = g.index.dayofweek
    for name, kind in (("DXY", "ret"), ("US10Y", "diff"), ("SPX", "ret"), ("VIX", "lvl"), ("SILVER", "ret"),
                       ("OIL", "ret"), ("GVZ", "lvl"), ("REAL10Y", "diff"), ("EURUSD", "ret")):
        s = read_csv(name)
        if s is None:
            continue
        s = s.reindex(g.index, method="ffill")
        base = np.log(s) if kind == "ret" else s
        for k in (1, 5, 20):
            f[f"{name}_{k}"] = base.diff(k) if kind != "lvl" else s.pct_change(k)
        if kind == "lvl":
            f[f"{name}_z"] = (s - s.rolling(250).mean()) / s.rolling(250).std()
    return g, f


def hourly_frame(h: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    c = h["close"]
    f = price_features(c, (1, 2, 4, 8, 24, 120, 480), 24)
    f["hour"] = c.index.hour
    f["dow"] = c.index.dayofweek
    hi, lo = h["high"].rolling(24).max(), h["low"].rolling(24).min()
    f["pos24"] = (c - lo) / (hi - lo).replace(0, np.nan) - 0.5
    f["range_vol"] = np.log(h["high"] / h["low"]).rolling(24).mean()
    return c, f


# ---------------- đánh giá ----------------
def wilson(k: float, n: float) -> tuple[float, float]:
    if n <= 0:
        return (float("nan"), float("nan"))
    p, z = k / n, 1.96
    d = 1 + z * z / n
    m = (p + z * z / (2 * n)) / d
    w = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (m - w, m + w)


def score(rows: pd.DataFrame, h: int) -> dict:
    """rows: cột year, prob (P tăng), y (1 tăng / 0 giảm). Trả độ đúng theo mức bao phủ."""
    out = []
    rows = rows.dropna(subset=["prob"]).sort_index()
    years = sorted(rows["year"].unique())
    for cov in COVERAGES:
        picked = []
        for i, yr in enumerate(years):
            cur = rows[rows["year"] == yr]
            conf = (cur["prob"] - 0.5).abs()
            if cov >= 1.0:
                picked.append(cur)
                continue
            past = rows[rows["year"] < yr]
            if len(past) < 50:
                continue  # chưa có năm ngoài mẫu trước đó để đặt ngưỡng
            thr = float((past["prob"] - 0.5).abs().quantile(1 - cov))
            picked.append(cur[conf >= thr])
        sel = pd.concat(picked) if picked else rows.iloc[:0]
        n = len(sel)
        k = int(((sel["prob"] >= 0.5).astype(int) == sel["y"]).sum()) if n else 0
        n_eff = n / h
        lo, hi = wilson(k / n * n_eff if n else 0, n_eff)
        out.append({"coverage": cov, "n": n, "n_eff": round(n_eff, 1), "acc": round(k / n, 4) if n else None,
                    "ci95": [round(lo, 4), round(hi, 4)] if n else None})
    by_year = {int(y): round(float(((g["prob"] >= 0.5).astype(int) == g["y"]).mean()), 4)
               for y, g in rows.groupby("year")}
    return {"by_coverage": out, "by_year": by_year}


def walk_forward(price: pd.Series, feats: pd.DataFrame, h: int, test_years: list[int], unit: str) -> dict[str, pd.DataFrame]:
    lc = np.log(price)
    fwd = lc.shift(-h) - lc
    data = feats.copy()
    data["y"] = (fwd > 0).astype(float).where(fwd.notna())
    data["fwd"] = fwd
    data = data.replace([np.inf, -np.inf], np.nan)
    cols = [c for c in feats.columns]
    res: dict[str, list[pd.DataFrame]] = {"luon_tang": [], "dong_luong": [], "logistic": [], "gbm": []}
    for yr in test_years:
        start = pd.Timestamp(f"{yr}-01-01", tz=price.index.tz)
        end = pd.Timestamp(f"{yr + 1}-01-01", tz=price.index.tz)
        gap = pd.Timedelta(days=h + 1) if unit == "d" else pd.Timedelta(hours=h + 1)
        tr = data[(data.index < start - gap)].dropna(subset=cols + ["y"])
        te = data[(data.index >= start) & (data.index < end)].dropna(subset=cols + ["y"])
        if len(tr) < 500 or len(te) < 20:
            continue
        base = pd.DataFrame({"year": yr, "y": te["y"]}, index=te.index)
        up_rate = float(tr["y"].mean())
        res["luon_tang"].append(base.assign(prob=0.5 + 0.0001 if up_rate >= 0.5 else 0.5 - 0.0001))
        mom = te[f"r{h}"] if f"r{h}" in te else te[cols[0]]
        res["dong_luong"].append(base.assign(prob=0.5 + np.tanh(mom / te["vol"] / math.sqrt(h)) * 0.25))
        X, y = tr[cols].to_numpy(), tr["y"].to_numpy().astype(int)
        lr = make_pipeline(StandardScaler(), LogisticRegression(C=0.05, max_iter=500))
        lr.fit(X, y)
        res["logistic"].append(base.assign(prob=lr.predict_proba(te[cols].to_numpy())[:, 1]))
        gb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.04, max_leaf_nodes=15,
                                            min_samples_leaf=200, l2_regularization=1.0, random_state=0)
        gb.fit(X, y)
        res["gbm"].append(base.assign(prob=gb.predict_proba(te[cols].to_numpy())[:, 1]))
    return {k: pd.concat(v) for k, v in res.items() if v}


def chronos_probs(price: pd.Series, origins: pd.DatetimeIndex, horizons: list[int], ctx: int, model_id: str) -> dict[int, pd.Series]:
    import torch
    from chronos import BaseChronosPipeline

    pipe = BaseChronosPipeline.from_pretrained(model_id, device_map="cpu", torch_dtype=torch.float32)
    levels = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    pos = price.index.get_indexer(origins)
    vals = price.to_numpy()
    out = {h: {} for h in horizons}
    H = max(horizons)
    batch = 128
    for i in range(0, len(pos), batch):
        chunk = [p for p in pos[i:i + batch] if p >= ctx]
        if not chunk:
            continue
        ctxs = [torch.tensor(vals[p - ctx + 1:p + 1], dtype=torch.float32) for p in chunk]
        q, _ = pipe.predict_quantiles(ctxs, prediction_length=H, quantile_levels=levels)
        q = q.numpy()
        for j, p in enumerate(chunk):
            last = vals[p]
            for h in horizons:
                qs = q[j, h - 1, :]
                # P(tăng) = 1 - F(last), nội suy tuyến tính giữa các phân vị
                pr = 1 - float(np.interp(last, qs, levels, left=0.05, right=0.95))
                out[h][price.index[p]] = pr
    return {h: pd.Series(v) for h, v in out.items()}


def run(task_spec, price, feats, unit, test_years, chronos_id, chronos_every, ctx, log):
    tasks = []
    for h, label in task_spec:
        t0 = time.time()
        preds = walk_forward(price, feats, h, test_years, unit)
        lc = np.log(price)
        y = (lc.shift(-h) - lc > 0).astype(float).where((lc.shift(-h) - lc).notna())
        tasks.append({"freq": unit, "h": h, "label": label, "preds": preds, "y": y})
        log(f"{label}: sklearn xong trong {time.time() - t0:.0f}s")
    if chronos_id:
        try:
            idx = price.index[(price.index >= pd.Timestamp(f"{test_years[0]}-01-01", tz=price.index.tz))][::chronos_every]
            t0 = time.time()
            cp = chronos_probs(price, idx, [t["h"] for t in tasks], ctx, chronos_id)
            log(f"Chronos {unit}: {len(idx)} điểm trong {time.time() - t0:.0f}s")
            for t in tasks:
                s = cp[t["h"]]
                df = pd.DataFrame({"prob": s, "y": t["y"].reindex(s.index)}).dropna()
                df["year"] = df.index.year
                t["preds"]["chronos"] = df
        except Exception as exc:  # noqa: BLE001 - Chronos lỗi thì vẫn giữ kết quả còn lại
            log(f"Chronos lỗi: {type(exc).__name__}: {exc}")
    out = []
    for t in tasks:
        y = t["y"]
        models = {}
        for name, df in t["preds"].items():
            # so sánh trên cùng các điểm: Chronos chỉ chạy trên mẫu thưa, nên báo kèm 'luon_tang' trên đúng các điểm đó
            models[name] = score(df, t["h"])
            if name == "chronos":
                same = t["preds"]["gbm"].reindex(df.index).dropna() if "gbm" in t["preds"] else None
                if same is not None and len(same):
                    models["gbm_cung_diem_chronos"] = score(same, t["h"])
        te = y[y.index >= pd.Timestamp(f"{test_years[0]}-01-01", tz=y.index.tz)].dropna()
        out.append({"freq": t["freq"], "h": t["h"], "label": t["label"], "up_rate_test": round(float(te.mean()), 4),
                    "n_test": int(len(te)), "models": models})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="web/data/direction_research.json")
    ap.add_argument("--chronos", default="amazon/chronos-bolt-small")
    ap.add_argument("--skip-hourly", action="store_true")
    args = ap.parse_args()
    logs: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        logs.append(msg)

    years = list(range(2019, datetime.now(timezone.utc).year + 1))
    g, fd = daily_frame()
    res = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "daily_range": [str(g.index[0].date()), str(g.index[-1].date())], "test_years": years}
    res["tasks"] = run([(1, "1 ngày"), (5, "5 ngày"), (20, "20 ngày")], g, fd, "d", years, args.chronos, 1, 256, log)
    if not args.skip_hourly:
        try:
            hh = load_hourly()
            c, fh = hourly_frame(hh)
            res["hourly_range"] = [str(c.index[0]), str(c.index[-1])]
            res["tasks"] += run([(1, "1 giờ"), (4, "4 giờ"), (24, "24 giờ")], c, fh, "h", years, args.chronos, 7, 512, log)
        except Exception as exc:  # noqa: BLE001
            log(f"Dữ liệu giờ lỗi: {type(exc).__name__}: {exc}")
    res["log"] = logs
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for t in res["tasks"]:
        best = []
        for m, s in t["models"].items():
            for c in s["by_coverage"]:
                if c["acc"] is not None:
                    best.append((c["acc"], m, c["coverage"], c["n_eff"]))
        line = ", ".join(f"{m}@{int(cv * 100)}%={a:.3f}(n_eff {ne})" for a, m, cv, ne in sorted(best, reverse=True)[:6])
        print(f"[{t['label']}] tăng {t['up_rate_test']:.3f} | {line}")


if __name__ == "__main__":
    main()
