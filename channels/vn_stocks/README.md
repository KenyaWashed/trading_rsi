# Kênh chứng khoán Việt Nam (vốn 100.000 đồng)

"100k" được hiểu là **100.000 đồng**. Kênh này để học cách đánh RSI với tài khoản rất nhỏ, không phải khuyến nghị mua bán.

## Giả định tài khoản (`src/trading_channels/vn_stocks/account.py`)

- Chỉ mua được lô lẻ (1–99 cổ phiếu); phải mua được ít nhất 2 cổ.
- Phí 0,15% mỗi chiều, thuế bán 0,1%, mua bán lô lẻ kém giá thêm 0,3% mỗi chiều.
- Thanh toán T+2,5: sớm nhất bán sau 3 phiên. Không mua ở giá trần, không bán ở giá sàn, không bán khống.

## Luật (`strategies.py`)

| Luật | Mua | Bán |
| :--- | :--- | :--- |
| `rsi14_oversold` | Giá trên SMA200, RSI14 cắt lên 30 | RSI14 > 70, lỗ 7% hoặc giữ 30 phiên |
| `rsi2_pullback` | Giá trên SMA200, RSI2 < 10 | Đóng cửa trên SMA5, lỗ 7% hoặc giữ 10 phiên |

Mỗi lúc giữ 1 mã; nhiều tín hiệu thì chọn mã có RSI thấp nhất. Khớp ở giá mở phiên sau.

## Kết quả 2021 → 11/12/2026 (rổ 20 mã lớn, có phí)

| Cách đánh | 100.000 đ thành | CAGR | Sụt tối đa | Lệnh |
| :--- | ---: | ---: | ---: | ---: |
| RSI14 quá bán | 237.716 đ | 15,7% | −18,7% | 23 |
| RSI2 nhịp chỉnh | 47.145 đ | −11,9% | −54,9% | 168 |
| Mua và giữ cả rổ | 226.974 đ | 14,8% | −49,5% | – |

RSI2 thua vì mỗi vòng lô lẻ tốn khoảng 1%, lớn hơn lợi thế khoảng 0,6% sau 5 phiên của tín hiệu. Rổ là các mã còn niêm yết hôm nay nên có thiên lệch sống sót.

`screen.py` lọc mã theo tiêu chí (mua được ≥2 cổ, trên SMA200, RSI2 < 10, thanh khoản 20 phiên ≥ 50 tỷ). Đó là danh sách để theo dõi, không phải lệnh mua.

```bash
python scripts/export_web_data.py   # ghi web/data/vn_stocks.json và web/data/market.json
```
