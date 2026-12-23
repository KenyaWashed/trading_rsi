"""Behavioral Rubrics cho agent VN30: tiến hoá "bộ khung" (prompt và bộ nhớ quy tắc) từ những lần lỗ, giữ nguyên trọng số mô hình.

Ý tưởng từ "From Failures to Evolution: Behavioral Rubrics for Self-Evolving Agent Harnesses" (arXiv 2612.33053): rút ra quy tắc
hành vi (làm gì, khi nào áp dụng, ranh giới) từ bằng chứng chạy thật, rồi dùng quy tắc đó sửa bộ khung của agent, không đổi trọng số.

Khai báo 23/12 trước khi chạy, không đổi sau khi xem kết quả:
- Mô hình: LLM miễn phí trên Cloudflare Workers AI, gọi từ Worker "trading" (xem web/src/worker.js, lớp HarnessExp). Thử lần lượt
  @cf/google/gemma-4-26b-a4b-it, @cf/openai/gpt-oss-20b, @cf/openai/gpt-oss-120b; dùng mô hình đầu tiên chạy được cho cả hai nhánh.
  Giới hạn riêng 5.000 neuron mỗi ngày UTC (cộng với nhật ký chấm tin 3.000 vẫn dưới mức miễn phí 10.000).
- Dữ liệu: 27 mã VN30 hiện tại (Yahoo .VN), mỗi 5 phiên một quyết định từ 2024-07-01. Mỗi tuần, tên mã bị thay bằng mã ngẫu nhiên
  S1..S27 và không có ngày tháng, để mô hình khó nhớ lại giá đã biết. Mô hình chỉ thấy chỉ báo tại thời điểm quyết định.
- Nhánh A (bộ khung cố định): cùng prompt mọi tuần. Nhánh B (bộ khung tiến hoá): cứ 4 tuần, mô hình đọc những lần chọn mã lỗ và lãi
  gần đây của chính nhánh B (chỉ những tuần đã có kết quả), viết lại tối đa 6 quy tắc hành vi (hành vi, ngữ cảnh, ranh giới), và
  các quy tắc này được thêm vào prompt từ tuần sau. Lịch sử phiên bản quy tắc được lưu kèm bằng chứng đã dùng.
- Danh mục: tối đa 3 mã chia đều hoặc để tiền, giữ 5 phiên, phí 0,4% mỗi tuần có mã (coi như đổi hết danh mục).
- 2024-07 tới 2024-12 là giai đoạn khởi động, 2025-01 tới nay giữ riêng để kiểm tra.
- So sánh trên cùng các tuần: nhánh A, agent task evolution vòng 0 và vòng 2 (scripts/research_task_evolution.py), luật RSI hiện tại,
  giữ đều 27 mã.
- Cổng: nhánh B hơn nhánh A trên các tuần giữ riêng với p một phía < 0,05 (kiểm định cặp theo tuần) và Sharpe cao hơn.
Kết quả: web/data/harness_rubrics.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_task_evolution as te  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEEKS_DIR = ROOT / "web" / "data" / "harness"
OUT = ROOT / "web" / "data" / "harness_rubrics.json"
URL = "https://trading.dktr.workers.dev/api/harness/state"
START, HOLDOUT, H, COST = "2024-07-01", "2025-01-01", 5, 0.004
SHOW = ["r5", "r20", "r60", "rsi14", "rsi2", "d50", "d200", "vol20", "vratio"]


def week_dates(C: pd.DataFrame) -> list[pd.Timestamp]:
    idx = C.index[C.index >= START]
    last_ok = len(C.index) - 1 - H
    out = []
    for i in range(0, len(idx), H):
        pos = C.index.get_loc(idx[i])
        if pos <= last_ok:
            out.append(idx[i])
    return out


def prep(P: pd.DataFrame, C: pd.DataFrame) -> None:
    WEEKS_DIR.mkdir(parents=True, exist_ok=True)
    for f in WEEKS_DIR.glob("w*.json"):
        f.unlink()
    dates = week_dates(C)
    rng = random.Random(2612)
    for i, d in enumerate(dates):
        day = P.loc[[d]].dropna(subset=SHOW + ["fwd"])
        syms = list(day["sym"])
        ids = [f"S{k}" for k in range(1, len(syms) + 1)]
        rng.shuffle(ids)
        stocks = []
        fwd = {}
        for sid, (_, r) in sorted(zip(ids, day.iterrows()), key=lambda x: int(x[0][1:])):
            stocks.append({"id": sid, **{k: round(float(r[k]) * (100 if k in ("r5", "r20", "r60", "d50", "d200", "vol20") else 1), 2) for k in SHOW}})
            fwd[sid] = round(float(r["fwd"]), 5)
        m = day.iloc[0]
        doc = {"week": i, "holdout": bool(d >= pd.Timestamp(HOLDOUT)), "market": {"r5": round(float(m["m5"]) * 100, 2), "r20": round(float(m["m20"]) * 100, 2),
                                                                             "above_sma200": bool(m["m_up"] > 0.5)},
               "stocks": stocks, "fwd": fwd}
        (WEEKS_DIR / f"w{i:03d}.json").write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    meta = {"n_weeks": len(dates), "first": str(dates[0].date()), "last": str(dates[-1].date()),
            "holdout_from_week": next(i for i, d in enumerate(dates) if d >= pd.Timestamp(HOLDOUT)), "dates": [str(d.date()) for d in dates]}
    (WEEKS_DIR / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    print("Đã ghi", len(dates), "tuần,", meta["first"], "→", meta["last"], "giữ riêng từ tuần", meta["holdout_from_week"])


def weekly_ret(picks: list[str], fwd: dict) -> float:
    got = [fwd[p] for p in picks if p in fwd]
    return float(np.mean(got)) - COST if got else 0.0


def sharpe(r: pd.Series) -> float | None:
    return round(float(r.mean() / r.std() * math.sqrt(252 / H)), 2) if len(r) > 5 and r.std() > 0 else None


def stats(r: pd.Series) -> dict:
    if r.empty:
        return {}
    eq = (1 + r).cumprod()
    return {"weeks": int(len(r)), "total_pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "sharpe": sharpe(r),
            "max_dd_pct": round(float((eq / eq.cummax() - 1).min()) * 100, 1), "hit_pct": round(float((r > 0).mean()) * 100, 1)}


def paired(a: pd.Series, b: pd.Series) -> dict:
    d = (a - b).dropna()
    n = len(d)
    if n < 10 or d.std() == 0:
        return {"n": n, "p": None}
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(n)))
    return {"n": n, "mean_diff_pct": round(float(d.mean()) * 100, 3), "p": round(0.5 * math.erfc(t / math.sqrt(2)), 4)}


def evaluate(P: pd.DataFrame, C: pd.DataFrame) -> None:
    import httpx
    meta = json.loads((WEEKS_DIR / "meta.json").read_text())
    st = httpx.get(URL, timeout=60, headers={"User-Agent": "Mozilla/5.0 (research job)"}).json()
    dates = [pd.Timestamp(x) for x in meta["dates"]]
    probs, _ = te.walk_probs(P, C)
    rule = te.vn_rule(C)
    rows = []
    dec = {(d["arm"], d["week"]): d for d in st.get("decisions", [])}
    for i, d in enumerate(dates):
        if ("A", i) not in dec or ("B", i) not in dec:
            continue
        doc = json.loads((WEEKS_DIR / f"w{i:03d}.json").read_text())
        fwd = doc["fwd"]
        rA = weekly_ret(dec[("A", i)]["picks"], fwd)
        rB = weekly_ret(dec[("B", i)]["picks"], fwd)
        day = P.loc[[d]]
        hold = float(day["fwd"].mean())
        r_te = {}
        for k in (0, 2):
            pr = probs[k].xs(d, level=0) if d in probs[k].index.get_level_values(0) else pd.Series(dtype=float)
            pick = pr[pr > te.THR].sort_values(ascending=False).head(te.TOPK)
            got = day.set_index("sym").loc[[s for s in pick.index if s in set(day["sym"])], "fwd"] if len(pick) else []
            r_te[k] = float(np.mean(got)) - COST if len(got) else 0.0
        pos = C.index.get_loc(d)
        span = C.index[pos + 1:pos + 1 + H]
        r_rule = float((1 + rule.reindex(span).fillna(0)).prod() - 1)
        rows.append({"date": d, "week": i, "holdout": bool(doc["holdout"]), "arm_a": rA, "arm_b": rB, "te_r0": r_te[0], "te_r2": r_te[2], "rule": r_rule, "hold": hold})
    df = pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()
    cols = ["arm_a", "arm_b", "te_r0", "te_r2", "rule", "hold"]
    res = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "model": st.get("model"), "progress": st.get("progress"),
           "n_weeks_total": meta["n_weeks"], "holdout_from": HOLDOUT, "period": [meta["first"], meta["last"]],
           "rubrics": st.get("rubrics", []), "usage": st.get("usage", [])}
    if len(df):
        hd, wu = df[df["holdout"]], df[~df["holdout"]]
        res.update({"weeks_done": int(len(df)), "warmup": {k: stats(wu[k]) for k in cols}, "holdout": {k: stats(hd[k]) for k in cols},
                    "gate": {"b_vs_a": paired(hd["arm_b"], hd["arm_a"]), "b_vs_te_r0": paired(hd["arm_b"], hd["te_r0"]), "b_vs_rule": paired(hd["arm_b"], hd["rule"]),
                             "b_vs_hold": paired(hd["arm_b"], hd["hold"])},
                    "cash_weeks": {"arm_a": int(sum(1 for i in df["week"] if not dec[("A", i)]["picks"])), "arm_b": int(sum(1 for i in df["week"] if not dec[("B", i)]["picks"]))}})
        g = res["gate"]["b_vs_a"]
        hb, ha = res["holdout"]["arm_b"].get("sharpe"), res["holdout"]["arm_a"].get("sharpe")
        res["complete"] = bool(len(df) >= meta["n_weeks"])
        res["passed"] = bool(res["complete"] and g.get("p") is not None and g["p"] < 0.05 and hb is not None and ha is not None and hb > ha)
        for part in ("warmup", "holdout"):
            for k in cols:
                print("Kết quả", part, k, res[part][k])
        print("Cổng", json.dumps(res["gate"], ensure_ascii=False), "xong:", res["complete"], "qua:", res["passed"])
    else:
        res.update({"weeks_done": 0, "complete": False, "passed": False})
        print("Chưa có tuần nào chạy xong.")
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["prep", "eval"])
    ap.add_argument("--synthetic", action="store_true")
    a = ap.parse_args()
    px = te.load(a.synthetic)
    print("Mã có dữ liệu:", len(px))
    P, C = te.panel(px)
    if a.mode == "prep":
        prep(P, C)
    else:
        evaluate(P, C)


if __name__ == "__main__":
    main()
