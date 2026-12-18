"""Mô hình to hơn có dự báo vàng tốt hơn không? Kiểm chứng walk-forward theo cỡ mô hình.

Chạy trong GitHub Actions (miễn phí vì repo công khai, cần mạng tới Hugging Face).
Hai họ mô hình, mỗi họ nhiều cỡ:
- Chronos (Amazon, Apache-2.0), dùng nguyên bản không huấn luyện thêm: bolt-tiny 9M, bolt-small 48M,
  bolt-base 205M tham số, và Chronos-2 120M (bản mới hơn).
- Gradient boosting tự huấn luyện, từ nhỏ (50 cây, 7 lá) tới lớn (800 cây, 63 lá).

Mỗi cỡ được chấm trên CÙNG các điểm kiểm tra 2019 tới nay, chống nhìn trước như research_direction.py:
gradient boosting năm k chỉ học từ dữ liệu trước năm k; ngưỡng "tự tin" lấy từ các năm trước.
Ngoài độ đúng hướng còn chấm "kỹ năng giá": sai số của trung vị dự báo so với đoán giá đứng yên
(1 - MAE mô hình / MAE đứng yên; dương là hơn đứng yên).

Kết quả: web/data/scaling_research.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import research_direction as rd  # noqa: E402

warnings.filterwarnings("ignore")

CHRONOS = [("amazon/chronos-bolt-tiny", "Chronos-Bolt tiny", 9), ("amazon/chronos-bolt-small", "Chronos-Bolt small", 48),
           ("amazon/chronos-bolt-base", "Chronos-Bolt base", 205), ("amazon/chronos-2", "Chronos-2", 120)]
GBM = [("gbm_nho", "Gradient boosting nhỏ", dict(max_iter=50, max_leaf_nodes=7, min_samples_leaf=400)),
       ("gbm_vua", "Gradient boosting vừa", dict(max_iter=200, max_leaf_nodes=15, min_samples_leaf=200)),
       ("gbm_lon", "Gradient boosting lớn", dict(max_iter=800, max_leaf_nodes=63, min_samples_leaf=50))]
LEVELS = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


def _quantiles(pipe, ctxs, H):
    """Trả mảng (số chuỗi, H, 9). Chronos-Bolt trả tensor; Chronos-2 trả danh sách theo từng chuỗi."""
    q, _ = pipe.predict_quantiles(ctxs, prediction_length=H, quantile_levels=LEVELS)
    if isinstance(q, (list, tuple)):
        q = np.stack([np.asarray(x.detach().cpu() if hasattr(x, "detach") else x).reshape(-1, H, len(LEVELS))[0] for x in q])
    else:
        q = q.detach().cpu().numpy() if hasattr(q, "detach") else np.asarray(q)
    return q


def chronos_run(model_id: str, price: pd.Series, origins: pd.DatetimeIndex, horizons: list[int], ctx: int):
    import torch
    from chronos import BaseChronosPipeline

    pipe = BaseChronosPipeline.from_pretrained(model_id, device_map="cpu", torch_dtype=torch.float32)
    pos = [p for p in price.index.get_indexer(origins) if p >= ctx]
    vals = price.to_numpy()
    H = max(horizons)
    prob = {h: {} for h in horizons}
    med = {h: {} for h in horizons}
    for i in range(0, len(pos), 64):
        chunk = pos[i:i + 64]
        ctxs = [torch.tensor(vals[p - ctx + 1:p + 1], dtype=torch.float32) for p in chunk]
        q = _quantiles(pipe, ctxs, H)
        for j, p in enumerate(chunk):
            last = vals[p]
            for h in horizons:
                qs = np.sort(q[j, h - 1, :])
                prob[h][price.index[p]] = 1 - float(np.interp(last, qs, LEVELS, left=0.05, right=0.95))
                med[h][price.index[p]] = float(qs[4])
    return {h: pd.Series(v) for h, v in prob.items()}, {h: pd.Series(v) for h, v in med.items()}


def gbm_run(price, feats, h, years, unit, params):
    lc = np.log(price)
    fwd = lc.shift(-h) - lc
    data = feats.replace([np.inf, -np.inf], np.nan).assign(y=(fwd > 0).astype(float).where(fwd.notna()))
    cols = list(feats.columns)
    out = []
    for yr in years:
        start = pd.Timestamp(f"{yr}-01-01", tz=price.index.tz)
        end = pd.Timestamp(f"{yr + 1}-01-01", tz=price.index.tz)
        gap = pd.Timedelta(days=h + 1) if unit == "d" else pd.Timedelta(hours=h + 1)
        tr = data[data.index < start - gap].dropna(subset=cols + ["y"])
        te = data[(data.index >= start) & (data.index < end)].dropna(subset=cols + ["y"])
        if len(tr) < 500 or len(te) < 20:
            continue
        gb = HistGradientBoostingClassifier(learning_rate=0.04, l2_regularization=1.0, random_state=0, **params)
        gb.fit(tr[cols].to_numpy(), tr["y"].to_numpy().astype(int))
        out.append(pd.DataFrame({"year": yr, "y": te["y"], "prob": gb.predict_proba(te[cols].to_numpy())[:, 1]}, index=te.index))
    return pd.concat(out) if out else pd.DataFrame(columns=["year", "y", "prob"])


def summary(df: pd.DataFrame, h: int) -> dict:
    s = rd.score(df, h)
    cov = {f"{int(c['coverage'] * 100)}": {"acc": c["acc"], "ci95": c["ci95"], "n_eff": c["n_eff"]} for c in s["by_coverage"]}
    return {"acc_all": cov["100"]["acc"], "ci_all": cov["100"]["ci95"], "acc_top10": cov["10"]["acc"],
            "ci_top10": cov["10"]["ci95"], "n_eff_top10": cov["10"]["n_eff"], "n_eff": cov["100"]["n_eff"]}


def price_skill(med: pd.Series, price: pd.Series, h: int) -> float | None:
    fut = price.shift(-h).reindex(med.index)
    last = price.reindex(med.index)
    ok = fut.notna() & last.notna()
    if ok.sum() < 30:
        return None
    mae_m = float(np.mean(np.abs(np.log(fut[ok] / med[ok]))))
    mae_rw = float(np.mean(np.abs(np.log(fut[ok] / last[ok]))))
    return round(1 - mae_m / mae_rw, 4)


def run_freq(label_unit, price, feats, years, specs, every, ctx, models, log):
    tasks = []
    lc = np.log(price)
    t0 = pd.Timestamp(f"{years[0]}-01-01", tz=price.index.tz)
    origins = price.index[price.index >= t0][::every]
    horizons = [h for h, _ in specs]
    chron = {}
    for mid, name, size in models:
        t = time.time()
        try:
            chron[mid] = chronos_run(mid, price, origins, horizons, ctx)
            log(f"{name} ({label_unit}): {len(origins)} điểm, {time.time() - t:.0f}s")
        except Exception as exc:  # noqa: BLE001 - một cỡ lỗi thì vẫn chấm các cỡ còn lại
            log(f"{name} lỗi: {type(exc).__name__}: {str(exc)[:160]}")
    for h, label in specs:
        y = (lc.shift(-h) - lc > 0).astype(float).where((lc.shift(-h) - lc).notna())
        rows = []
        for key, name, params in GBM:
            t = time.time()
            df = gbm_run(price, feats, h, years, label_unit, params)
            df = df[df.index.isin(origins)]
            rows.append({"key": key, "name": name, "family": "gbm", "size": params["max_iter"] * params["max_leaf_nodes"],
                         **summary(df, h)})
            log(f"{label} {name}: {time.time() - t:.0f}s")
        for mid, name, size in models:
            if mid not in chron:
                continue
            p, m = chron[mid]
            df = pd.DataFrame({"prob": p[h], "y": y.reindex(p[h].index)}).dropna()
            df["year"] = df.index.year
            rows.append({"key": mid.split("/")[-1], "name": name, "family": "chronos", "params_m": size,
                         **summary(df, h), "price_skill": price_skill(m[h], price, h)})
        base = pd.DataFrame({"y": y.reindex(origins)}).dropna()
        tasks.append({"freq": label_unit, "h": h, "label": label, "up_rate": round(float(base["y"].mean()), 4),
                      "n": int(len(base)), "rows": rows})
    return tasks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="web/data/scaling_research.json")
    ap.add_argument("--models", default=",".join(m for m, _, _ in CHRONOS))
    ap.add_argument("--skip-hourly", action="store_true")
    args = ap.parse_args()
    want = [m for m in CHRONOS if m[0] in args.models.split(",")]
    logs: list[str] = []

    def log(msg: str) -> None:
        print(msg, flush=True)
        logs.append(msg)

    years = list(range(2019, datetime.now(timezone.utc).year + 1))
    g, fd = rd.daily_frame()
    res = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "test_years": years}
    res["tasks"] = run_freq("d", g, fd, years, [(1, "1 ngày"), (5, "5 ngày"), (20, "20 ngày")], 1, 512, want, log)
    if not args.skip_hourly:
        try:
            c, fh = rd.hourly_frame(rd.load_hourly())
            res["tasks"] += run_freq("h", c, fh, years, [(1, "1 giờ"), (24, "24 giờ")], 24, 512, want, log)
        except Exception as exc:  # noqa: BLE001
            log(f"Dữ liệu giờ lỗi: {type(exc).__name__}: {exc}")
    res["log"] = logs
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for t in res["tasks"]:
        print(f"[{t['label']}] tăng {t['up_rate']:.3f} | " + ", ".join(
            f"{r['name']}={r['acc_all']}/{r['acc_top10']}" + (f" skill {r.get('price_skill')}" if r["family"] == "chronos" else "")
            for r in t["rows"]))


if __name__ == "__main__":
    main()
