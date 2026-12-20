"""Tối ưu bot vàng RSI PK DCA mà không học vẹt: kiểm chứng walk-forward nhiều năm.

Chạy trong GitHub Actions (cần mạng tới Hugging Face, nến 5 phút OANDA).

1. Mỗi bộ tham số trong một lưới nhỏ, khai báo trước (GRID), chạy trên toàn bộ dữ liệu từ START,
   vốn 10.000 USD, cỡ lệnh theo rủi ro (RISK_PCT % vốn mỗi lệnh nếu chạm cắt lỗ), spread 0,25 + trượt 0,05 USD/oz.
2. Walk-forward theo năm: đầu mỗi năm Y, chọn bộ có Sharpe ngày cao nhất trên mọi năm trước Y (cần ít nhất
   MIN_TRADES lệnh), rồi ghi kết quả của bộ đó trong năm Y. Nối các năm thành một đường vốn ngoài mẫu.
3. So với: bộ mặc định của hướng dẫn EA (cùng cỡ lệnh theo rủi ro), bộ mặc định với 1 lot cố định như người bán,
   giữ vàng, và đứng ngoài.
4. Cổng khoá (viết trước khi chạy): chỉ khuyên đổi tham số khi lợi nhuận tháng của walk-forward hơn bộ mặc định,
   kiểm định cặp một phía p < 0,05, và Sharpe ngoài mẫu dương. Không qua thì giữ mặc định.

Kết quả: web/data/bot_research.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd import data as xd  # noqa: E402
from trading_channels.xauusd.backtest import BacktestConfig, run_backtest  # noqa: E402
from trading_channels.xauusd.strategy import PRESETS, StrategyParams  # noqa: E402

START = "2016-01-01"
RISK_PCT = 0.5
MIN_TRADES = 40
ALPHA = 0.05
COST = dict(spread=0.25, slippage=0.05)
GRID = {
    "levels": [(40.0, 60.0), (45.0, 55.0), (50.0, 50.0)],
    "sl_atr": [1.0, 1.5, 2.0],
    "trail_atr": [2.0, 3.0, 4.0],
    "max_orders": [1, 3, 6],
    "filters": ["day_du", "chi_h4"],
}
OUT = ROOT / "web" / "data" / "bot_research.json"
M15: pd.DataFrame | None = None


def params_of(c: dict) -> StrategyParams:
    base = PRESETS["rsi_pk_dca"]
    kw = dict(rsi_buy_level=c["levels"][0], rsi_sell_level=c["levels"][1], sl_atr=c["sl_atr"], trail_atr=c["trail_atr"],
              max_orders=c["max_orders"], enable_dca=c["max_orders"] > 1, trail_from_first=c["max_orders"] == 1)
    if c["filters"] == "chi_h4":
        kw.update(use_ema_h1=False, divergence_pause=False)
    return replace(base, **kw, tags=())


def key_of(c: dict) -> str:
    return f"rsi{c['levels'][0]:.0f}-{c['levels'][1]:.0f}_sl{c['sl_atr']}_tr{c['trail_atr']}_n{c['max_orders']}_{c['filters']}"


def daily_equity(res) -> pd.Series:
    return res["equity"]


def run_one(args) -> dict:
    key, p, cfg = args
    t0 = time.time()
    r = run_backtest(M15, p, cfg)
    eq = r.equity["equity"].resample("1D").last().dropna()
    eq = eq[eq.index.dayofweek < 5]
    m = r.metrics
    cl = r.clusters
    yearly_trades = {}
    if len(cl):
        yt = pd.to_datetime(cl["open_time"]).dt.year.value_counts()
        yearly_trades = {int(k): int(v) for k, v in yt.items()}
    return {"key": key, "eq": eq, "blown": bool(m.get("stopped_out")) or float(eq.min()) <= 0, "secs": round(time.time() - t0, 1),
            "trades": int(m.get("clusters") or 0), "yearly_trades": yearly_trades,
            "pf": m.get("profit_factor"), "win": m.get("cluster_win_rate")}


def rets_of(eq: pd.Series) -> pd.Series:
    e = eq.clip(lower=1e-6)
    r = e.pct_change().fillna(0.0)
    r[eq.shift(1) <= 0] = 0.0
    return r


def sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * math.sqrt(252)) if len(r) > 20 and r.std() > 0 else -9.0


def stats(r: pd.Series) -> dict:
    if not len(r):
        return {}
    eq = (1 + r).cumprod()
    yrs = max(len(r) / 252, 1e-9)
    dd = float((eq / eq.cummax() - 1).min())
    return {"total_pct": round((float(eq.iloc[-1]) - 1) * 100, 1), "cagr_pct": round((float(eq.iloc[-1]) ** (1 / yrs) - 1) * 100, 1),
            "max_dd_pct": round(dd * 100, 1), "sharpe": round(sharpe(r), 2)}


def paired_monthly(a: pd.Series, b: pd.Series) -> dict:
    """a, b: lợi nhuận ngày. Kiểm định một phía: tháng của a hơn tháng của b?"""
    ma = (1 + a).groupby(a.index.tz_localize(None).to_period("M")).prod() - 1
    mb = (1 + b).groupby(b.index.tz_localize(None).to_period("M")).prod() - 1
    d = (ma - mb).dropna()
    n = len(d)
    if n < 6 or d.std() == 0:
        return {"n": n, "p": None}
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(n)))
    return {"n": n, "mean_diff_pct": round(float(d.mean()) * 100, 2), "p": round(0.5 * math.erfc(t / math.sqrt(2)), 4)}


def main() -> None:
    global M15
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=START)
    ap.add_argument("--end", default=pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"))
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--mode", choices=["grid", "risk", "rules", "robust", "spread", "vote", "vote_check"], default="grid")
    a = ap.parse_args()
    if a.mode == "spread":
        return spread_mode(a.workers)
    if a.mode == "vote":
        return vote_mode(a.workers)
    if a.mode == "vote_check":
        return vote_check_mode()
    warm = (pd.Timestamp(a.start) - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    raw = xd.load_hf_oanda_5m(warm, a.end, cache_dir=ROOT / "data/xauusd_hf")
    m15 = xd.build_frames(raw).m15
    M15 = m15.loc[pd.Timestamp(a.start, tz="UTC"):]
    print(f"Dữ liệu: {len(M15)} nến M15, {M15.index[0]} → {M15.index[-1]}")

    if a.mode == "risk":
        return risk_mode()
    if a.mode == "rules":
        return rules_mode()
    if a.mode == "robust":
        return robust_mode()
    cfg_risk = BacktestConfig(lot_mode="risk", risk_pct=RISK_PCT, **COST)
    cfg_fixed = BacktestConfig(lot_mode="fixed", fixed_lot=1.0, **COST)
    combos = [dict(zip(GRID, v, strict=True)) for v in itertools.product(*GRID.values())]
    jobs = [(key_of(c), params_of(c), cfg_risk) for c in combos]
    jobs.append(("mac_dinh", PRESETS["rsi_pk_dca"], cfg_risk))
    jobs.append(("mac_dinh_1lot", PRESETS["rsi_pk_dca"], cfg_fixed))
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        res = {r["key"]: r for r in ex.map(run_one, jobs, chunksize=2)}
    print(f"Chạy {len(jobs)} bộ trong {time.time() - t0:.0f}s")

    days = res["mac_dinh"]["eq"].index
    R = pd.DataFrame({k: rets_of(v["eq"].reindex(days).ffill()) for k, v in res.items()})
    gold = M15["close"].resample("1D").last().reindex(days).ffill()
    R["giu_vang"] = gold.pct_change().fillna(0.0)
    years = sorted(set(days.year))
    grid_keys = [key_of(c) for c in combos]

    wf_parts, picks = [], []
    for y in years[2:]:  # cần ít nhất 2 năm để chọn
        past = R[R.index.year < y]
        cands = []
        for k in grid_keys:
            ntr = sum(v for yy, v in res[k]["yearly_trades"].items() if yy < y)
            if ntr < MIN_TRADES or (res[k]["eq"][res[k]["eq"].index.year < y] <= 0).any():
                continue
            cands.append((sharpe(past[k]), k))
        if not cands:
            continue
        s_best, k_best = max(cands)
        cur = R.loc[R.index.year == y, k_best]
        wf_parts.append(cur)
        picks.append({"year": y, "pick": k_best, "past_sharpe": round(s_best, 2), "year_pct": stats(cur).get("total_pct"),
                      "default_pct": stats(R.loc[R.index.year == y, "mac_dinh"]).get("total_pct"),
                      "gold_pct": stats(R.loc[R.index.year == y, "giu_vang"]).get("total_pct")})
        print("WF", picks[-1])
    wf = pd.concat(wf_parts) if wf_parts else pd.Series(dtype=float)
    span = wf.index
    comp = {
        "walk_forward": stats(wf),
        "mac_dinh": stats(R.loc[span, "mac_dinh"]),
        "mac_dinh_1lot": stats(R.loc[span, "mac_dinh_1lot"]),
        "giu_vang": stats(R.loc[span, "giu_vang"]),
    }
    test = paired_monthly(wf, R.loc[span, "mac_dinh"])
    adopt = bool(test.get("p") is not None and test["p"] < ALPHA and comp["walk_forward"].get("sharpe", -1) > 0)
    # bộ hay được chọn nhất ở các năm gần đây: ứng viên cho EA, chỉ dùng nếu qua cổng
    last_pick = picks[-1]["pick"] if picks else None
    full_sh = sorted(((sharpe(R[k]), k) for k in grid_keys if not res[k]["blown"]), reverse=True)
    top = [{"key": k, "sharpe_full": round(s, 2), **stats(R[k]), "trades": res[k]["trades"], "pf": res[k]["pf"]} for s, k in full_sh[:8]]
    blown = sorted(k for k in grid_keys if res[k]["blown"])
    yearly = []
    for y in years:
        row = {"year": y}
        for k in ("mac_dinh", "mac_dinh_1lot", "giu_vang"):
            row[k] = stats(R.loc[R.index.year == y, k]).get("total_pct")
        yearly.append(row)
    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "data": f"OANDA XAUUSD nến 5 phút (Hugging Face bunqi/OANDA_XAUUSD_Gold), gộp M15, {M15.index[0].date()} → {M15.index[-1].date()}",
        "setup": {"capital": 10000, "risk_pct": RISK_PCT, **COST, "grid": {k: [list(x) if isinstance(x, tuple) else x for x in v] for k, v in GRID.items()},
                  "n_combos": len(combos), "min_trades": MIN_TRADES, "alpha": ALPHA},
        "compare": comp, "test_vs_default": test, "adopt": adopt, "picks": picks, "last_pick": last_pick,
        "last_pick_params": params_of(next(c for c in combos if key_of(c) == last_pick)).to_dict() if last_pick else None,
        "top_full_period": top, "blown": blown, "yearly": yearly,
        "default": {k: {"trades": res[k]["trades"], "pf": res[k]["pf"], "win": res[k]["win"], "blown": res[k]["blown"]} for k in ("mac_dinh", "mac_dinh_1lot")},
        "wf_equity": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (1 + wf).cumprod().iloc[::5].items()],
        "default_equity": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in (1 + R.loc[span, "mac_dinh"]).cumprod().iloc[::5].items()],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("So sánh", json.dumps(comp, ensure_ascii=False), "| kiểm định", test, "| khuyên đổi:", adopt)


RISK_VARIANTS = {
    # khai báo trước: cùng tham số mặc định của hướng dẫn EA, chỉ đổi luật rủi ro
    "r0.25": dict(risk_pct=0.25), "r0.5": dict(risk_pct=0.5), "r1.0": dict(risk_pct=1.0),
    "r0.5_chan_ngay_2": dict(risk_pct=0.5, daily_loss_cap_pct=2.0), "r0.5_chan_ngay_3": dict(risk_pct=0.5, daily_loss_cap_pct=3.0),
    "r0.5_swap": dict(risk_pct=0.5, swap_long_pct_yr=6.0, swap_short_pct_yr=1.0),
}


def risk_mode() -> None:
    """Luật rủi ro cho bộ mặc định. Cổng: chặn lỗ ngày chỉ được khuyên khi Sharpe không thấp hơn và sụt giảm sâu nhất nhỏ hơn bản r0.5."""
    jobs = [(k, PRESETS["rsi_pk_dca"], BacktestConfig(lot_mode="risk", **COST, **v)) for k, v in RISK_VARIANTS.items()]
    with ProcessPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 2)) as ex:
        res = {r["key"]: r for r in ex.map(run_one, jobs)}
    days = res["r0.5"]["eq"].index
    R = pd.DataFrame({k: rets_of(v["eq"].reindex(days).ffill()) for k, v in res.items()})
    rows = []
    for k in RISK_VARIANTS:
        st = stats(R[k][R.index.year >= 2018])
        rows.append({"key": k, **RISK_VARIANTS[k], **st, "trades": res[k]["trades"], "blown": res[k]["blown"]})
        print("Rủi ro", rows[-1])
    base = next(r for r in rows if r["key"] == "r0.5")
    for r in rows:
        if "daily_loss_cap_pct" in r:
            r["adopt"] = bool(r["sharpe"] >= base["sharpe"] and r["max_dd_pct"] > base["max_dd_pct"])
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d["risk_variants"] = rows
    d["risk_generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def news_windows() -> tuple:
    from trading_channels.xauusd.news import us_news_windows
    return us_news_windows()


def rules_mode() -> None:
    """Hai luật khai báo trước cho EA bản 1.10 (rủi ro 0,25%):
    - Chặn giờ tin Mỹ: khuyên bật khi Sharpe không thấp hơn và sụt sâu nhất không tệ hơn bản gốc.
    - Chỉ mua: mỗi năm chọn giữa hai chiều và chỉ mua theo Sharpe các năm trước (walk-forward); khuyên đổi khi
      lợi nhuận tháng hơn bản gốc với p một phía < 0,05."""
    nw = news_windows()
    base = dict(lot_mode="risk", risk_pct=0.25, **COST)
    variants = {"goc": (PRESETS["rsi_pk_dca"], {}), "chan_tin": (PRESETS["rsi_pk_dca"], {"news_windows": nw}),
                "chi_mua": (replace(PRESETS["rsi_pk_dca"], allow_sell=False), {}),
                "chi_ban": (replace(PRESETS["rsi_pk_dca"], allow_buy=False), {})}
    jobs = [(k, p_, BacktestConfig(**base, **extra)) for k, (p_, extra) in variants.items()]
    with ProcessPoolExecutor(max_workers=len(jobs)) as ex:
        res = {r["key"]: r for r in ex.map(run_one, jobs)}
    days = res["goc"]["eq"].index
    R = pd.DataFrame({k: rets_of(v["eq"].reindex(days).ffill()) for k, v in res.items()})
    rows = {k: {**stats(R[k][R.index.year >= 2018]), "trades": res[k]["trades"], "blown": res[k]["blown"]} for k in variants}
    for k, v in rows.items():
        print("Luật", k, v)
    years = sorted(set(days.year))
    parts, picks = [], []
    for y in years[2:]:
        past = R[R.index.year < y]
        k = "chi_mua" if sharpe(past["chi_mua"]) > sharpe(past["goc"]) else "goc"
        parts.append(R.loc[R.index.year == y, k])
        picks.append({"year": y, "pick": k})
    wf = pd.concat(parts)
    test = paired_monthly(wf, R.loc[wf.index, "goc"])
    out = {"rows": rows, "news_adopt": bool(rows["chan_tin"]["sharpe"] >= rows["goc"]["sharpe"] and rows["chan_tin"]["max_dd_pct"] >= rows["goc"]["max_dd_pct"]),
           "long_only_wf": {**stats(wf), "picks": picks, "test": test,
                            "adopt": bool(test.get("p") is not None and test["p"] < ALPHA)}, "n_news_windows": len(nw)}
    print("Kết luận", json.dumps(out, ensure_ascii=False, default=str))
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d["rules"] = out
    d["rules_generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def robust_mode() -> None:
    """Độ bền của cấu hình EA 1.10 (không chọn gì thêm): kết quả từng năm, và chi phí giao dịch xấu hơn."""
    nw = news_windows()
    costs = {"chuan": dict(spread=0.25, slippage=0.05), "spread_0.5": dict(spread=0.5, slippage=0.05),
             "spread_0.8_truot_0.2": dict(spread=0.8, slippage=0.2)}
    jobs = [(k, PRESETS["rsi_pk_dca"], BacktestConfig(lot_mode="risk", risk_pct=0.25, news_windows=nw, **c)) for k, c in costs.items()]
    with ProcessPoolExecutor(max_workers=len(jobs)) as ex:
        res = {r["key"]: r for r in ex.map(run_one, jobs)}
    days = res["chuan"]["eq"].index
    R = pd.DataFrame({k: rets_of(v["eq"].reindex(days).ffill()) for k, v in res.items()})
    gold = M15["close"].resample("1D").last().reindex(days).ffill()
    R["giu_vang"] = gold.pct_change().fillna(0.0)
    yearly = [{"year": int(y), **{k: stats(R.loc[R.index.year == y, k]).get("total_pct") for k in [*costs, "giu_vang"]},
               "trades": res["chuan"]["yearly_trades"].get(int(y))} for y in sorted(set(days.year))]
    cost_rows = {k: {**stats(R[k][R.index.year >= 2018]), "trades": res[k]["trades"], **costs[k]} for k in costs}
    for r in yearly:
        print("Năm", r)
    for k, v in cost_rows.items():
        print("Chi phí", k, v)
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d["robust"] = {"yearly": yearly, "costs": cost_rows, "losing_years": sum(1 for r in yearly if (r["chuan"] or 0) < 0)}
    d["robust_generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


TICKS_REPO = "CarlosSilva1/xauusd-ticks"  # CC-BY-4.0, giá mua/bán từng tick XAU/USD 2021-05 → 2026-05


def tick_spreads(start: str, end: str) -> pd.DataFrame:
    """Spread thật (ask - bid) gộp theo nến M15: trung vị và phân vị 90 trong nến. Xoá file tick sau khi đọc."""
    import httpx

    cache = ROOT / "data" / "xauusd_ticks_tmp"
    cache.mkdir(parents=True, exist_ok=True)
    out = []
    with httpx.Client(follow_redirects=True, timeout=300.0) as client:
        for p in pd.period_range(start, end, freq="M"):
            path = f"year={p.year}/month={p.month:02d}"
            r = client.get(f"https://huggingface.co/api/datasets/{TICKS_REPO}/tree/main/{path}")
            if r.status_code != 200:
                print("Tick: không có", path)
                continue
            for f in [x["path"] for x in r.json() if x["path"].endswith(".parquet")]:
                local = cache / f.rsplit("/", 1)[-1]
                with client.stream("GET", f"https://huggingface.co/datasets/{TICKS_REPO}/resolve/main/{f}") as resp:
                    resp.raise_for_status()
                    with open(local, "wb") as fh:
                        for chunk in resp.iter_bytes(1 << 20):
                            fh.write(chunk)
                t = pd.read_parquet(local, columns=["timestamp", "bid_price", "ask_price"])
                local.unlink()
                sp = (t["ask_price"] - t["bid_price"]).to_numpy()
                ok = (sp > 0) & (sp < 20)
                ts = pd.to_datetime(t["timestamp"].to_numpy()[ok], utc=True).floor("15min")
                g = pd.DataFrame({"t": ts, "sp": sp[ok]}).groupby("t")["sp"]
                out.append(pd.DataFrame({"med": g.median(), "p90": g.quantile(0.9), "n": g.size()}))
            print("Tick:", path, "xong")
    d = pd.concat(out)
    d = d.groupby(level=0).agg({"med": "median", "p90": "max", "n": "sum"}).sort_index()
    return d


def spread_mode(workers: int) -> None:
    """Chạy lại EA 1.10 với spread thật theo từng nến M15 (từ dữ liệu tick), rồi thử lọc spread khi vào lệnh.
    Cổng (khai báo trước): bật ngưỡng lọc khi Sharpe không thấp hơn và sụt sâu nhất không tệ hơn bản spread thật không lọc."""
    global M15
    start, end = "2021-06-01", "2026-05-20"
    sp = tick_spreads(start, end)
    print(f"Spread: {len(sp)} nến M15 có tick, trung vị {sp['med'].median():.3f} USD/oz")
    raw = xd.load_hf_oanda_5m("2021-04-01", end, cache_dir=ROOT / "data/xauusd_hf")
    m15 = xd.build_frames(raw).m15
    hour_prof = sp["med"].groupby(sp.index.hour).median()
    real = sp["med"].reindex(m15.index)
    fill = pd.Series(m15.index.hour, index=m15.index).map(hour_prof)
    m15["spread_px"] = real.fillna(fill).fillna(float(sp["med"].median()))
    M15 = m15.loc[pd.Timestamp(start, tz="UTC"):]
    cover = float(real.loc[M15.index].notna().mean())
    nw = news_windows()
    base = dict(lot_mode="risk", risk_pct=0.25, slippage=0.05, news_windows=nw)
    M15_fixed = M15.drop(columns=["spread_px"])
    jobs_real = [("that", PRESETS["rsi_pk_dca"], BacktestConfig(**base)),
                 ("that_loc_0.5", PRESETS["rsi_pk_dca"], BacktestConfig(**base, max_entry_spread=0.5)),
                 ("that_loc_0.8", PRESETS["rsi_pk_dca"], BacktestConfig(**base, max_entry_spread=0.8))]
    with ProcessPoolExecutor(max_workers=min(3, workers)) as ex:
        res = {r["key"]: r for r in ex.map(run_one, jobs_real)}
    M15 = M15_fixed
    res["co_dinh_0.25"] = run_one(("co_dinh_0.25", PRESETS["rsi_pk_dca"], BacktestConfig(**base, spread=0.25)))
    days = res["that"]["eq"].index
    R = pd.DataFrame({k: rets_of(v["eq"].reindex(days).ffill()) for k, v in res.items()})
    rows = {k: {**stats(R[k]), "trades": res[k]["trades"], "blown": res[k]["blown"]} for k in res}
    for k, v in rows.items():
        print("Spread", k, v)
    b = rows["that"]
    adopt = {k: bool(rows[k]["sharpe"] >= b["sharpe"] and rows[k]["max_dd_pct"] >= b["max_dd_pct"]) for k in ("that_loc_0.5", "that_loc_0.8")}
    nwin = pd.Series(False, index=sp.index)
    for a_, b_ in nw:
        nwin[(sp.index >= pd.Timestamp(a_)) & (sp.index <= pd.Timestamp(b_))] = True
    prof = {
        "median": round(float(sp["med"].median()), 3), "p90_of_bars": round(float(sp["med"].quantile(0.9)), 3),
        "share_bars_over_0.5": round(float((sp["med"] > 0.5).mean()) * 100, 1), "share_bars_over_0.8": round(float((sp["med"] > 0.8).mean()) * 100, 1),
        "news_median": round(float(sp.loc[nwin, "med"].median()), 3) if nwin.any() else None,
        "normal_median": round(float(sp.loc[~nwin, "med"].median()), 3),
        "by_hour_utc": [[int(h), round(float(v), 3)] for h, v in hour_prof.items()],
        "by_year": [[int(y), round(float(v), 3)] for y, v in sp["med"].groupby(sp.index.year).median().items()],
        "coverage_pct": round(cover * 100, 1),
    }
    print("Hồ sơ spread", json.dumps(prof, ensure_ascii=False))
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d["spread"] = {"period": [start, end], "source": f"huggingface.co/datasets/{TICKS_REPO} (CC-BY-4.0, Silva 2026)",
                   "rows": rows, "adopt_filter": adopt, "profile": prof}
    d["spread_generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")



def vote_mode(workers: int) -> None:
    """Bỏ phiếu 4 bot ngày làm bộ lọc chiều cho EA 1.10 M15, spread thật từ tick (2021-06 → 2026-05).

    Cổng khai báo trước khi chạy (20/12): 2 bản, ngưỡng p chia 2 (Bonferroni 0,025).
    - bo_phieu_loc: chỉ vào lệnh theo chiều phiếu khi |phiếu| >= 2, còn lại không vào lệnh mới.
    - bo_phieu_mem: chỉ chặn lệnh ngược chiều phiếu khi |phiếu| >= 2, còn lại cho cả hai chiều.
    Bản nào có lợi nhuận tháng hơn EA 1.10 (spread thật, chặn tin) với p một phía < 0,025 và Sharpe cao hơn thì qua.
    Phiếu của ngày d (nến ngày OANDA) chỉ dùng cho nến M15 từ d + 1 ngày 22:00 UTC: trễ hơn cần thiết để chắc không nhìn trước.
    """
    global M15
    sys.path.insert(0, str(ROOT / "scripts"))
    from research_arena import load as arena_load, vote_series  # noqa: E402

    start, end = "2021-06-01", "2026-05-20"
    sp = tick_spreads(start, end)
    raw = xd.load_hf_oanda_5m("2021-04-01", end, cache_dir=ROOT / "data/xauusd_hf")
    m15 = xd.build_frames(raw).m15
    hour_prof = sp["med"].groupby(sp.index.hour).median()
    real = sp["med"].reindex(m15.index)
    fill = pd.Series(m15.index.hour, index=m15.index).map(hour_prof)
    m15["spread_px"] = real.fillna(fill).fillna(float(sp["med"].median()))
    g, _ = arena_load()
    v = vote_series(g)
    avail = pd.Series(v.to_numpy(), index=(v.index + pd.Timedelta(hours=46)).tz_localize("UTC"))
    vm = avail.reindex(avail.index.union(m15.index)).ffill().reindex(m15.index).fillna(0.0)
    strict = np.where(vm >= 2, 1, np.where(vm <= -2, -1, 0))
    soft = np.where(vm >= 2, 1, np.where(vm <= -2, -1, 2))
    nw = news_windows()
    base = dict(lot_mode="risk", risk_pct=0.25, slippage=0.05, news_windows=nw)
    frames = {"that": m15.copy(), "bo_phieu_loc": m15.assign(dir_ok=strict), "bo_phieu_mem": m15.assign(dir_ok=soft)}
    res = {}
    for k, f in frames.items():
        M15 = f.loc[pd.Timestamp(start, tz="UTC"):]
        res[k] = run_one((k, PRESETS["rsi_pk_dca"], BacktestConfig(**base)))
        print("Phiếu chạy", k, res[k]["trades"], "lệnh")
    days = res["that"]["eq"].index
    R = pd.DataFrame({k: rets_of(r["eq"].reindex(days).ffill()) for k, r in res.items()})
    gold = M15["close"].resample("1D").last().dropna()
    R["giu_vang"] = gold.pct_change().reindex(days).fillna(0.0)
    rows = {k: {**stats(R[k]), "trades": res[k].get("trades") if k in res else None, "blown": res[k].get("blown") if k in res else False} for k in R.columns}
    alpha = 0.05 / 2
    gates = {}
    for k in ("bo_phieu_loc", "bo_phieu_mem"):
        t = paired_monthly(R[k], R["that"])
        gates[k] = {**t, "passed": bool(t.get("p") is not None and t["p"] < alpha and rows[k]["sharpe"] > rows["that"]["sharpe"])}
    yearly = (1 + R).groupby(R.index.year).prod() - 1
    share = {"long_only": round(float((strict == 1).mean()) * 100, 1), "short_only": round(float((strict == -1).mean()) * 100, 1),
             "none": round(float((strict == 0).mean()) * 100, 1)}
    for k, val in rows.items():
        print("Phiếu", k, val)
    print("Phiếu cổng", json.dumps(gates, ensure_ascii=False), "tỷ lệ", share)
    d = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    d["vote"] = {"period": [start, end], "rows": rows, "gates": gates, "alpha": alpha, "share_strict_pct": share,
                 "yearly": [{"year": int(y), **{k: round(float(yearly.loc[y, k]) * 100, 1) for k in R.columns}} for y in yearly.index],
                 "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, default=str), encoding="utf-8")



def _vote_dir(m15: pd.DataFrame) -> np.ndarray:
    sys.path.insert(0, str(ROOT / "scripts"))
    from research_arena import load as arena_load, vote_series  # noqa: E402
    g, _ = arena_load()
    v = vote_series(g)
    avail = pd.Series(v.to_numpy(), index=(v.index + pd.Timedelta(hours=46)).tz_localize("UTC"))
    vm = avail.reindex(avail.index.union(m15.index)).ffill().reindex(m15.index).fillna(0.0)
    return np.where(vm >= 2, 1, np.where(vm <= -2, -1, 0))


def vote_check_mode() -> None:
    """Kiểm tra thêm cho bộ lọc bỏ phiếu chặt sau khi nó qua cổng ở 2021–2026 (khai báo 20/12, trước khi chạy).

    Chỉ đưa vào EA nếu cả hai điều sau đúng:
    A) 2016-01 → 2021-05 (spread cố định 0,25 + trượt 0,05, giai đoạn vàng đi ngang rồi giảm): Sharpe không thấp hơn
       EA 1.10 và sụt sâu nhất không tệ hơn.
    B) 2021-06 → 2026-05 với spread thật: Sharpe cao hơn bản EA chỉ mua (để chắc phần hơn không chỉ là bỏ lệnh bán
       trong giai đoạn vàng tăng).
    """
    global M15
    nw = news_windows()
    out = {}
    # A
    raw = xd.load_hf_oanda_5m("2015-11-01", "2021-05-31", cache_dir=ROOT / "data/xauusd_hf")
    m15 = xd.build_frames(raw).m15
    d = _vote_dir(m15)
    base = dict(lot_mode="risk", risk_pct=0.25, news_windows=nw, **COST)
    resA = {}
    for k, f, p in (("ea_110", m15, PRESETS["rsi_pk_dca"]), ("bo_phieu_loc", m15.assign(dir_ok=d), PRESETS["rsi_pk_dca"]),
                    ("chi_mua", m15, replace(PRESETS["rsi_pk_dca"], allow_sell=False))):
        M15 = f.loc[pd.Timestamp("2016-01-01", tz="UTC"):]
        resA[k] = run_one((k, p, BacktestConfig(**base)))
    days = resA["ea_110"]["eq"].index
    RA = pd.DataFrame({k: rets_of(r["eq"].reindex(days).ffill()) for k, r in resA.items()})
    RA["giu_vang"] = M15["close"].resample("1D").last().dropna().pct_change().reindex(days).fillna(0.0)
    rowsA = {k: stats(RA[k]) for k in RA.columns}
    for k, v in rowsA.items():
        print("Phiếu A", k, v)
    yA = (1 + RA).groupby(RA.index.year).prod() - 1
    okA = bool(rowsA["bo_phieu_loc"]["sharpe"] >= rowsA["ea_110"]["sharpe"] and rowsA["bo_phieu_loc"]["max_dd_pct"] >= rowsA["ea_110"]["max_dd_pct"])
    # B
    start, end = "2021-06-01", "2026-05-20"
    sp = tick_spreads(start, end)
    raw = xd.load_hf_oanda_5m("2021-04-01", end, cache_dir=ROOT / "data/xauusd_hf")
    m15 = xd.build_frames(raw).m15
    hour_prof = sp["med"].groupby(sp.index.hour).median()
    fill = pd.Series(m15.index.hour, index=m15.index).map(hour_prof)
    m15["spread_px"] = sp["med"].reindex(m15.index).fillna(fill).fillna(float(sp["med"].median()))
    M15 = m15.loc[pd.Timestamp(start, tz="UTC"):]
    r = run_one(("chi_mua", replace(PRESETS["rsi_pk_dca"], allow_sell=False), BacktestConfig(lot_mode="risk", risk_pct=0.25, slippage=0.05, news_windows=nw)))
    rB = stats(rets_of(r["eq"]))
    print("Phiếu B chi_mua", rB)
    dj = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    vote = dj.get("vote", {})
    sB = (vote.get("rows", {}).get("bo_phieu_loc") or {}).get("sharpe")
    okB = bool(sB is not None and sB > rB["sharpe"])
    print("Phiếu kiểm tra", {"A": okA, "B": okB})
    vote["check"] = {"A_period": ["2016-01", "2021-05"], "A_rows": rowsA, "A_ok": okA,
                     "A_yearly": [{"year": int(y), **{k: round(float(yA.loc[y, k]) * 100, 1) for k in RA.columns}} for y in yA.index],
                     "B_chi_mua": {**rB, "trades": r["trades"]}, "B_ok": okB, "adopt": bool(okA and okB),
                     "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    dj["vote"] = vote
    OUT.write_text(json.dumps(dj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
