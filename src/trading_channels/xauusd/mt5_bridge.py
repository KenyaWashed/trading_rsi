"""Cầu nối MetaTrader 5 (chỉ chạy trên Windows có cài terminal MT5).

Ba việc:
1. ``export_rates``: lấy nến của chính sàn bạn dùng (kèm spread từng nến) ra parquet, để backtest
   Python dùng đúng dữ liệu sàn. Cần ``pip install MetaTrader5`` (gói chính thức của MetaQuotes).
2. ``symbol_config``: đọc contract size, point, bước lot của mã vàng trên sàn đó.
3. ``write_tester_ini`` + ``run_strategy_tester``: chạy Strategy Tester của MT5 bằng dòng lệnh
   (``terminal64.exe /config:...``) với EA ``KW_RSI_PK_DCA.mq5`` ở chế độ tick thật, rồi đọc báo cáo.

Module này không gửi lệnh thật. Mọi thứ ở đây chỉ để backtest và đối chiếu.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd

TIMEFRAMES = {"M1": "TIMEFRAME_M1", "M5": "TIMEFRAME_M5", "M15": "TIMEFRAME_M15", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4"}
TESTER_PERIOD = {"M1": "M1", "M5": "M5", "M15": "M15", "H1": "H1"}


def _mt5():
    try:
        import MetaTrader5 as mt5  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - chỉ có trên Windows
        raise RuntimeError("Cần Windows + `pip install MetaTrader5` + terminal MT5 đang đăng nhập") from exc
    if not mt5.initialize():  # pragma: no cover
        raise RuntimeError(f"Không khởi tạo được MT5: {mt5.last_error()}")
    return mt5


def export_rates(symbol: str, timeframe: str, start: datetime, end: datetime, out: str | Path) -> Path:  # pragma: no cover
    mt5 = _mt5()
    tf = getattr(mt5, TIMEFRAMES[timeframe])
    rates = mt5.copy_rates_range(symbol, tf, start, end)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"MT5 không trả nến cho {symbol}: {mt5.last_error()}")
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)  # giờ server của sàn, giữ nguyên
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    return out


def symbol_config(symbol: str) -> dict:  # pragma: no cover
    mt5 = _mt5()
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"Không thấy mã {symbol} trên sàn này")
    return {
        "symbol": symbol,
        "point": info.point,
        "digits": info.digits,
        "contract_size": info.trade_contract_size,
        "volume_min": info.volume_min,
        "volume_step": info.volume_step,
        "volume_max": info.volume_max,
        "spread_points_now": info.spread,
    }


def write_tester_ini(
    path: str | Path,
    symbol: str,
    date_from: str,
    date_to: str,
    deposit: float = 10_000,
    leverage: int = 500,
    expert: str = "KW_RSI_PK_DCA",
    report: str = "kw_rsi_pk_dca_report",
    set_file: str | None = None,
    model: int = 4,
) -> Path:
    """Tạo file cấu hình Strategy Tester. model=4 là "Every tick based on real ticks"."""
    lines = [
        "[Tester]",
        f"Expert={expert}",
        f"Symbol={symbol}",
        "Period=M15",
        f"Model={model}",
        "Optimization=0",
        f"FromDate={date_from.replace('-', '.')}",
        f"ToDate={date_to.replace('-', '.')}",
        "ForwardMode=0",
        f"Deposit={deposit}",
        "Currency=USD",
        f"Leverage=1:{leverage}",
        "ExecutionMode=0",
        f"Report={report}",
        "ReplaceReport=1",
        "ShutdownTerminal=1",
        "Visual=0",
    ]
    if set_file:
        lines.append(f"ExpertParameters={set_file}")
    path = Path(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_strategy_tester(terminal_exe: str | Path, ini: str | Path, timeout_s: int = 7200) -> None:  # pragma: no cover
    subprocess.run([str(terminal_exe), f"/config:{Path(ini).resolve()}"], check=True, timeout=timeout_s)
