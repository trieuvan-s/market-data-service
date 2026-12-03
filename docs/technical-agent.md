# Tích hợp technical-agent

Tài liệu để một **agent phân tích kỹ thuật** lấy dữ liệu từ service này. Có 3 cách, chọn theo cách agent của bạn được xây.

## Nguồn nào cho việc nào (quan trọng)
| Việc | Gọi ở đâu |
|---|---|
| Giá EOD, chỉ báo kỹ thuật (SMA/EMA/RSI/MACD…) | **service này** — `/v1/indicators`, `/v1/ohlcv`, `/v1/data?intent=eod` |
| Phân tích cơ bản (BCTC, chỉ số, định giá, rating) | **service này** — `/v1/fa/*` (bridge → TCBS MCP, worker chỉ gọi HTTP) |
| Giá/nến realtime, intraday (bot) | `/v1/data?intent=intraday` (cần API key SSI/DNSE) |

### Endpoint FA (nguồn TCBS qua bridge — cách B, không cần OAuth phía worker)
| Path | Mô tả |
|---|---|
| `GET /v1/fa/overview/{sym}` | hồ sơ DN + rating + sở hữu NN |
| `GET /v1/fa/ratios/{sym}?period=year\|quarter&from_year=2024` | chỉ số: P/E, P/B, ROE, ROA, EPS… |
| `GET /v1/fa/income/{sym}?period=&from_year=` | KQKD |
| `GET /v1/fa/balance/{sym}?...` | BCĐKT |
| `GET /v1/fa/cashflow/{sym}?...` | LCTT |
| `GET /v1/fa/rating/{sym}?ftype=TICKER\|TOP200\|INDUSTRY` | điểm đánh giá theo chiều |

Tự nhận Bank/NonBank theo `companyType`. Có cache (TTL mặc định 6h). Chưa đăng nhập TCBS → HTTP 503 (chạy `mds-tcbs-login`). Chi tiết bridge/OAuth: [ARCHITECTURE.md](ARCHITECTURE.md).

**Nguồn phụ vnstock:** thêm `?source=vnstock` vào các endpoint FA để lấy từ vnstock thay TCBS (shape khác, bọc trong `{_source, kind, data}`; bản community giới hạn 4 kỳ). Giá qua vnstock: đặt `MDS_PROVIDERS=vndirect,ssi,vnstock`. vnstock cần cài extra `pip install ".[fa-vnstock]" --extra-index-url https://vnstocks.com/api/packages` (Python ≤3.13; thiếu extra-index thì pip lấy bản 4.x đã hết hạn license) + đã tự chặn vnai ghi cấu hình.

**Auto-fallback FA:** khi TCBS lỗi/hết hạn, endpoint FA **tự chuyển vnstock** (gắn nhãn `_fallback_from`); tắt bằng `MDS_FA_AUTO_FALLBACK=0`. Bridge **tự refresh token** khi access_token hết hạn (8h) — trong suốt với worker.

### Chỉ báo kỹ thuật `/v1/indicators/{sym}`
- `source=computed` (mặc định): **tự tính đủ bộ** — SMA & EMA (10/20/50/100/200), Bollinger, MACD, RSI, ATR, **ADX, Stochastic %K/%D**. Đã cross-check khớp TCBS.
- `source=tcbs`: dùng bộ precomputed của TCBS (SMA5/20, BB, MACD, RSI, ADX, Stochastic).

## Cách 1 — Gọi HTTP trực tiếp (mọi ngôn ngữ)
Service chạy tại `http://<host>:8000`. Agent gọi:

```
GET /v1/indicators/{symbol}?days=400
```
Trả JSON:
```json
{
  "symbol": "FPT", "source": "vndirect", "asof": "2026-09-18",
  "close": 74.6, "change_pct": 0.4,
  "ma10": 73.19, "ma20": 72.39, "ma50": 69.95, "ma100": 71.31, "ma200": 79.89,
  "ema10": 73.30, "ema20": 72.45, "ema50": 71.46, "ema100": 73.04, "ema200": 78.34,
  "rsi14": 62.0, "macd": 1.06, "macd_signal": 0.95, "macd_hist": 0.12,
  "bb_mid": 72.4, "bb_upper": 75.1, "bb_lower": 69.6, "atr14": 1.53, "vol_avg20": 5581800
}
```
Các endpoint khác: `/v1/ohlcv/{symbol}?days=` (nến thô), `/v1/symbols`, `/health`.

## Cách 2 — Thư viện Python
```python
from market_data.client import MarketDataClient
c = MarketDataClient("http://localhost:8000")

snap = c.indicators("FPT", days=400)
if snap["close"] > snap["ema50"] and snap["macd"] > snap["macd_signal"]:
    print("FPT: trên EMA50 + MACD dương")

# nhiều mã một lần
data = c.indicators_many(["FPT", "VCB", "MSN"])
```

## Cách 3 — Agent shell-out (Claude Code subagent / skill)
Agent chạy lệnh và đọc JSON ở stdout:
```bash
mds-indicators FPT VCB MSN --days 400
# hoặc khi chưa cài package:
python -m market_data.client FPT VCB MSN --url http://localhost:8000
```

## Tool spec (đăng ký cho agent framework)
```json
{
  "name": "get_technical_indicators",
  "description": "Lấy snapshot chỉ báo kỹ thuật (MA/EMA 10-200, RSI, MACD, Bollinger, ATR) của một mã cổ phiếu VN theo dữ liệu EOD.",
  "input_schema": {
    "type": "object",
    "properties": {
      "symbol": {"type": "string", "description": "Mã CK, vd FPT"},
      "days": {"type": "integer", "default": 400, "description": "Số ngày lịch sử"}
    },
    "required": ["symbol"]
  }
}
```
Backend của tool: `GET {SERVICE_URL}/v1/indicators/{symbol}?days={days}`.

## Gợi ý prompt cho technical-agent
> Bạn là chuyên gia phân tích kỹ thuật. Dùng tool `get_technical_indicators` lấy số liệu
> mã người dùng hỏi, rồi nhận định: xu hướng (giá vs EMA20/50/200), động lượng (MACD, RSI),
> biến động (Bollinger, ATR). **Chỉ mô tả kỹ thuật, không đưa lời khuyên mua/bán.**

> ⚠️ Dữ liệu là EOD (cuối ngày). Cần giá trong phiên → xem endpoint intraday (mục realtime, cần API key).
