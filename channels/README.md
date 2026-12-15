# Kênh (channels)

Repo tách thành các kênh độc lập. Mỗi kênh có mã nguồn, cấu hình, test và dữ liệu web riêng, nên sửa kênh này không làm hỏng kênh kia. Hệ MAVE-Q v8.2/v10 cũ trong `src/vn_rsi/` giữ nguyên.

| Kênh | Mã nguồn | Cấu hình / tài liệu | Test | Dữ liệu web |
| :--- | :--- | :--- | :--- | :--- |
| XAUUSD (vàng M15) | `src/trading_channels/xauusd/` | `channels/xauusd/` | `tests/test_xauusd_channel.py` | `web/data/xauusd_backtest.json` |
| Chứng khoán VN (vốn 100.000 đồng) | `src/trading_channels/vn_stocks/` | `channels/vn_stocks/` | `tests/test_vn_stocks_channel.py` | `web/data/vn_stocks.json` |
| Dữ liệu thị trường | `src/trading_channels/market/` (`export.py`, `macro.py`, `news.py`) | – | `tests/test_market_channel.py` | `web/data/market.json`, `board.json`, `global.json`, `news.json` |
| Dự báo vĩ mô 3 tháng | `src/trading_channels/market/forecast.py` | `data/forecasts/ledger.json` (sổ bản phát hành thật) | `tests/test_macro_forecast.py` | `web/data/macro_forecast.json` |
| Vàng theo ngày | `src/trading_channels/xauusd/daily.py` | `channels/xauusd/` | `tests/test_market_channel.py` | `web/data/xauusd_daily.json` |

Web của các kênh nằm ở `web/` (Cloudflare Worker `trading`, https://trading.dktr.workers.dev).

```bash
pip install -e . pytest
python -m pytest tests/test_xauusd_channel.py tests/test_vn_stocks_channel.py tests/test_market_channel.py tests/test_macro_forecast.py
python -m trading_channels.market.macro    # DXY, lợi suất, dầu, USD/VND, XAUUSD ngày -> data/macro (cần mạng)
python -m trading_channels.market.news     # tin RSS -> web/data/news.json (cần mạng)
python scripts/export_web_data.py          # dữ liệu VN, thị trường, vàng theo ngày cho web
python scripts/xauusd_backtest.py          # backtest XAUUSD, tải nến OANDA từ Hugging Face
cd web && npm run build                     # dựng web vào web/dist
```

Web có 5 tab chính và các mục con:

- Thị trường: Tổng quan, Cổ phiếu VN (bảng giá màu trần/tăng/tham chiếu/giảm/sàn, ngành, bản đồ nhiệt), Thế giới, Hàng hoá và tiền số, Vĩ mô và tỷ giá, Dự báo vĩ mô 3 tháng (dải dự báo và đường thực tế chạy dần).
- Tin tức: tin đáng chú ý xếp theo mức quan trọng, chia theo chủ đề.
- Chứng khoán VN: luật RSI cho vốn 100.000 đồng.
- XAUUSD: Tổng quan, Yếu tố ảnh hưởng, Dự báo, Backtest (ngày và M15), Báo cáo tuần, tháng, So sánh bot.
- Nghiên cứu.

Khi chưa có `data/macro/` (job vĩ mô chưa chạy), trang vàng dùng quỹ GLD làm đại diện và ghi rõ trên trang.

## Dự báo vĩ mô 3 tháng

`forecast.py` phát hành mỗi tháng một bản dự báo 63 phiên (Bitcoin 91 ngày) cho chỉ số đại diện Việt Nam, vàng, USD/VND, S&P 500, EEM, VIX, Bitcoin và các chuỗi lãi suất khi `data/macro/` có. Bản dự báo gồm trung vị và dải 10/25/75/90%, chỉ dùng dữ liệu tới ngày phát hành.

- Bản phát hành thật được ghi một lần vào `data/forecasts/ledger.json` và không tính lại. Workflow lưu file này cùng dữ liệu web, nên phải commit nó.
- Các bản trước đó được dựng lại walk-forward theo cùng quy tắc, ghi "dựng lại".
- Độ rộng dải được hiệu chỉnh theo kết quả các bản cũ đã kết thúc trước ngày phát hành, để khoảng 80% kết quả cuối kỳ nằm trong dải 80%.
- Trang `/du-bao-vi-mo` cho chọn chuỗi và bản dự báo, rồi cho đường thực tế chạy dần từng phiên với độ lệch so với trung vị.
