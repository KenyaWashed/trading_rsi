"""So báo cáo Strategy Tester MT5 với backtest Python (cùng kỳ, cùng thông số).

  python scripts/xauusd_compare_mt5.py --report kw_rsi_pk_dca_report.htm
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_channels.xauusd.mt5_report import parse_report  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    ap.add_argument("--python-json", default=str(ROOT / "web/data/xauusd_backtest.json"))
    ap.add_argument("--preset", default="rsi_pk_dca")
    args = ap.parse_args()
    mt5 = parse_report(args.report)
    py = json.loads(Path(args.python_json).read_text(encoding="utf-8"))["results"][args.preset]["metrics"]
    rows = [("net_profit", "net_profit"), ("profit_factor", "profit_factor"), ("max_equity_dd_pct", "max_equity_dd_pct"), ("trades", "trades")]
    print(f"{'chỉ số':22s} {'MT5':>12s} {'Python':>12s}")
    for k_mt5, k_py in rows:
        print(f"{k_mt5:22s} {mt5.get(k_mt5, '-')!s:>12s} {py.get(k_py, '-')!s:>12s}")
    print("Lệch lớn ở số lệnh thường do dữ liệu khác sàn hoặc spread; lệch lớn ở PF/DD thì xem lại tham số.")


if __name__ == "__main__":
    main()
