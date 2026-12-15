# Kênh (channels)

Repo tách thành các kênh độc lập. Mỗi kênh có mã nguồn, cấu hình, test và dữ liệu web riêng, nên sửa kênh này không làm hỏng kênh kia. Hệ MAVE-Q v8.2/v10 cũ trong `src/vn_rsi/` giữ nguyên.

| Kênh | Mã nguồn | Cấu hình / tài liệu | Test | Dữ liệu web |
| :--- | :--- | :--- | :--- | :--- |
| XAUUSD (vàng M15) | `src/trading_channels/xauusd/` | `channels/xauusd/` | `tests/test_xauusd_channel.py` | `web/data/xauusd_backtest.json` |
| Chứng khoán VN (vốn 100.000 đồng) | `src/trading_channels/vn_stocks/` | `channels/vn_stocks/` | `tests/test_vn_stocks_channel.py` | `web/data/vn_stocks.json` |
| Dữ liệu thị trường | `src/trading_channels/market/` (`export.py`, `macro.py`, `news.py`) | – | `tests/test_market_channel.py` | `web/data/market.json`, `board.json`, `global.json`, `news.json` |
| Vàng theo ngày | `src/trading_channels/xauusd/daily.py` | `channels/xauusd/` | `tests/test_market_channel.py` | `web/data/xauusd_daily.json` |

Web của các kênh nằm ở `web/` (Cloudflare Worker `trading`, https://trading.dktr.workers.dev).

```bash
pip install -e . pytest
python -m pytest tests/test_xauusd_channel.py tests/test_vn_stocks_channel.py tests/test_market_channel.py
python -m trading_channels.market.macro    # DXY, lợi suất, dầu, USD/VND, XAUUSD ngày -> data/macro (cần mạng)
python -m trading_channels.market.news     # tin RSS -> web/data/news.json (cần mạng)
python scripts/export_web_data.py          # dữ liệu VN, thị trường, vàng theo ngày cho web
python scripts/xauusd_backtest.py          # backtest XAUUSD, tải nến OANDA từ Hugging Face
cd web && npm run build                     # dựng web vào web/dist
```

Web có 5 tab chính và các mục con:

- Thị trường: Tổng quan, Cổ phiếu VN (bảng giá màu trần/tăng/tham chiếu/giảm/sàn, ngành, bản đồ nhiệt), Thế giới, Hàng hoá và tiền số, Vĩ mô và tỷ giá.
- Tin tức: tin đáng chú ý xếp theo mức quan trọng, chia theo chủ đề.
- Chứng khoán VN: luật RSI cho vốn 100.000 đồng.
- XAUUSD: Tổng quan, Yếu tố ảnh hưởng, Dự báo, Backtest (ngày và M15), Báo cáo tuần, tháng, So sánh bot.
- Nghiên cứu.

Khi chưa có `data/macro/` (job vĩ mô chưa chạy), trang vàng dùng quỹ GLD làm đại diện và ghi rõ trên trang.
