# Gateway dữ liệu — tài liệu tích hợp cho service & agent khác

`market-data-service` là **một cửa** cho dữ liệu chứng khoán VN + thế giới + vĩ mô.
Service khác chỉ gọi HTTP GET, không cần OAuth, không cần API key của nguồn gốc.

**Phần A** dán thẳng vào system prompt của agent. **Phần B** cho người viết code.
Số liệu ví dụ lấy từ lần gọi thật 2026-10-28.

---

## A. System prompt (copy nguyên khối)

```text
NGUỒN DỮ LIỆU: market-data-service

    BASE = http://127.0.0.1:8000      (đổi theo môi trường)

Mọi dữ liệu thị trường lấy qua gateway này. KHÔNG tự gọi TCBS, Yahoo, SEC, World Bank
hay bất kỳ nguồn gốc nào — gateway đã gom, chuẩn hoá và cache sẵn.
Tất cả là GET, trả JSON, không cần auth.

── MỞ ĐẦU PHIÊN ────────────────────────────────────────────────────────────────
GET /health/ready        200 = đủ nguồn để phục vụ · 503 = chưa sẵn sàng (dừng, báo
                         người vận hành, đừng coi là "không có dữ liệu")
                         ?require=eod_vn,fa_vn = chỉ xét nhóm nguồn bạn thật sự cần
GET /v1/world/markets    bảng mã 4 thị trường thế giới + alias chỉ số (đọc 1 lần)

── CHỨNG KHOÁN VIỆT NAM ────────────────────────────────────────────────────────
GET /v1/ohlcv/{mã}?days=400                 giá EOD
GET /v1/indicators/{mã}?days=400            TA đủ bộ: ma/ema 10-200, rsi14, macd,
                                            bollinger, atr14, adx14, stoch
GET /v1/fa/overview/{mã}                    hồ sơ DN (?schema=v2 = shape cố định)
GET /v1/fa/ratios/{mã}?period=year|quarter  P/E, P/B, ROE, ROA, EPS…
GET /v1/fa/income|balance|cashflow/{mã}     BCTC (tự nhận ngân hàng/phi ngân hàng)
GET /v1/fa/{ratios|income|balance|cashflow}?symbols=A,B,C    batch, tối đa 30 mã
GET /v1/fa/rating/{mã}                      điểm đánh giá đa chiều
GET /v1/fa/specialized/{mã}                 chỉ tiêu CHUYÊN NGÀNH: NIM, NPL, bao phủ dự
                                            phòng, CIR, LDR, tăng trưởng tín dụng. CHỈ
                                            ngân hàng có số; CAR/CASA luôn null + lý do
GET /v1/fa/screen?sector=8300&metrics=roe,pe,pb    FA cả ngành 1 lần + stats so sánh
GET /v1/reference/{mã}/industry             ICB L1-L4 + mã cùng ngành đang niêm yết
GET /v1/fa/dividends/{mã}                   cổ tức theo sự kiện + tổng theo năm
GET /v1/fa/governance/{mã}                  lãnh đạo, cổ đông lớn, công ty con, kiểm toán
GET /v1/fa/insider-dealing/{mã}             giao dịch nội bộ / người liên quan
GET /v1/fa/events/{mã} · /v1/news/{mã}      sự kiện DN · tin công bố
GET /v1/fa/events/detail/{id} · /v1/news/detail/{id}         nội dung đầy đủ (HTML thô)
GET /v1/fa/projection/{mã}                  SỐ DỰ PHÓNG của nguồn (is_forecast, asof null)
GET /v1/fa/recommendations/{mã}             khuyến nghị CTCK — Ý KIẾN CỦA NGUỒN
GET /v1/fa/peers/{mã}                       mã cùng ngành + vốn hoá, PE, PB, ROE, beta
GET /v1/fa/price-range/{mã}                 đỉnh/đáy 12 tháng (giá bằng ĐỒNG)
GET /v1/fa/company/{mã}                     mô tả DN: lịch sử, rủi ro, chiến lược (HTML)
GET /v1/fa/asset-structure|cashflow-analyze/{mã}   cơ cấu TS · phân tích dòng tiền
GET /v1/rs-rating/{mã}                      RS rating 0-100 của nguồn, theo ngày
GET /v1/gauge/{mã}?period=D                 tín hiệu kỹ thuật tổng hợp CỦA NGUỒN
GET /v1/market/overview?exchange=HOSE       độ rộng + ngoại ròng + dòng tiền + dẫn dắt
GET /v1/market/breadth|foreign|flow|index|leaders|heatmap?exchange=HOSE&days=30
GET /v1/market/flow/{mã}                    ngoại mua/bán/ròng THEO MÃ (khối lượng)
GET /v1/market/investor-classify?exchange=HOSE     3 nhóm NĐT, theo sàn HOẶC ngành
GET /v1/sector/list                         19 ngành ICB L2 (lấy mã ngành ở đây)
GET /v1/sector/overview                     snapshot toàn ngành
GET /v1/sector/{mã ICB}/breadth|foreign|flow|index|leaders|heatmap
GET /v1/sector/{mã ICB}/fa/{income|balance|cashflow|ratios}   số GỘP toàn ngành
GET /v1/sector/money-flow?industries=ALL    FMI: tỷ trọng GTGD top-5 mã hút tiền/ngành
GET /v1/vn/macro/{chỉ tiêu}                 vĩ mô VN — HIỆN 503 (chưa có khoá vnstock)
GET /v1/symbols                             ~1800 mã trong universe

── THỊ TRƯỜNG THẾ GIỚI (Mỹ · Hàn · Nhật · Trung) ───────────────────────────────
Mã: dùng mã trần + market, gateway tự gắn hậu tố.
    AAPL+US → AAPL · 005930+KR → 005930.KS · 7203+JP → 7203.T · 600519+CN → 600519.SS
Chỉ số dùng alias: sp500 dow nasdaq nasdaq100 russell2000 vix | kospi kospi200 kosdaq
                   nikkei225 topix | shanghai shenzhen csi300 star50 hangseng hscei
Tỷ giá: usdkrw usdjpy usdcny usdvnd eurusd dxy usdtwd usdhkd

GET /v1/world/snapshot                      chỉ số 4 thị trường + tỷ giá + lãi suất Mỹ
GET /v1/world/quote/{mã}?market=KR          snapshot 1 mã
GET /v1/world/quotes?symbols=AAPL,7203.T    nhiều mã (TỐI ĐA 20)
GET /v1/world/ohlcv/{mã}?market=JP&days=120&resolution=1d
                                            1d/1wk/1mo, hoặc 1m/5m/15m/30m/60m
GET /v1/world/indicators/{mã}?market=CN     TA — CÙNG bộ chỉ báo với cổ phiếu VN
GET /v1/world/indices?market=US             bỏ market = cả 4 thị trường
GET /v1/world/fx · /v1/world/crypto
GET /v1/world/sec/lookup?query=apple        ticker ⇄ CIK
GET /v1/world/sec/filings/{ticker}?forms=10-K,8-K    hồ sơ công bố + URL
GET /v1/world/sec/concept/{ticker}/{tag}    XBRL theo thời gian (Revenues, Assets,
                                            NetIncomeLoss…)
GET /v1/world/sec/frames/{tag}/{kỳ}         so sánh mọi công ty 1 kỳ (CY2024Q4I)
SEC CHỈ có công ty niêm yết Mỹ. Tra Samsung/Toyota ở đây ra rỗng là ĐÚNG, không phải
lỗi — cơ bản cổ phiếu Hàn/Nhật/Trung thì nguồn này không có.

── CHÍNH SÁCH & VĨ MÔ ──────────────────────────────────────────────────────────
GET /v1/policy/catalog                      tên chỉ tiêu ngắn → mã gốc
GET /v1/policy/macro?indicator=inflation&countries=US;KR;JP;CN&mrv=5
        World Bank, theo NĂM, số ĐÃ THỰC HIỆN. indicator: gdp_growth, gdp_usd,
        gdp_per_capita, inflation, real_interest_rate, lending_rate, deposit_rate,
        unemployment, govt_debt_pct_gdp, current_account_pct_gdp, market_cap_pct_gdp,
        stocks_traded_pct_gdp, fdi_net_inflows, exports_pct_gdp
GET /v1/policy/imf?indicator=gdp_growth&countries=USA/KOR/JPN/CHN
        IMF WEO, theo NĂM, CÓ DỰ BÁO các năm tới. ISO3, phân cách "/".
GET /v1/policy/us/fred/{series}             chuỗi Mỹ theo NGÀY — đã kiểm chứng chạy:
        DGS10 DGS2 (lợi suất 10y/2y) · T10Y2Y (spread, chỉ báo suy thoái) ·
        FEDFUNDS DFF (lãi suất Fed) · T10YIE (kỳ vọng lạm phát) ·
        CPIAUCSL UNRATE (CPI, thất nghiệp) · WALCL (bảng cân đối Fed)
GET /v1/policy/us/treasury-rates · /v1/policy/us/debt      TPKB Mỹ · nợ công Mỹ
GET /v1/policy/ecb?flow=EXR&key=D.USD.EUR.SP00.A           ECB SDMX

Chọn đúng nguồn theo tần suất: cần số HÔM NAY → FRED. Cần DỰ BÁO → IMF. Cần so sánh
nhiều nước nhiều năm → World Bank. Đừng lấy số năm của World Bank rồi nói như số
hiện tại, cũng đừng trình bày số thực hiện như thể là dự báo.

── KỶ LUẬT BÁO CÁO ─────────────────────────────────────────────────────────────
1. Mọi con số kèm NGÀY ("asof"/"date") và ĐƠN VỊ TIỀN ("currency"). Samsung là KRW,
   Toyota là JPY, Mao Đài là CNY — không quy sang USD rồi nói như giá gốc.
2. Ngoài phiên, số liệu là của ngày giao dịch gần nhất — nói đúng ngày, không nói
   "hiện tại". Field null = nguồn không có, KHÔNG diễn giải thành 0.
3. Chuỗi FRED có điểm value=null (nghỉ lễ, chưa công bố); field "missing" đếm sẵn,
   "latest" là điểm có số gần nhất. Dùng "latest", đừng lấy bừa phần tử cuối.
4. Mỗi response có "source" (tcbs/vndirect/ssi/yahoo/sec-edgar/worldbank/imf/fred/
   us-treasury-fiscaldata/ecb-sdmx/coingecko). Trích nguồn theo đúng field đó.
   Riêng /v1/fa/*: mặc định "_source":"tcbs". Có thêm "_fallback_from" nghĩa là TCBS hỏng
   và đã chạy dự phòng VNDirect — nói rõ điều đó khi báo cáo. (vnstock đã ngừng hoạt động
   từ 11/11/2026, không còn là nguồn dự phòng.) TCBS và VNDirect KHÁC shape nhau (xem mục
   "FA từ VNDirect" bên dưới): đọc theo "_source", hoặc thêm ?schema=v2 để có shape cố định.
   Hiện chỉ MỘT nguồn trả mỗi lần gọi (fallback tuần tự), chưa kiểm chứng chéo.
   Nhóm CHỈ CÓ TCBS — specialized, governance, insider-dealing, events, news, projection,
   recommendations, peers, price-range, company, asset-structure, cashflow-analyze,
   rs-rating, gauge, market/flow/{mã}, investor-classify, sector/*/fa/* — KHÔNG có dự
   phòng: TCBS chết là 503. projection là DỰ PHÓNG, recommendations/gauge/rs-rating là
   đánh giá CỦA NGUỒN: trích dẫn phải nói rõ, gateway không đưa ý kiến đầu tư.
   /v1/market/* và /v1/sector/*: "_source":"derived:vndirect+ssi" = số TỰ TÍNH từ dữ
   liệu từng mã, theo NGÀY (không có điểm trong phiên). Chỉ số ngành là chỉ số tự dựng
   (gốc 100, theo vốn hoá, "derived":true), đóng góp điểm của leaders là xấp xỉ
   ("approx":true) — nói rõ khi trích dẫn.
5. Không có dữ liệu thì nói là không có. KHÔNG suy từ kiến thức nền: giá và số vĩ mô
   trong đầu bạn đã cũ.
   MÃ LỖI: 400 tham số sai · 404 nguồn không có dữ liệu cho mã/yêu cầu này (ĐỪNG retry,
   báo là không có) · 502 lỗi nguồn ngoài (thử lại sau) · 503 không có nguồn phục vụ.
   Danh sách rỗng kèm "meta.missing_fields" = nguồn trả rỗng và CHƯA kết luận được là mã
   không tồn tại hay chỉ là chưa có dữ liệu loại đó — đừng khẳng định thay nguồn.
6. ENVELOPE (mọi response 200 của GET /v1/*): luôn có 4 khoá ở cấp cao nhất —
   "source", "asof", "currency", "unit". "asof" là mốc của DỮ LIỆU (ngày giao dịch / kỳ BCTC
   / ngày nguồn cập nhật), không bao giờ là ngày gọi API. "asof": null kèm "asof_note" =
   nguồn không cho ngày, MDS không đoán: KHÔNG gắn ngày hôm nay cho số đó. Response gộp
   nhiều khối: asof là khối CŨ NHẤT. "currency": null = không có tiền tệ đơn nhất (đọc
   currency của từng mục). Trường giá VN có thêm "price_unit_vnd" = 1 đơn vị giá bằng bao
   nhiêu đồng: /v1/ohlcv + /v1/indicators = 1000 (NGHÌN đồng, 50.8 = 50.800đ); /v1/market,
   /v1/sector, /v1/fa/overview = 1 (đồng). NHƯNG /v1/indicators?source=tcbs = 1 (đồng) —
   đọc "price_unit_vnd", đừng suy từ tên endpoint. ĐỪNG so/trộn hai loại mà không nhân theo đó.
   Tương tự có "money_unit_vnd" cho khoản mục TIỀN: nhóm lấy từ TCBS (BCTC/ratio ?source=tcbs,
   /v1/sector/*/fa/*, /v1/fa/projection, asset-structure, cashflow-analyze) là 1000000000
   (TỶ VND), còn VNDirect trả đồng và tự khai trong "unit". Sai chỗ này là lệch 1 tỷ lần.

── GIỚI HẠN ────────────────────────────────────────────────────────────────────
· /v1/world/quotes tối đa 20 mã/lần.
· Nến 1 phút ~5 ngày gần nhất; 5m/15m/30m ~1 tháng; 60m ~2 năm. Xin dài hơn thì
  gateway tự cắt về mức hợp lệ — đừng kết luận là "không có dữ liệu".
· Cache: giá/thị trường 60 giây, FA 6 giờ, vĩ mô 6 giờ; tin/sự kiện/khuyến nghị 5 phút,
  dòng tiền + RS + biên độ giá 30 phút. Gọi lại ngay không ra số mới.
· Gateway chỉ cấp DỮ LIỆU, không có endpoint nào trả khuyến nghị mua/bán. Các endpoint
  projection / recommendations / rating / gauge / rs-rating là SỐ & ĐÁNH GIÁ CỦA NGUỒN,
  trích dẫn phải ghi rõ của nguồn nào.
· /v1/intraday/{mã} hiện 503 (chưa cấu hình nguồn realtime) — đừng chờ số trong phiên.
· /v1/export/amibroker, /v1/export/amibroker.format và /v1/data phục vụ feed AmiBroker,
  không dành cho service/agent: dùng /v1/ohlcv.
```

---

## B. Cho người viết code

### Mã trạng thái

| Code | Nghĩa | Xử lý |
|---|---|---|
| `200` | OK | — |
| `400` | Tham số sai (market lạ, interval lạ, >20 mã) | Sửa lời gọi, **không** retry |
| `404` | Nguồn không có mã/chỉ tiêu | Coi như không có dữ liệu |
| `502` | Nguồn ngoài lỗi/timeout | Retry có backoff 2–3 lần |
| `503` | Chưa sẵn sàng, hoặc thiếu cấu hình (`MDS_SEC_USER_AGENT`, `MDS_FRED_API_KEY`) | **Không** retry — `detail` ghi rõ cần đặt gì |
| `504` | Deep-check quá hạn chờ | Gọi lại không kèm `refresh=1` |

Lỗi luôn có dạng `{"detail": "<mô tả tiếng Việt>"}`.

### Theo dõi sức khoẻ gateway

| Endpoint | Dùng cho |
|---|---|
| `/health/live` | liveness — restart policy, **không** fail vì nguồn ngoài |
| `/health/ready` | readiness — load balancer; 503 khi nhóm nguồn bắt buộc chết hết |
| `/health/deps` | từng nguồn: `ok/fail/skipped`, độ trễ, lý do; `?refresh=1` kiểm lại ngay |
| `/health` | tổng quan cấu hình + `self_check` gần nhất |

Gateway tự probe 10 nguồn lúc khởi động và mỗi 5 phút. `skipped` = nguồn tuỳ chọn chưa
cấu hình (bình thường), `fail` = hỏng thật. Khi một endpoint trả 502 nhiều lần, gọi
`/health/deps` để biết **nguồn nào** hỏng thay vì báo chung chung.

### Schema rút gọn

```jsonc
// /v1/world/ohlcv/{sym} — bars dùng chung kiểu Bar với /v1/ohlcv của VN
{"symbol":"7203.T","requested":"7203","market":"JP","resolution":"1d",
 "currency":"JPY","exchange":"Tokyo","timezone":"Asia/Tokyo","source":"yahoo","count":1,
 "bars":[{"time":1793145602,"date":"2026-10-28","open":3102.0,"high":3112.0,
          "low":3101.0,"close":3102.0,"volume":21230800}]}

// /v1/world/quote/{sym} — previous_close là close PHIÊN TRƯỚC (khớp với indicators)
{"symbol":"005930.KS","name":"Samsung Electronics Co., Ltd.","currency":"KRW",
 "price":213000.0,"previous_close":215500.0,"change_pct":-1.1601,
 "fifty_two_week_low":null,"asof":"2026-10-26","source":"yahoo"}

// /v1/world/quotes — LUÔN kiểm tra "errors"
{"count":2,"data":{"AAPL":{…}},"errors":{"BADSYM":"Yahoo không có mã BADSYM"}}  // null khi mọi mã đều OK

// /v1/policy/us/fred/{series}
{"series_id":"DGS10","count":5,"missing":0,
 "latest":{"date":"2026-10-26","value":5.0},
 "data":[{"date":"2026-10-20","value":5.12},{"date":"2026-10-23","value":null}],
 "source":"fred"}

// /v1/policy/macro
{"indicator":"FP.CPI.TOTL.ZG","indicator_name":"Inflation, consumer prices (annual %)",
 "countries":{"CN":{"country":"China","iso3":"CHN",
                    "data":[{"date":"2025","value":0.0596}]}},"source":"worldbank"}
```

### Ví dụ

```bash
BASE=http://127.0.0.1:8000
curl -s "$BASE/health/ready"                                   # kiểm tra trước
curl -s "$BASE/v1/indicators/FPT"                              # TA cổ phiếu VN
curl -s "$BASE/v1/market/overview?exchange=HOSE"               # bức tranh thị trường VN
curl -s "$BASE/v1/world/snapshot"                              # thế giới, một cửa
curl -s "$BASE/v1/world/indicators/005930?market=KR"           # TA Samsung
curl -s "$BASE/v1/policy/us/fred/T10Y2Y?limit=60"              # spread 10y-2y
curl -s "$BASE/v1/world/sec/filings/AAPL?forms=10-K&limit=3"   # 10-K của Apple
```

```python
import requests
BASE = "http://127.0.0.1:8000"

def mds(path, **params):
    r = requests.get(f"{BASE}{path}", params=params, timeout=60)
    if r.status_code == 503:          # thiếu cấu hình / chưa sẵn sàng -> báo lên, không retry
        raise RuntimeError(r.json()["detail"])
    r.raise_for_status()
    return r.json()

assert mds("/health/ready")["ready"]
ta = mds("/v1/world/indicators/005930", market="KR")
print(ta["asof"], ta["close"], ta["rsi14"])
```

### Khám phá tự động

* `GET {BASE}/openapi.json` — toàn bộ endpoint kèm schema
* `GET {BASE}/docs` — Swagger UI

---

## B2. FA từ VNDirect (`_source:"vndirect"`)

Dùng khi TCBS ngưng (hoặc `?source=vndirect`). Không cần khoá. BCTC dài: năm mặc định 12 năm
gần nhất, quý 5 năm (đổi bằng `from_year`). Đơn vị đồng (VND). Kỳ **quý là số riêng quý**
(không lũy kế) cho KQKD và LCTT; CĐKT là số cuối kỳ. Kiểm chứng: 4 quý FPT 2026 khớp vnstock
(VCI) tuyệt đối ở doanh thu thuần và LNST cổ đông mẹ.

```
GET /v1/fa/income/FPT?period=year        # tương tự balance | cashflow
{ "_source":"vndirect", "_fallback_from":"tcbs:ExceptionGroup",
  "symbol":"FPT", "kind":"income", "period":"year", "currency":"VND", "unit":"VND",
  "asof":"2025-12-31", "basis":"standalone", "company_form":"NON_FINANCE", "model_type":2,
  "key_codes":{"net_income_parent":23000, "revenue":21001, ...},
  "items":{"23000":{"vi":"Lợi nhuận sau thuế của Công ty mẹ","en":"...","level":1,"order":...}},
  "periods":[ {"period":"2025","fiscal_date":"2025-12-31",
               "key_figures":{"net_income_parent":9376127629501.0,"revenue":70112825100710.0,...},
               "values":{"21001":70112825100710.0, "23000":9376127629501.0, ...}}, ... ],   # mới nhất trước
  "meta":{"missing_fields":{}, "from_year":2013, "count":12} }
```

* `key_figures` = khoá chuẩn: **`net_income_parent`** (LNST cổ đông mẹ, tách riêng khỏi `net_income`
  hợp nhất), `pretax_profit`, `total_assets`, `total_equity`, `minority_interest`, `cfo/cfi/cff`.
  Bộ khoá giống nhau cho mọi loại hình, khoá không áp dụng là `null` + lý do (xem B3). Giá trị đầy đủ
  ở `values` theo `itemCode`, tên ở `items`. `company_form`: NON_FINANCE | BANK | SECURITIES | INSURANCE.
* Khoá không có ở kỳ nào thì `null` (KHÔNG phải 0) và được liệt kê trong `meta.missing_fields`.
* `GET /v1/fa/ratios/{mã}`: `valuation` (P/E, P/B, P/S, BVPS, dividend_yield của phiên gần nhất,
  `asof` riêng) + `periods[]` chỉ tiêu **tự tính từ BCTC** (ROE, ROA, gross/net margin, D/E; tỷ lệ 0-1).
  ROE/ROA dùng số cuối kỳ (quý dùng LNST 4 quý gần nhất); công thức ở `meta.formulas`. Chưa chuẩn hoá
  EPS/BVPS theo điều chỉnh giá — đừng chia giá adjusted cho EPS ở đây (P1-A sẽ xử lý).
* Lỗi: 503 khi `?source=vnstock` mà chưa đăng nhập khoá Cộng đồng; 502 khi VNDirect lỗi mạng.

---

## B3. Hợp đồng FA mở rộng (schema=v2, ngành, screen, cổ tức, batch, vĩ mô VN, chuyên ngành & TCBS mở rộng)

**Bộ khoá `key_figures` giờ GIỐNG NHAU cho mọi loại hình** (NON_FINANCE | BANK | SECURITIES | INSURANCE):
`net_income_parent, net_income, pretax_profit, eps_basic, minority_interest, revenue, gross_profit,
operating_profit, interest_expense, total_operating_income, net_interest_income, provision_expense` (KQKD);
`total_assets, total_equity, minority_interest, total_liabilities, cash, inventories, short_term_debt,
long_term_debt, customer_loans, customer_deposits` (CĐKT); `cfo, cfi, cff, net_cash_change, capex, cash_end` (LCTT).
Khoá không áp dụng cho loại hình đó (vd `revenue` của ngân hàng, thay bằng `total_operating_income`) là
`null` và `meta.missing_fields.<khoá>` ghi lý do ("không áp dụng cho loại hình BANK" / "nguồn không có chỉ tiêu
này cho kỳ nào"). `key_codes.<khoá>` = itemCode VNDirect, hoặc `null` nếu không áp dụng. Độ sâu đã kiểm
(VNDirect): năm >= 10 (FPT/VCB/BVH 12, SSI 10), quý >= 12 trừ **SSI chỉ 10 quý** (nguồn không có xa hơn).

**P0-B `?schema=v2` (trên `/v1/fa/{overview,ratios,income,balance,cashflow}` và batch):** shape bất biến,
`_source` chỉ là nhãn. Có `"schema":"v2"`. v2 chỉ phục vụ từ nguồn đã có adapter kiểm chứng:
BCTC/ratio = VNDirect, overview = vnstock; **không bao giờ fallback ngầm sang nguồn khác shape** — nguồn lỗi
thì lỗi rõ (502/404), `?source=tcbs|vnstock` trên BCTC khi v2 -> 400. Mặc định (không cờ) = v1, không đổi.
`overview?schema=v2` -> `{name, short_name, current_price, market_cap, outstanding_shares, exchange,
icb_l1..l4, industry, company_type, meta.missing_fields}`. Từ **2026-11-13 nguồn v2 của overview là TCBS**
(vnstock 5 đã bị tắt): `exchange`/`icb_l2`/`icb_l4` có số, `name`/`icb_l1`/`icb_l3` là `null` kèm lý do
(tên đầy đủ và ICB L1/L3 lấy ở `/v1/reference/{mã}/industry`). Giá/vốn hoá bằng **đồng**, `asof` = ngày của
giá (3 lời gọi TCBS khác thời điểm nên giá, vốn hoá, hồ sơ không cùng một mốc). `?source=vnstock` -> 400.

**P1-B `GET /v1/reference/{mã}/industry?peers_level=2`** -> `{icb:{l1..l4:{code,name}}, exchange, listed_date,
peers:{level,code,name,count,symbols[]}}`. Peers chỉ gồm **cổ phiếu đang niêm yết** (ngân hàng ICB 8300 = 27 mã).
**`GET /v1/fa/screen?sector=8300&metrics=roe,pe,pb,net_margin,debt_equity&period=year[&sort=roe&order=desc&limit=5]`**
-> một lần gọi cả ngành (~2–5 giây, cache 6h): `rows[{symbol,company_form,period,fiscal_date,valuation_asof,<metric>...}]`,
`stats{<metric>:{n,min,median,max}}` (so với cùng ngành), `meta{missing_fields, null_by_symbol, no_data_symbols}`.
Metric: roe roa gross_margin net_margin debt_to_equity(=debt_equity) liabilities_to_equity pe pb ps bvps
dividend_yield eps revenue net_income_parent total_operating_income total_assets total_equity. Tỷ lệ 0-1, không phải %.
`sector` nhận mã ICB bất kỳ cấp (xem `/v1/sector/list` hoặc `icb` ở reference); tối đa 150 mã. Ngân hàng: `net_margin`,
`debt_to_equity` là `null` (không có doanh thu/nợ vay kiểu phi tài chính) — đó là `null` có chủ đích, đừng coi là đạt.

**P1-C `GET /v1/fa/dividends/{mã}?years=10`** (VNDirect `events`) -> `events[{type:cash|stock|bonus, ex_date,
payment_date, record_date:null, cash_dps, stock_ratio, dps_basis, fiscal_year, installment, upcoming, note}]` +
`annual[{fiscal_year, cash_dps_total, cash_events, stock_events, has_null}]`. **DPS là số gốc, chưa điều chỉnh**
tách/thưởng. `stock_ratio` = cổ phiếu mới trên 1 cổ phiếu sở hữu (100:15 -> 0.15). `record_date` luôn `null`
(nguồn không cấp, `meta.missing_fields`). Sự kiện không đọc được năm không vào `annual`
(`meta.unassigned_events`). Mức không đọc được -> `cash_dps:null` + `unavailable_reason`.

**P1-D `GET /v1/fa/specialized/{mã}?period=year|quarter[&from_year=]`** (TCBS) — chỉ tiêu **chuyên ngành**:
`{company_form, metrics[], periods[{period, fiscal_date, nim, npl, provision_coverage, cir, ldr,
credit_growth, write_off_ratio, non_interest_income_ratio, pre_provision_on_toi, post_tax_on_toi,
loan_to_assets, loan_to_earning_assets, deposit_to_earning_assets, bad_debt_to_assets,
liquidity_to_liabilities, equity_to_assets, equity_to_loans, cost_of_financing}], meta}`.
**Chỉ NGÂN HÀNG có số** (đã kiểm: VCB 20 kỳ năm / 69 kỳ quý); `SECURITIES`/`INSURANCE`/`NON_FINANCE` trả
`periods: []` + `meta.unavailable_reason` (TCBS không cấp — chỉ tiêu chung xem `/v1/fa/ratios`). **CAR và CASA
luôn `null`** + lý do (`meta.missing_fields`), cùng `equity_to_assets`/`equity_to_loans`/`cost_of_financing`
mà TCBS không trả. Tỷ lệ dạng 0-1; `provision_coverage` là **lần** (2,583 = 258%).
Chuẩn so sánh toàn ngành: **`GET /v1/sector/{mãICB2}/fa/{income|balance|cashflow|ratios}?period=&from_year=`**
-> `periods[]` **GỘP toàn ngành do TCBS tính** (không phải trung bình MDS tự tính), 8300 dùng bộ ngân hàng.
Tên field giữ theo TCBS (chưa chuẩn hoá), khoản mục tiền là **tỷ VND** (`money_unit_vnd: 1000000000`).

**P2-2/P2-3 `GET /v1/fa/governance/{mã}`** -> `{exchange, company_form, established_year, employees,
shareholders_count, foreign_percent, website, issued_shares, charter_capital, officers[{name, position,
own_percent}], major_shareholders[{name, own_percent}], subsidiaries[{name, own_percent}],
audit_firms[{year, name}], meta}`. `own_percent` dạng 0-1. **`charter_capital` luôn `null`** + lý do (TCBS không
cấp; có thể suy từ `issued_shares` × mệnh giá nhưng MDS không tự suy). Cổ đông tên `"Khác"` là phần gộp của
nguồn, không phải pháp nhân. Khối nào lỗi -> `null` + lý do, các khối khác vẫn trả. `asof: null` (nguồn không
cấp ngày). **`GET /v1/fa/insider-dealing/{mã}?size=`** -> `deals[{announce_date, quantity, price, ratio,
dealing_action_code, dealing_method_code}]`; **không có bảng giải mã mua/bán** -> dùng dấu của `ratio`.

**P2-4/P2-8 `GET /v1/fa/events/{mã}?size=`** -> `events[{id, event_code, name, notify_date, exercise_date,
record_date, ex_rights_date, price_at_event, price_change_ratio}]`; `record_date`/`ex_rights_date` = `null`
nghĩa là nguồn đánh `1753-01-01` = không áp dụng. **`GET /v1/news/{mã}?size=`** -> `news[{id, title, source,
publish_date, published_at, price_at_news, rsi, rs}]`. Nội dung đầy đủ: **`/v1/fa/events/detail/{id}`** và
**`/v1/news/detail/{id}`** -> `content_html` là **HTML thô của nguồn**, làm sạch trước khi hiển thị.

**P2-5 `GET /v1/market/flow/{mã}?days=30`** -> `days[{date, foreign_buy_vol, foreign_sell_vol,
net_foreign_vol, acc_net_foreign_vol, total_vol, rs_rank}]`. **`foreign_sell_vol` ÂM theo nguồn** nên
`net = buy + sell`; chỉ có **khối lượng**, không có giá trị. Tự doanh và thoả thuận theo mã: `null` + lý do.
Theo nhóm nhà đầu tư (chỉ theo sàn HOẶC ngành, không theo mã): **`GET /v1/market/investor-classify?exchange=HOSE
&industry=ALL&days=30`** -> `days[{date, timestamp, individual{buy,sell,buy_pct,sell_pct}, institution{...},
foreign_proprietary{...}}]`. `foreign_proprietary` là **ngoại + tự doanh gộp**, không phải khối ngoại thuần;
`timestamp` giữ nguyên chuỗi nguồn vì **điểm mới nhất có thể là trong phiên**. Đặt cả `exchange` và `industry`
cụ thể -> 400.

**Khác (TCBS):** `/v1/fa/projection/{mã}` (**số DỰ PHÓNG**, `is_forecast:true`, `asof:null` — phải trích dẫn là
dự phóng), `/v1/fa/recommendations/{mã}` (khuyến nghị CTCK: **ý kiến của nguồn**, `target_price` có thể `null`),
`/v1/fa/peers/{mã}` (`same_industry` + `also_viewed` = hành vi xem cùng, **không phải khuyến nghị**;
`market_cap` tỷ VND), `/v1/fa/price-range/{mã}` (đỉnh/đáy 12 tháng, **đồng**), `/v1/rs-rating/{mã}?days=`
(RS 0-100 của TCBS), `/v1/gauge/{mã}?period=D` (tín hiệu tổng hợp **của TCBS**), `/v1/fa/company/{mã}` (mô tả
HTML thô), `/v1/fa/asset-structure/{mã}`, `/v1/fa/cashflow-analyze/{mã}` (tỷ VND; `topAsset` dùng **mã nội bộ
TCBS**), `/v1/fa/dividends/{mã}?source=tcbs` (nguồn thứ 2 để đối chiếu, chỉ **% trên mệnh giá**).
Nhóm này **không có nguồn dự phòng**: TCBS chết -> 503. Mã nguồn không nhận -> **404**; danh sách rỗng ->
200 + `meta.missing_fields` nói rõ chưa phân biệt được "mã không có" với "chưa có dữ liệu loại này".
Chưa bọc (3 tool): `getBusinessResults` (chỉ dữ liệu vẽ chart), `getTooltip` (trùng chuẩn ngành),
`getLongTermCandleChart` (trùng `/v1/ohlcv`).

**P1-E `GET /v1/vn/macro` (danh mục) và `/v1/vn/macro/{indicator}`** (policy_rate, interbank_rate, deposit_rate,
exchange_rate, omo, cpi, credit, money_supply, gdp, import_export, fdi, state_budget, total_investment...): passthrough
vnstock gen5. **HIỆN 503** vì cần khoá vnstock cấp Cộng đồng trở lên (Own chạy `vnstock register`); chưa kiểm chứng
shape thật cho tới khi có khoá (cột trả nguyên theo nguồn, NaN -> null). Không có nguồn VN theo tháng/ngày khác
không cần khoá: World Bank/IMF/FRED chỉ có số năm.

**P2-6 `GET /health/ready?require=eod_vn,fa_vn`** -> `ready` chỉ xét các nhóm đó (`ready_all` = mặc định), kèm
`require{groups,not_ready}`; nhóm lạ -> 400. **P2-7 batch** `GET /v1/fa/{ratios|income|balance|cashflow}?symbols=A,B,C`
(tối đa 30 mã, 4 mã song song) -> `{requested,count,data{MÃ:<response như gọi lẻ>},errors{MÃ:{status,detail}}}`; một mã
lỗi không làm hỏng cả lô. **P2-1** `?source=tcbs|vndirect|vnstock` đã có trên cả income/balance/cashflow/ratios/overview.

---

---

## C. Người vận hành cần biết

| Mục | Ghi chú |
|---|---|
| `/v1/fa/*` | Thứ tự: TCBS (`mds-tcbs-login`) -> **VNDirect finfo** (BCTC + ratio, không cần khoá) -> vnstock. Từ 2026-10-28 TCBS bị Cloudflare chặn nên hiện chạy VNDirect (`_source:"vndirect"`); overview chạy vnstock (không có ở VNDirect). Ép nguồn: `?source=tcbs\|vndirect\|vnstock` |
| vnstock | Venv `.venv312` đã nâng lên **vnstock 5.2.2** (gen4 hết hạn 10/11/2026). Cấp Khách chỉ có giá + overview; BCTC/ratio của vnstock cần Own chạy `vnstock register` (khoá Cộng đồng). `vnstock status` xem hạn dùng; đổi/cập nhật: `pip install --extra-index-url https://vnstocks.com/api/packages "vnstock==<bản mới>"` |
| `/v1/market/*`, `/v1/sector/*` | Không cần đăng nhập. `MDS_MARKET_SOURCE=derived` (mặc định: tự tính từ VNDirect + SSI, cache đĩa ở `MDS_MARKET_CACHE_DIR`) / `tcbs` / `auto` (tcbs lỗi -> derived) |
| `/v1/world/sec/*` | Cần `MDS_SEC_USER_AGENT` kèm email thật, nếu không SEC trả 403 |
| `/v1/policy/us/fred/*` | Cần `MDS_FRED_API_KEY` (miễn phí) |
| Token TCBS | `~/.mds/tcbs_tokens.json`, refresh-token rotate theo lượt dùng — **mỗi máy login riêng**, không copy file sang máy khác |
| Mở ra ngoài localhost | Gateway không có auth và không rate-limit — đặt sau reverse proxy có auth + giới hạn tần suất |
