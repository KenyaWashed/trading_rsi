"""Nạp dữ liệu XAUUSD và dựng khung M15/H1/H4 không nhìn trước.

Nguồn hỗ trợ:
1. ``load_mt5_csv``: file xuất từ MT5 (History Center hoặc ``scripts/xauusd_mt5_export.py``).
   Đây là nguồn chuẩn nhất vì khớp giá và spread của chính sàn bạn chạy EA.
2. ``load_parquet``/``load_csv``: cột time, open, high, low, close[, volume][, spread].
3. ``load_hf_oanda_5m``: dataset Hugging Face ``bunqi/OANDA_XAUUSD_Gold`` (nến 5 phút, file theo tháng),
   dùng cho backtest chạy trong GitHub Actions khi không có máy Windows.

Quy tắc chống nhìn trước: giá trị của khung lớn (H1, H4) tại một nến M15 chỉ được lấy từ
nến khung lớn ĐÃ ĐÓNG trước thời điểm mở của nến M15 kế tiếp.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .indicators import atr, ema, rsi

OHLC = ["open", "high", "low", "close"]


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={c: c.strip("<>").lower() for c in df.columns})
    if "time" not in df.columns and "date" in df.columns:
        df = df.rename(columns={"date": "time"})
    t = df["time"]
    if pd.api.types.is_integer_dtype(t) or pd.api.types.is_float_dtype(t):
        unit = "ms" if float(t.iloc[0]) > 1e11 else "s"
        df["time"] = pd.to_datetime(t, unit=unit, utc=True)
    else:
        df["time"] = pd.to_datetime(t, utc=True)
    df = df.drop_duplicates("time").sort_values("time").set_index("time")
    keep = [c for c in [*OHLC, "volume", "tick_volume", "spread"] if c in df.columns]
    df = df[keep].astype(float)
    if "tick_volume" in df.columns and "volume" not in df.columns:
        df = df.rename(columns={"tick_volume": "volume"})
    return df.dropna(subset=OHLC)


def load_mt5_csv(path: str | Path) -> pd.DataFrame:
    """File MT5: <DATE> <TIME> <OPEN> <HIGH> <LOW> <CLOSE> <TICKVOL> <VOL> <SPREAD>, tách bằng tab."""
    raw = pd.read_csv(path, sep=None, engine="python")
    cols = {c: c.strip("<>").lower() for c in raw.columns}
    raw = raw.rename(columns=cols)
    if "date" in raw.columns and "time" in raw.columns:
        raw["time"] = raw["date"].astype(str) + " " + raw["time"].astype(str)
        raw = raw.drop(columns=["date"])
    if "tickvol" in raw.columns:
        raw = raw.rename(columns={"tickvol": "volume"}).drop(columns=["vol"], errors="ignore")
    return _normalise(raw)


def load_csv(path: str | Path) -> pd.DataFrame:
    return _normalise(pd.read_csv(path))


def load_parquet(path: str | Path) -> pd.DataFrame:
    return _normalise(pd.read_parquet(path))


def hf_oanda_5m_urls(months: Iterable[pd.Period]) -> list[str]:
    base = "https://huggingface.co/datasets/bunqi/OANDA_XAUUSD_Gold/resolve/main/5/"
    urls = []
    for p in months:
        start = p.start_time.strftime("%Y-%m-%d")
        end = p.end_time.strftime("%Y-%m-%d")
        urls.append(f"{base}OANDA_XAUUSD_Gold_5_{start}_to_{end}.parquet")
    return urls


def load_hf_oanda_5m(start: str, end: str, cache_dir: str | Path = "data/xauusd_hf") -> pd.DataFrame:
    """Tải nến 5 phút OANDA theo tháng từ Hugging Face rồi ghép lại (cần mạng)."""
    import httpx

    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    months = pd.period_range(start=start, end=end, freq="M")
    frames = []
    with httpx.Client(follow_redirects=True, timeout=120.0) as client:
        for url in hf_oanda_5m_urls(months):
            local = cache / url.rsplit("/", 1)[-1]
            if not local.exists():
                r = client.get(url)
                if r.status_code == 404:
                    continue
                r.raise_for_status()
                local.write_bytes(r.content)
            frames.append(load_parquet(local))
    if not frames:
        raise RuntimeError("Không tải được tháng nào từ bunqi/OANDA_XAUUSD_Gold")
    df = pd.concat(frames).sort_index()
    df = df[~df.index.duplicated()]
    return df.loc[pd.Timestamp(start, tz="UTC") : pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)]


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Gộp nến; nhãn = thời điểm MỞ nến (giống MT5)."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df.columns:
        agg["volume"] = "sum"
    if "spread" in df.columns:
        agg["spread"] = "mean"
    out = df.resample(rule, label="left", closed="left").agg(agg)
    return out.dropna(subset=OHLC)


@dataclass
class Frames:
    m15: pd.DataFrame  # nến M15 kèm cột chỉ báo đã căn thời gian


def _align_closed(higher: pd.DataFrame, cols: list[str], step: pd.Timedelta, m15_index: pd.DatetimeIndex) -> pd.DataFrame:
    """Đưa giá trị khung lớn về M15, chỉ dùng nến khung lớn đã đóng.

    Nến khung lớn mở lúc T đóng lúc T+step. Nến M15 mở lúc t, đóng lúc t+15m, được xét khi
    đóng. Vậy tại M15 (t) ta được dùng nến lớn có T+step <= t+15m.
    """
    avail = higher[cols].copy()
    avail.index = avail.index + step  # thời điểm giá trị trở nên biết được
    decision_time = m15_index + pd.Timedelta(minutes=15)
    aligned = avail.reindex(avail.index.union(decision_time)).ffill().reindex(decision_time)
    aligned.index = m15_index
    return aligned


def build_frames(
    raw: pd.DataFrame, rsi_period: int = 14, atr_period: int = 14, ema_period: int = 200, point: float | None = None
) -> Frames:
    """Từ nến bất kỳ (M1/M5/M15) dựng M15 kèm RSI M15, ATR H1, EMA200 H1/H4 đã căn.

    ``point``: giá trị 1 point của mã (vd 0.01 với XAUUSD đa số sàn). Khi có cột ``spread``
    (đơn vị point, như file MT5) thì spread theo nến được dùng thay spread cố định.
    """
    m15 = resample(raw, "15min") if _bar_minutes(raw) < 15 else raw.copy()
    h1 = resample(raw, "1h")
    h4 = resample(raw, "4h")
    if "spread" in m15.columns and point:
        m15["spread_px"] = m15["spread"] * point
    m15["rsi"] = rsi(m15["close"], rsi_period)
    h1["atr"] = atr(h1, atr_period)
    h1["ema"] = ema(h1["close"], ema_period)
    h4["ema"] = ema(h4["close"], ema_period)
    a1 = _align_closed(h1, ["atr", "ema"], pd.Timedelta(hours=1), m15.index)
    a4 = _align_closed(h4, ["ema"], pd.Timedelta(hours=4), m15.index)
    m15["atr_h1"] = a1["atr"].to_numpy()
    m15["ema_h1"] = a1["ema"].to_numpy()
    m15["ema_h4"] = a4["ema"].to_numpy()
    return Frames(m15=m15)


def _bar_minutes(df: pd.DataFrame) -> float:
    if len(df) < 3:
        return 15.0
    return float(pd.Series(df.index).diff().dropna().median().total_seconds() / 60.0)
