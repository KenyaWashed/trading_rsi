"""Tham số chiến lược RSI PK DCA dương cho XAUUSD.

Bản cài đặt mở, viết lại từ mô tả công khai trong hướng dẫn EA "RSI PK · DCA Dương" bản 4.60
(không dịch ngược file .ex5). Mặc định = bộ thông số mà hướng dẫn nói đã backtest.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class StrategyParams:
    # Lệnh đầu
    rsi_period: int = 14
    rsi_buy_level: float = 45.0  # MUA: RSI M15 xuống dưới rồi cắt lên mức này
    rsi_sell_level: float = 55.0  # BÁN: RSI M15 lên trên rồi cắt xuống mức này
    # Bộ lọc xu hướng
    ema_period: int = 200
    use_ema_h4: bool = True
    use_ema_h1: bool = True
    # Tạm dừng khi phân kỳ ngược chiều
    divergence_pause: bool = True
    pause_bars: int = 20
    pivot_span: int = 3  # đỉnh/đáy xác nhận khi cao/thấp hơn 3 nến mỗi bên
    divergence_lookback: int = 60
    # DCA dương
    enable_dca: bool = True
    atr_period: int = 14
    sl_atr: float = 1.0
    add_step_atr: float = 1.0
    max_orders: int = 6
    breakeven_after_adds: int = 2
    trail_atr: float = 3.0
    trail_from_first: bool = False
    allow_buy: bool = True
    allow_sell: bool = True
    # Biến thể so sánh: lưới DCA âm (nhồi khi giá đi ngược, nhân lot). Mặc định tắt như hướng dẫn.
    negative_grid: bool = False
    grid_lot_multiplier: float = 1.5
    grid_take_profit_atr: float = 1.0
    grid_stop_beyond_last_atr: float = 1.0
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["tags"] = list(self.tags)
        return d


PRESETS: dict[str, StrategyParams] = {
    "rsi_pk_dca": StrategyParams(tags=("mặc định hướng dẫn",)),
    "no_dca": StrategyParams(enable_dca=False, max_orders=1, trail_from_first=True, tags=("1 lệnh, không nhồi",)),
    "no_filters": StrategyParams(use_ema_h4=False, use_ema_h1=False, divergence_pause=False, tags=("bỏ EMA200 và phân kỳ",)),
    "negative_grid": StrategyParams(negative_grid=True, enable_dca=False, tags=("lưới DCA âm, rủi ro cao",)),
}
