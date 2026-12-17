"""Xuất dữ liệu cho web trading.dktr.workers.dev từ dữ liệu ngày có sẵn trong repo.

Đọc site/data/market_candles.json (được workflow circadian cập nhật mỗi ngày giao dịch) và
artifacts/v82_state/latest_news.json, ghi ra web/data/vn_stocks.json và web/data/market.json.

  python scripts/export_web_data.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.vn_stocks.account import SmallAccountConfig  # noqa: E402
from trading_channels.vn_stocks.screen import latest_screen  # noqa: E402
from trading_channels.vn_stocks.strategies import RULES, add_indicators, panel, run_buy_hold_basket, run_rsi_rule  # noqa: E402
from trading_channels.xauusd.indicators import rsi  # noqa: E402
from trading_channels.market.export import global_data, load_macro, macro_forecast, vn_board, xau_daily  # noqa: E402
from trading_channels.market.news import build as news_build, from_repo_headlines  # noqa: E402
from trading_channels.market import ext_signals  # noqa: E402
from trading_channels.market import intraday  # noqa: E402

WORLD = ["SPY", "QQQ", "URTH", "ACWI", "EEM", "VIX", "GLD", "SLV", "BTC", "ETH", "SOL", "NVDA", "MSFT", "AAPL", "GOOGL"]


def _series(candles: list[dict]) -> pd.Series:
    df = pd.DataFrame(candles)
    return pd.Series(df["close"].astype(float).to_numpy(), index=pd.to_datetime(df["time"])).sort_index()


def _chg(s: pd.Series, days: int) -> float | None:
    t = s.index[-1] - pd.Timedelta(days=days)
    base = s.asof(t)
    return round(float((s.iloc[-1] / base - 1) * 100), 2) if np.isfinite(base) and base else None


def _ytd(s: pd.Series) -> float | None:
    prev_year = s[s.index.year < s.index[-1].year]
    return round(float((s.iloc[-1] / prev_year.iloc[-1] - 1) * 100), 2) if len(prev_year) else None


def perf_row(sym: str, s: pd.Series, name: str = "") -> dict:
    return {
        "symbol": sym, "name": name, "last": round(float(s.iloc[-1]), 2), "date": s.index[-1].strftime("%Y-%m-%d"),
        "d1": round(float((s.iloc[-1] / s.iloc[-2] - 1) * 100), 2), "w1": _chg(s, 7), "m1": _chg(s, 30),
        "ytd": _ytd(s), "y1": _chg(s, 365), "from_peak": round(float((s.iloc[-1] / s.cummax().iloc[-1] - 1) * 100), 2),
    }


def event_study(data: dict[str, pd.DataFrame]) -> list[dict]:
    """Luật rút ra từ dữ liệu: lợi nhuận trung bình N phiên sau một điều kiện, so với mọi ngày."""
    conds = {
        "Mọi phiên (mốc)": lambda d: pd.Series(True, index=d.index),
        "RSI14 < 30": lambda d: d["rsi14"] < 30,
        "RSI14 > 70": lambda d: d["rsi14"] > 70,
        "RSI2 < 10 và trên SMA200": lambda d: (d["rsi2"] < 10) & (d["close"] > d["sma200"]),
        "RSI2 < 10 và dưới SMA200": lambda d: (d["rsi2"] < 10) & (d["close"] < d["sma200"]),
        "Đóng cửa chạm trần": lambda d: d["close"] >= d["ceiling"] * 0.999,
        "Đóng cửa chạm sàn": lambda d: d["close"] <= d["floor"] * 1.001,
    }
    out = []
    for label, fn in conds.items():
        r5, r20, n = [], [], 0
        for d in data.values():
            mask = fn(d).fillna(False).to_numpy()
            # mua ở giá mở phiên sau, đo đến giá đóng cửa 5 và 20 phiên sau đó
            o_next = d["open"].shift(-1)
            f5 = d["close"].shift(-6) / o_next - 1
            f20 = d["close"].shift(-21) / o_next - 1
            r5.append(f5[mask].dropna())
            r20.append(f20[mask].dropna())
            n += int(mask.sum())
        a5, a20 = pd.concat(r5), pd.concat(r20)
        out.append({
            "condition": label, "events": n,
            "avg_5d_pct": round(float(a5.mean() * 100), 2) if len(a5) else None,
            "win_5d_pct": round(float((a5 > 0).mean() * 100), 1) if len(a5) else None,
            "avg_20d_pct": round(float(a20.mean() * 100), 2) if len(a20) else None,
            "win_20d_pct": round(float((a20 > 0).mean() * 100), 1) if len(a20) else None,
        })
    return out


def main() -> None:
    raw = json.loads((ROOT / "site/data/market_candles.json").read_text(encoding="utf-8"))
    candles, specs = raw["candles"], raw["asset_specs"]
    vn_syms = sorted(s for s in raw["symbols"] if s not in specs and s not in ("VNINDEX", "VIX"))
    data = {s: add_indicators(df) for s, df in panel(candles, vn_syms).items()}
    rules_yaml = yaml.safe_load((ROOT / "configs/market_rules.yaml").read_text(encoding="utf-8"))
    out_dir = ROOT / "web/data"
    out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ---- kênh VN: 100k ----
    scen = {}
    for label, acc in {
        "phi_015": SmallAccountConfig(),
        "mien_phi": SmallAccountConfig(commission_bps=0.0),
    }.items():
        res = {name: run_rsi_rule(data, rule, acc, start="2021-01-01") for name, rule in RULES.items()}
        res["buy_hold_basket"] = run_buy_hold_basket(data, acc, start="2021-01-04")
        scen[label] = {"account": acc.to_dict(), "results": res}
    vn = {
        "generated_at_utc": now,
        "data_end": max(d.index[-1] for d in data.values()).strftime("%Y-%m-%d"),
        "universe": vn_syms,
        "assumption_capital": "100K hiểu là 100.000 VND",
        "scenarios": scen,
        "screen": latest_screen(data, SmallAccountConfig()),
        "event_study": event_study(data),
        "rules": {
            "exchanges": rules_yaml["exchanges"], "settlement": rules_yaml["settlement"],
            "transaction_costs": rules_yaml["transaction_costs"], "short_selling": rules_yaml["short_selling"],
        },
    }
    (out_dir / "vn_stocks.json").write_text(json.dumps(vn, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- dữ liệu thị trường ----
    macro = load_macro(ROOT / "data/macro")
    vn_index = None
    if "VNINDEX" in macro:  # VN-Index chính thức do job dữ liệu tải; không dùng chỉ số tự dựng của repo
        vi = macro["VNINDEX"]["close"].astype(float)
        last2y = vi[vi.index >= vi.index[-1] - pd.Timedelta(days=730)]
        vn_index = {"series": [[d.strftime("%Y-%m-%d"), round(float(v), 2)] for d, v in last2y.items()], **perf_row("VN-Index", vi)}
    heat = []
    for s, d in data.items():
        r = d.iloc[-1]
        heat.append({"symbol": s, "close": round(float(r["close"])), "d1": round(float((r["close"] / d["close"].iloc[-2] - 1) * 100), 2),
                     "w1": _chg(d["close"], 7), "value20_bn": round(float(r["value20"]) / 1e9, 1), "rsi14": round(float(r["rsi14"]), 1),
                     "spark": [round(float(x)) for x in d["close"].iloc[-60:]]})
    heat.sort(key=lambda x: -x["value20_bn"])
    world = []
    for s in WORLD:
        if s in candles:
            world.append(perf_row(s, _series(candles[s]), specs.get(s, {}).get("display_name", s)))
    gld = _series(candles["GLD"])
    news = json.loads((ROOT / "artifacts/v82_state/latest_news.json").read_text(encoding="utf-8"))
    market = {
        "generated_at_utc": now,
        "vn_index": vn_index,
        "breadth": {
            "up": sum(1 for h in heat if h["d1"] > 0), "down": sum(1 for h in heat if h["d1"] < 0),
            "flat": sum(1 for h in heat if h["d1"] == 0), "total_value20_bn": round(sum(h["value20_bn"] for h in heat), 1),
        },
        "heatmap": heat,
        "top_gainers": sorted(heat, key=lambda x: -x["d1"])[:5],
        "top_losers": sorted(heat, key=lambda x: x["d1"])[:5],
        "world": world,
        "gold": {"gld_series": [[d.strftime("%Y-%m-%d"), round(float(v), 2)] for d, v in gld.iloc[-500:].items()],
                 "gld_rsi14": round(float(rsi(gld, 14).iloc[-1]), 1), **perf_row("GLD", gld, "SPDR Gold Shares (theo giá vàng thế giới)")},
        "news": {"fetched_at_utc": news.get("fetched_at_utc"), "tone": news.get("news_regime_tone"),
                 "items": [{"source": h.get("source"), "title": h.get("title"), "published": h.get("published"), "link": h.get("link"),
                            "sentiment": h.get("sentiment_score")} for h in news.get("top_headlines", [])[:12]]},
    }
    (out_dir / "market.json").write_text(json.dumps(market, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- tín hiệu học từ hikyuu và AI-Trader ----
    try:
        ext = {"generated_at_utc": now, **ext_signals.build(candles, macro, data)}
        (out_dir / "ext_signals.json").write_text(json.dumps(ext, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # không để một trang phụ làm hỏng cả lần xuất dữ liệu
        print("ext_signals failed:", repr(e))
    # ---- vàng theo giờ: dải 24 giờ và kiểm chứng ----
    try:
        rpath = out_dir / "direction_research.json"
        research = json.loads(rpath.read_text(encoding="utf-8")) if rpath.exists() else None
        h1 = intraday.build(intraday.read_h1(ROOT / "data/macro/XAUUSD_H1.csv"), research,
                            source="Yahoo Finance, vàng tương lai GC=F (COMEX), nến 60 phút")
        if h1:
            (out_dir / "xau_h1.json").write_text(json.dumps({"generated_at_utc": now, **h1}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("intraday failed:", repr(e))
    print("wrote web/data/vn_stocks.json, web/data/market.json")

    # Dữ liệu chi tiết cho các tab thị trường, XAUUSD theo ngày và tin tức.
    dump = lambda name, obj: (out_dir / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=_default), encoding="utf-8")  # noqa: E731
    dump("board.json", {"generated_at_utc": now, **vn_board(candles)})
    dump("global.json", {"generated_at_utc": now, **global_data(candles, macro)})
    dump("xauusd_daily.json", {"generated_at_utc": now, **xau_daily(candles, macro)})
    (out_dir / "macro_forecast.json").write_text(json.dumps({"generated_at_utc": now, **macro_forecast(candles, macro, ROOT / "data/forecasts/ledger.json")},
                                                            ensure_ascii=False, separators=(",", ":"), default=_default), encoding="utf-8")
    news_path = out_dir / "news.json"
    if not news_path.exists():
        # Chưa có job tải tin: dựng từ tiêu đề mà pipeline v8.2 đã lưu trong repo.
        dump("news.json", {**news_build(from_repo_headlines(ROOT / "artifacts/v82_state/latest_news.json"), datetime.now(timezone.utc)), "fallback": True})
    print("wrote web/data/board.json, global.json, xauusd_daily.json, macro_forecast.json, news.json")

    # Sổ điểm tin theo chủ đề mỗi ngày (data/news/topic_daily.csv): chưa dùng để dự báo, chỉ ghi để khi đủ
    # khoảng một năm thì đưa tin tức vào mô hình yếu tố và kiểm chứng như các yếu tố khác.
    try:
        from trading_channels.market.news import append_topic_daily, topic_daily

        nj = json.loads(news_path.read_text(encoding="utf-8"))
        if not nj.get("fallback"):
            append_topic_daily(ROOT / "data/news/topic_daily.csv", topic_daily(nj, datetime.now(timezone.utc).strftime("%Y-%m-%d")))
            print("wrote data/news/topic_daily.csv")
    except Exception as e:  # sổ tin không được làm hỏng phần còn lại
        print("topic_daily skipped:", e)

    # Luật RSI ngày của trading_rsi chạy thử trên VN-Index (chỉ mua, vì cổ phiếu VN không bán khống được),
    # để vẽ điểm mua/bán lên biểu đồ VN-Index của web. Chỉ số không mua trực tiếp được; đây là bài học, không phải tín hiệu.
    if "VNINDEX" in macro and {"open", "high", "low", "close"} <= set(macro["VNINDEX"].columns) and len(macro["VNINDEX"]) > 500:
        from trading_channels.xauusd import daily as D

        g = macro["VNINDEX"]
        o, h, l, c = (D.to_daily(g[k].astype(float)) for k in ("open", "high", "low", "close"))
        rule = D.DailyRule(cost_pct=0.2, long_only=True)  # phí 0,15% mỗi chiều + thuế bán 0,1%, làm tròn
        res = D.daily_backtest(o, h, l, c, rule)
        summ = D.summarise_daily(res, "2021-01-01")
        dump("vnindex_rsi.json", {
            "generated_at_utc": now, "rule": rule.__dict__,
            **{k: summ[k] for k in ("start", "end", "total_pct", "cagr_pct", "max_dd_pct",
                                    "trades", "win_rate_pct", "time_in_market_pct", "open_position", "trades_all")},
            "hold_total_pct": summ["gold_total_pct"], "hold_max_dd_pct": summ["gold_max_dd_pct"],  # giữ VN-Index suốt kỳ
        })
        print("wrote web/data/vnindex_rsi.json")


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.strftime("%Y-%m-%d")
    raise TypeError(type(o))


if __name__ == "__main__":
    main()
