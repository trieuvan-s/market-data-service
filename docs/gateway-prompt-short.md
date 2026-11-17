# Gọi dữ liệu qua MDS Gateway (bản ngắn cho Lead Engineer)

Mọi dữ liệu thị trường lấy qua gateway này, KHÔNG tự gọi VNDirect/SSI/TCBS/Yahoo/SEC/FRED.

**Kết nối:** `http://127.0.0.1:8000` (chỉ localhost, không auth, chỉ `GET`, trả JSON). Spec đầy đủ: `/openapi.json`.

## Trước khi gọi
- `GET /health/ready` → 200 là đủ nguồn lõi; 503 là thiếu (đọc `not_ready`). Nguồn nào lỗi: `GET /health/deps`.
- Tình trạng nhanh không cần gọi API: đọc file `D:\market-data-service\logs\gateway_status.json` (`ready`, `failing[]`, `checked_at`).

## Endpoint chính
| Nhóm | Ví dụ |
|---|---|
| Giá VN | `/v1/ohlcv/FPT?days=60` · `/v1/indicators/FPT` (MA/EMA/RSI/MACD/ADX/Stoch) · `/v1/symbols` |
| Cơ bản (FA) | `/v1/fa/overview/FPT` · `/v1/fa/ratios/FPT?from_year=2023` · `/v1/fa/{income,balance,cashflow}/FPT?period=quarter&from_year=2025` |
| FA mở rộng | `/v1/reference/FPT/industry` (ICB + mã cùng ngành) · `/v1/fa/screen?sector=8300&metrics=roe,pe,pb` (cả ngành 1 lần) · `/v1/fa/dividends/FPT` · `/v1/fa/ratios?symbols=A,B,C` (batch ≤30) · thêm `?schema=v2` để shape bất biến · `/v1/vn/macro/{chỉ tiêu}` (503 tới khi có khoá vnstock) · `/health/ready?require=eod_vn,fa_vn` |
| Chuyên ngành & TCBS mở rộng | `/v1/fa/specialized/VCB` (NIM/NPL/CIR/LDR — **chỉ ngân hàng có số**, CAR/CASA null) · `/v1/sector/8300/fa/{income,balance,cashflow,ratios}` (gộp toàn ngành) · `/v1/fa/governance/FPT` (lãnh đạo, cổ đông, công ty con, kiểm toán) · `/v1/fa/insider-dealing/FPT` · `/v1/fa/events/FPT` + `/v1/fa/events/detail/{id}` · `/v1/news/FPT` + `/v1/news/detail/{id}` · `/v1/market/flow/FPT` (ngoại theo mã) · `/v1/market/investor-classify?exchange=HOSE` · `/v1/fa/projection/FPT` (**dự phóng**) · `/v1/fa/recommendations/FPT` · `/v1/fa/peers/FPT` · `/v1/fa/price-range/FPT` · `/v1/rs-rating/FPT` · `/v1/gauge/FPT` · `/v1/fa/company/FPT` · `/v1/fa/asset-structure/FPT` · `/v1/fa/cashflow-analyze/FPT` |
| Thị trường | `/v1/market/overview?exchange=HOSE` · `/v1/market/{breadth,foreign,flow,index,leaders,heatmap}` (exchange: HOSE/HNX/UPCOM/VN30/HNX30) |
| Ngành (ICB L2) | `/v1/sector/list` · `/v1/sector/overview` · `/v1/sector/money-flow` · `/v1/sector/8300/{breadth,foreign,flow,index,leaders,heatmap}` |
| Thế giới | `/v1/world/markets` (bảng mã + alias, đọc 1 lần) · `/v1/world/{snapshot,indices,fx,crypto}` · `/v1/world/quote/AAPL` · `/v1/world/quotes?symbols=A,B` (≤20 mã) · `/v1/world/ohlcv/AAPL` · `/v1/world/sec/{lookup,filings,concept,frames}` |
| Vĩ mô/chính sách | `/v1/policy/catalog` (tên chỉ tiêu → mã gốc) · `/v1/policy/{macro,imf,ecb}` · `/v1/policy/us/{debt,treasury-rates,fred/DGS10}` |

## Quy tắc bắt buộc
1. **Bẫy 1e9:** có `money_unit_vnd` nghĩa là khoản mục tiền tính theo đơn vị đó — nhóm lấy từ TCBS (BCTC/ratio `?source=tcbs`, `/v1/sector/*/fa/*`, projection, asset-structure, cashflow-analyze) là **tỷ VND** (1e9), còn VNDirect trả **đồng** và tự khai trong `unit`.
1. Mỗi response 200 của `/v1/*` có 4 khoá cấp cao nhất `source`, `asof`, `currency`, `unit`: **trích đúng `source`, nêu đúng `asof`** (mốc của dữ liệu, không phải ngày gọi). `asof:null` + `asof_note` = nguồn không cho ngày, đừng gắn ngày hôm nay. `currency:null` = nhiều tiền tệ, đọc từng mục. **Cẩn thận 1000 lần:** `price_unit_vnd` = 1 đơn vị giá bằng bao nhiêu đồng — `/v1/ohlcv`, `/v1/indicators` là **1000** (nghìn đồng), `/v1/market`, `/v1/sector`, `/v1/fa/overview` là **1** (đồng). (`_source` vẫn còn, bằng `source`.)
2. `null` = nguồn không có, KHÔNG diễn giải thành 0. Ngoài phiên, số liệu là của ngày giao dịch gần nhất: nói đúng ngày.
3. `503` = không có nguồn cho yêu cầu này (không retry dồn dập, dùng nguồn khác hoặc báo thiếu). `502` = lỗi nguồn ngoài, thử lại sau. `400` = tham số sai. `404` = nguồn không có dữ liệu cho mã/yêu cầu này (đừng retry).
4. Không có dữ liệu thì nói không có, không suy từ kiến thức nền.

## Hiện trạng cần biết
- **FA**: từ 2026-11-13 TCBS nối lại: mặc định `_source:"tcbs"` (shape TCBS, đơn vị tỷ VND, kỳ `year`/`quarter`, `quarter:5` = cả năm; `asof` suy từ kỳ, có `asof_note`). Có `_fallback_from` = TCBS lỗi, đang chạy dự phòng VNDirect (**vnstock 5 đã bị tắt từ 11/11/2026, không còn là dự phòng**). Các nguồn **khác shape** ở v1 — muốn shape cố định dùng `?schema=v2` (BCTC/ratio chỉ VNDirect; overview chỉ TCBS, có thêm `exchange`, `icb_l2/l4`; không fallback ngầm); chi tiết `docs/gateway-prompt.md` mục B2/B3. **Cẩn thận 1000 lần:** `/v1/indicators?source=tcbs` giá bằng **đồng** (`price_unit_vnd:1`), bản mặc định bằng nghìn đồng. Bộ khoá `key_figures` giống nhau cho mọi loại hình (ngân hàng/CK/bảo hiểm: khoá không áp dụng = `null` + lý do). BCTC VNDirect dài 12 năm / 5 năm quý, có `net_income_parent` (LNST cổ đông mẹ), mọi trường thiếu là `null`. Mỗi lần gọi chỉ **một** nguồn trả lời, chưa kiểm chứng chéo → với số liệu quan trọng hãy đối chiếu thêm.
- **Market/Sector**: `_source:"derived:vndirect+ssi"` = tự tính từ từng mã, theo **ngày** (không có trong phiên). Chỉ số ngành là chỉ số tự dựng (`derived:true`), điểm đóng góp ở `leaders` là xấp xỉ (`approx:true`): nói rõ khi trích dẫn.
- `/v1/fa/rating/*` (chỉ có TCBS) dùng được khi TCBS nối; TCBS lỗi thì 503. **Không khả dụng (503)**: `/v1/intraday/*` (chưa cấu hình key realtime), `/v1/vn/macro/*` (cần khoá vnstock).
- Gateway có watchdog tự bật lại trong ≤ 5 phút; nếu gặp lỗi kết nối, chờ vài phút rồi gọi lại, đừng khởi động thủ công.
