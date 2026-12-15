"""Chỉ báo dùng cho kênh XAUUSD, tính giống MetaTrader 5.

- RSI: làm mượt kiểu Wilder (giống iRSI của MT5).
- ATR: Wilder trên True Range (MT5 iATR dùng SMA; tham số ``wilder`` chọn kiểu).
- EMA: alpha = 2/(n+1), khởi tạo bằng SMA n nến đầu (giống iMA MODE_EMA).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.where(avg_loss != 0.0, 100.0)
    return out


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    return tr


def atr(df: pd.DataFrame, period: int = 14, wilder: bool = False) -> pd.Series:
    tr = true_range(df)
    if wilder:
        return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    return tr.rolling(period, min_periods=period).mean()  # MT5 iATR


def ema(close: pd.Series, period: int) -> pd.Series:
    values = close.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return pd.Series(out, index=close.index)
    alpha = 2.0 / (period + 1.0)
    out[period - 1] = values[:period].mean()
    for i in range(period, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return pd.Series(out, index=close.index)
