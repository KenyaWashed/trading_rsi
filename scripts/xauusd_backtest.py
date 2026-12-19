"""Chạy backtest kênh XAUUSD và xuất JSON cho web (web/data/xauusd_backtest.json).

Ví dụ:
  # trên GitHub Actions / Linux: dữ liệu 5 phút OANDA từ Hugging Face
  python scripts/xauusd_backtest.py --source hf --start 2026-01-01 --end 2026-12-14
  # trên Windows sau khi xuất nến từ MT5 (đúng giá + spread của sàn bạn):
  python scripts/xauusd_backtest.py --source parquet --path data/mt5/XAUUSD_M5.parquet --point 0.01
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from trading_channels.xauusd import data as xd  # noqa: E402
from trading_channels.xauusd.backtest import BacktestConfig, run_backtest  # noqa: E402
from trading_channels.xauusd.strategy import PRESETS  # noqa: E402


def main() -> None:
    cfg_file = yaml.safe_load((ROOT / "channels/xauusd/configs.yaml").read_text(encoding="utf-8"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["hf", "csv", "mt5csv", "parquet"], default="hf")
    ap.add_argument("--path", help="file dữ liệu khi source khác hf")
    ap.add_argument("--start", default=cfg_file["period"]["start"])
    ap.add_argument("--end", default=cfg_file["period"]["end"])
    ap.add_argument("--point", type=float, default=None, help="point của mã, để dùng cột spread (điểm) từ MT5")
    ap.add_argument("--presets", default=",".join(cfg_file["presets"]))
    ap.add_argument("--out", default=str(ROOT / "web/data/xauusd_backtest.json"))
    args = ap.parse_args()

    warm_start = (datetime.fromisoformat(args.start) - timedelta(days=60)).strftime("%Y-%m-%d")
    if args.source == "hf":
        raw = xd.load_hf_oanda_5m(warm_start, args.end, cache_dir=ROOT / "data/xauusd_hf")
        source_label = "Hugging Face bunqi/OANDA_XAUUSD_Gold (nến 5 phút OANDA, gộp lên M15)"
    elif args.source == "mt5csv":
        raw = xd.load_mt5_csv(args.path)
        source_label = f"File xuất từ MT5: {Path(args.path).name}"
    elif args.source == "csv":
        raw = xd.load_csv(args.path)
        source_label = f"CSV: {Path(args.path).name}"
    else:
        raw = xd.load_parquet(args.path)
        source_label = f"Parquet: {Path(args.path).name}"

    # nạp thêm 60 ngày trước để EMA200 H4 kịp "ấm" mà không tính vào kết quả
    frames = xd.build_frames(raw, point=args.point)
    m15 = frames.m15
    start_ts = max(m15.index[0], datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc))
    m15 = m15.loc[start_ts : datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc) + timedelta(days=1)]

    if m15.empty:
        raise SystemExit(f"Không còn nến M15 nào trong {args.start} → {args.end}; kiểm tra cột thời gian của dữ liệu.")

    acc = cfg_file["account"]
    bcfg = BacktestConfig(
        initial_balance=acc["initial_balance"], lot_mode=acc["lot_mode"], fixed_lot=acc["fixed_lot"],
        risk_pct=acc["risk_pct"], contract_size=acc["contract_size"], spread=acc["spread"],
        commission_per_lot=acc["commission_per_lot"], slippage=acc["slippage"],
    )
    results = {}
    for name in args.presets.split(","):
        res = run_backtest(m15, PRESETS[name], bcfg)
        eq = res.equity["equity"].resample("1D").last().dropna()
        results[name] = {
            **res.summary(),
            "equity_daily": [[ts.strftime("%Y-%m-%d"), round(float(v), 2)] for ts, v in eq.items()],
            # từng cụm lệnh để vẽ điểm vào/ra trên biểu đồ của web
            "clusters": [
                {"side": r.side, "open_time": r.open_time.strftime("%Y-%m-%dT%H:%M"), "close_time": r.close_time.strftime("%Y-%m-%dT%H:%M"),
                 "orders": int(r.orders), "lot": round(float(r.lot), 2), "entry": round(float(r.entry), 2), "avg": round(float(r.avg), 2),
                 "exit": round(float(r.exit), 2), "pnl": round(float(r.pnl), 2), "reason": r.reason}
                for r in res.clusters.itertuples()
            ] if len(res.clusters) else [],
        }
        m = res.metrics
        print(f"{name:14s} net {m['net_profit_pct']:7.2f}%  PF {m.get('profit_factor')}  eqDD {m['max_equity_dd_pct']}%  clusters {m.get('clusters')}")

    # cấu hình khuyên dùng của EA 1.10: tham số mặc định, rủi ro 0,25% mỗi lệnh, không vào lệnh quanh giờ tin Mỹ
    from dataclasses import replace as _replace

    from trading_channels.xauusd.news import us_news_windows
    ea_cfg = _replace(bcfg, lot_mode="risk", risk_pct=0.25, news_windows=us_news_windows())
    res = run_backtest(m15, PRESETS["rsi_pk_dca"], ea_cfg)
    eq = res.equity["equity"].resample("1D").last().dropna()
    results["ea_110"] = {**res.summary(), "equity_daily": [[ts.strftime("%Y-%m-%d"), round(float(v), 2)] for ts, v in eq.items()]}
    results["ea_110"]["config"]["news_windows"] = len(ea_cfg.news_windows)
    m = res.metrics
    print(f"{'ea_110':14s} net {m['net_profit_pct']:7.2f}%  PF {m.get('profit_factor')}  eqDD {m['max_equity_dd_pct']}%  clusters {m.get('clusters')}")

    seller = json.loads((ROOT / "channels/xauusd/reference/seller_backtest_2026.json").read_text(encoding="utf-8"))
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_source": source_label,
        "bars_m15": int(len(m15)),
        "period": [str(m15.index[0]), str(m15.index[-1])],
        "results": results,
        "seller_reference": seller,
        "caveats": [
            "Backtest nến M15 không thay được Strategy Tester tick thật: spread giãn lúc ra tin, swap qua đêm và ký quỹ chưa mô phỏng.",
            "Dữ liệu OANDA khác giá của Exness vài chục cent, nên số lệnh và kết quả có thể lệch với báo cáo của người bán.",
            "Kết quả quá khứ không đảm bảo lợi nhuận tương lai.",
        ],
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
