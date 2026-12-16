# Kênh XAUUSD

Chiến lược **RSI PK · DCA dương** trên vàng khung M15, viết lại từ hướng dẫn của EA `RSI PK · DCA Dương 4.60` (file `.ex5` đã biên dịch nên không đọc được mã; chỉ học luật từ hướng dẫn).

## Luật

- Chỉ đánh cùng chiều EMA200 khung H4 và H1.
- Mua khi RSI M15 xuống dưới 45 rồi cắt lên lại; bán khi RSI lên trên 55 rồi cắt xuống.
- Phân kỳ RSI ngược chiều thì tạm dừng chiều đó 20 nến M15.
- Lệnh đầu: dừng lỗ 1 ATR H1.
- Mỗi lần giá đóng cửa M15 đi thuận thêm 1 ATR H1: thêm 1 lệnh cùng khối lượng, tối đa 6.
- Sau lần nhồi thứ 2: dừng lỗ cả cụm về hoà vốn, rồi bám 3 ATR H1 từ giá tốt nhất.
- Cả cụm đóng cùng lúc. Grid DCA âm có sẵn nhưng mặc định tắt.

## Thành phần

| File | Việc |
| :--- | :--- |
| `src/trading_channels/xauusd/backtest.py` | Engine backtest nến M15: khớp giá mở nến sau, Ask = Bid + spread, dừng lỗ trong nến có xử lý nhảy giá, sụt equity theo điểm xấu nhất, cháy tài khoản |
| `src/trading_channels/xauusd/data.py` | Đọc CSV/MT5/Parquet hoặc tải nến 5 phút OANDA từ Hugging Face (`bunqi/OANDA_XAUUSD_Gold`), gộp M15, đưa H1/H4 vào chỉ từ nến đã đóng |
| `src/trading_channels/xauusd/strategy.py` | Tham số và các preset `rsi_pk_dca`, `no_dca`, `no_filters`, `negative_grid` |
| `src/trading_channels/xauusd/mt5_bridge.py` | Xuất nến và thông số mã từ MT5, tạo file `tester.ini` và chạy Strategy Tester (Windows). Không gửi lệnh thật |
| `src/trading_channels/xauusd/mt5_report.py` | Đọc báo cáo HTML của Strategy Tester |
| `mql5/KW_RSI_PK_DCA.mq5` | EA MQL5 mở mã, cùng luật như trên |
| `mql5/KW_LivePublisher.mq5` | EA chỉ đọc: gửi lệnh, vị thế và % vốn của EA (magic 20261215) lên `https://trading.dktr.workers.dev/api/live/xauusd` mỗi phút. Không đặt, sửa hay huỷ lệnh |
| `reference/seller_backtest_2026.json` | Số người bán công bố (chưa kiểm chứng) |
| `reference/bots.json` | So sánh với EA vàng trên MQL5 Market và mô hình trên Hugging Face |
| `src/trading_channels/xauusd/daily.py` | Vàng theo ngày: yếu tố ảnh hưởng và tương quan, dự báo 5 phiên kiểm tra walk-forward, backtest RSI ngày, báo cáo tuần/tháng, mùa vụ |

## Chạy backtest

```bash
python scripts/xauusd_backtest.py                                  # Hugging Face, kỳ trong configs.yaml
python scripts/xauusd_backtest.py --source mt5csv --path XAUUSD_M15.csv
```

GitHub Actions chạy lệnh đầu mỗi thứ Bảy (`.github/workflows/xauusd_backtest.yml`) và ghi `web/data/xauusd_backtest.json`.

## Kiểm chứng bằng MetaTrader 5 (Windows)

1. Chép `mql5/KW_RSI_PK_DCA.mq5` vào `MQL5/Experts/`, mở MetaEditor, bấm Compile (F7). Bản này chưa được biên dịch thử, nếu báo lỗi thì gửi lại thông báo lỗi.
2. Strategy Tester: XAUUSD, M15, "Every tick based on real ticks", cùng kỳ, vốn và lot như người bán.
3. Hoặc chạy tự động: `pip install MetaTrader5` rồi `python scripts/xauusd_mt5_export.py --tester "C:\Program Files\MetaTrader 5\terminal64.exe"`.
4. So hai kết quả: `python scripts/xauusd_compare_mt5.py --report report.htm --python-json web/data/xauusd_backtest.json`.

Backtest nến không thay được tick thật: spread giãn lúc ra tin, swap qua đêm và ký quỹ chưa mô phỏng. Khi hai bên lệch nhiều, tin MT5.

## Phân tích theo ngày

`scripts/export_web_data.py` ghi `web/data/xauusd_daily.json` từ `daily.py`. Giá vàng lấy từ `data/macro/XAUUSD_D.csv` (nến ngày OANDA, do `python -m trading_channels.market.macro` tải), nếu chưa có thì dùng quỹ GLD làm đại diện. Các yếu tố: USD (DXY), lợi suất 10 năm, lợi suất thực, lạm phát kỳ vọng, lãi suất Fed, dầu, VIX, cổ phiếu Mỹ, bạc, bitcoin, USD/VND.

Kết quả hiện tại trên GLD, ghi lại để so về sau: mô hình dự báo 5 phiên đúng khoảng 53% so với 52% nếu luôn đoán tăng (chưa có lợi thế); luật RSI theo ngày từ 2021 lãi khoảng −5% so với giữ vàng +91%, sụt tối đa nhỏ hơn.

## Xem chạy thật trên web (forward test)

Trang `/xauusd-mt5` hiện lệnh thật của EA cạnh backtest. Các bước, đều làm trên máy của bạn:

1. Cần một máy Windows hoặc VPS bật MT5 suốt tuần giao dịch. MT5 không chạy trên Cloudflare.
2. Dùng tài khoản demo trước. Chuyển sang tiền thật là quyết định của riêng bạn.
3. Tạo một chuỗi bí mật 24+ ký tự, thêm vào GitHub secret `LIVE_PUSH_TOKEN`, rồi chạy lại workflow "Deploy web trading".
4. Trong MT5: Tools > Options > Expert Advisors, bật Allow WebRequest và thêm `https://trading.dktr.workers.dev`.
5. Gắn `KW_RSI_PK_DCA` vào XAUUSD M15 và `KW_LivePublisher` vào một chart bất kỳ, điền `InpToken` bằng chuỗi ở bước 3, `InpMagic` = 20261215.

Web chỉ nhận số liệu, không giữ mật khẩu sàn, không gửi lệnh. Mặc định không gửi số tiền, chỉ gửi % lãi lỗ (`InpShowMoney=false`).
