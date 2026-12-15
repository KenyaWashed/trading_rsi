"""Kênh XAUUSD: dữ liệu, chỉ báo, chiến lược RSI PK DCA dương, backtest và cầu nối MT5."""

from .backtest import BacktestConfig, BacktestResult, run_backtest
from .strategy import StrategyParams

__all__ = ["BacktestConfig", "BacktestResult", "StrategyParams", "run_backtest"]
