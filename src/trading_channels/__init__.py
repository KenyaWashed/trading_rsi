"""Kênh giao dịch tách riêng.

- ``trading_channels.xauusd``: vàng XAUUSD khung M15, chiến lược RSI pullback + DCA dương,
  backtest có kiểm soát nhìn trước (look-ahead), nối MetaTrader 5.
- ``trading_channels.vn_stocks``: chứng khoán Việt Nam, RSI cho tài khoản nhỏ (100.000 VND, lô lẻ).

Package ``vn_rsi`` (MAVE-Q) giữ nguyên; kênh VN gọi lại dữ liệu và luật thị trường của nó.
"""
