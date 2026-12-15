"""(Windows) Xuất nến XAUUSD từ terminal MT5 của bạn để backtest Python dùng đúng dữ liệu sàn.

  pip install MetaTrader5
  python scripts/xauusd_mt5_export.py --symbol XAUUSDc --start 2026-01-01 --end 2026-12-14
  python scripts/xauusd_backtest.py --source parquet --path data/mt5/XAUUSDc_M5.parquet --point 0.001

Muốn chạy luôn Strategy Tester tick thật với EA mở KW_RSI_PK_DCA.mq5:
  python scripts/xauusd_mt5_export.py --symbol XAUUSDc --tester "C:/Program Files/MetaTrader 5/terminal64.exe"
Sau đó: python scripts/xauusd_compare_mt5.py --report <file báo cáo .htm>
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd import mt5_bridge  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--start", default="2026-01-01")
    ap.add_argument("--end", default="2026-12-14")
    ap.add_argument("--timeframe", default="M5")
    ap.add_argument("--tester", help="đường dẫn terminal64.exe để chạy Strategy Tester")
    args = ap.parse_args()

    start, end = datetime.fromisoformat(args.start), datetime.fromisoformat(args.end)
    out = mt5_bridge.export_rates(args.symbol, args.timeframe, start, end, ROOT / f"data/mt5/{args.symbol}_{args.timeframe}.parquet")
    info = mt5_bridge.symbol_config(args.symbol)
    (ROOT / f"data/mt5/{args.symbol}_spec.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print("nến:", out, "| thông số mã:", info)
    if args.tester:
        ini = mt5_bridge.write_tester_ini(ROOT / "data/mt5/tester.ini", args.symbol, args.start, args.end)
        print("Chép channels/xauusd/mql5/KW_RSI_PK_DCA.mq5 vào MQL5/Experts rồi Compile trước khi chạy.")
        mt5_bridge.run_strategy_tester(args.tester, ini)


if __name__ == "__main__":
    main()
