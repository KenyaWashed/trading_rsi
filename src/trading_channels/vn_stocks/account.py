"""Tài khoản nhỏ trên HOSE: lô lẻ, phí, thuế, T+2,5, trần/sàn.

Luật lấy từ ``configs/market_rules.yaml`` của repo (HOSE ±7%, T+2,5, thuế bán 0,1%).
Lô lẻ (1 đến 99 cổ phiếu) khớp trên bảng lô lẻ, thanh khoản mỏng hơn lô chẵn: mô phỏng thêm
chênh lệch giá ``odd_lot_spread_bps`` mỗi chiều.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class SmallAccountConfig:
    capital_vnd: float = 100_000.0
    commission_bps: float = 15.0  # 0,15% mỗi chiều; nhiều công ty đang miễn phí, đặt 0 để xem
    min_commission_vnd: float = 0.0
    sell_tax_bps: float = 10.0  # 0,1% trên giá trị bán
    odd_lot_spread_bps: float = 30.0  # trượt giá thêm vì bảng lô lẻ mỏng
    settlement_bars: int = 3  # mua phiên T, sớm nhất bán được phiên T+3 theo dữ liệu ngày (T+2,5)
    price_limit_pct: float = 0.07

    def to_dict(self) -> dict:
        return asdict(self)

    def buy_cost(self, price: float, shares: int) -> float:
        gross = price * (1 + self.odd_lot_spread_bps / 1e4) * shares
        fee = max(gross * self.commission_bps / 1e4, self.min_commission_vnd if shares else 0.0)
        return gross + fee

    def sell_proceeds(self, price: float, shares: int) -> float:
        gross = price * (1 - self.odd_lot_spread_bps / 1e4) * shares
        fee = max(gross * self.commission_bps / 1e4, self.min_commission_vnd if shares else 0.0)
        return gross - fee - gross * self.sell_tax_bps / 1e4

    def max_shares(self, cash: float, price: float) -> int:
        n = int(cash // (price * (1 + (self.odd_lot_spread_bps + self.commission_bps) / 1e4)))
        while n > 0 and self.buy_cost(price, n) > cash:
            n -= 1
        return max(n, 0)
