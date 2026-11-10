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
GET /v1/world/markets    bảng mã 4 thị trường thế giới + alias chỉ số (đọc 1 lần)

── CHỨNG KHOÁN VIỆT NAM ────────────────────────────────────────────────────────
GET /v1/ohlcv/{mã}?days=400                 giá EOD
GET /v1/indicators/{mã}?days=400            TA đủ bộ: ma/ema 10-200, rsi14, macd,
                                            bollinger, atr14, adx14, stoch
GET /v1/fa/overview/{mã}                    hồ sơ DN + rating
GET /v1/fa/ratios/{mã}?period=year|quarter  P/E, P/B, ROE, ROA, EPS…
GET /v1/fa/income|balance|cashflow/{mã}     BCTC (tự nhận ngân hàng/phi ngân hàng)
GET /v1/fa/rating/{mã}                      điểm đánh giá đa chiều
GET /v1/market/overview?exchange=HOSE       độ rộng + ngoại ròng + dòng tiền + dẫn dắt
GET /v1/market/breadth|foreign|flow|index|leaders|heatmap?exchange=HOSE&days=30
GET /v1/sector/list                         19 ngành ICB L2 (lấy mã ngành ở đây)
GET /v1/sector/overview                     snapshot toàn ngành
GET /v1/sector/{mã ICB}/breadth|foreign|flow|index|leaders|heatmap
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
4. Mỗi response có "source" (tcbs/vnstock/vndirect/ssi/yahoo/sec-edgar/worldbank/
   imf/fred/us-treasury-fiscaldata/ecb-sdmx). Trích nguồn theo đúng field đó.
   Riêng /v1/fa/*: "_source":"vndirect" hoặc "vnstock" kèm "_fallback_from" nghĩa là TCBS
   hỏng và đã chạy dự phòng — nói rõ điều đó khi báo cáo. Hai nguồn này KHÁC shape nhau
   (xem mục "FA từ VNDirect" bên dưới); đọc theo "_source", chưa phải shape thống nhất (P0-B).
   Hiện chỉ MỘT nguồn trả mỗi lần gọi (fallback tuần tự), chưa kiểm chứng chéo.
   /v1/market/* và /v1/sector/*: "_source":"derived:vndirect+ssi" = số TỰ TÍNH từ dữ
   liệu từng mã, theo NGÀY (không có điểm trong phiên). Chỉ số ngành là chỉ số tự dựng
   (gốc 100, theo vốn hoá, "derived":true), đóng góp điểm của leaders là xấp xỉ
   ("approx":true) — nói rõ khi trích dẫn.
5. Không có dữ liệu thì nói là không có. KHÔNG suy từ kiến thức nền: giá và số vĩ mô
   trong đầu bạn đã cũ.
6. ENVELOPE (mọi response 200 của GET /v1/*): luôn có 4 khoá ở cấp cao nhất —
   "source", "asof", "currency", "unit". "asof" là mốc của DỮ LIỆU (ngày giao dịch / kỳ BCTC
   / ngày nguồn cập nhật), không bao giờ là ngày gọi API. "asof": null kèm "asof_note" =
   nguồn không cho ngày, MDS không đoán: KHÔNG gắn ngày hôm nay cho số đó. Response gộp
   nhiều khối: asof là khối CŨ NHẤT. "currency": null = không có tiền tệ đơn nhất (đọc
   currency của từng mục). Trường giá VN có thêm "price_unit_vnd" = 1 đơn vị giá bằng bao
   nhiêu đồng: /v1/ohlcv + /v1/indicators = 1000 (NGHÌN đồng, 50.8 = 50.800đ); /v1/market,
   /v1/sector, /v1/fa/overview = 1 (đồng). ĐỪNG so/trộn hai loại mà không nhân theo đó.

── GIỚI HẠN ────────────────────────────────────────────────────────────────────
· /v1/world/quotes tối đa 20 mã/lần.
· Nến 1 phút ~5 ngày gần nhất; 5m/15m/30m ~1 tháng; 60m ~2 năm. Xin dài hơn thì
  gateway tự cắt về mức hợp lệ — đừng kết luận là "không có dữ liệu".
· Cache: giá/thị trường 60 giây, FA 6 giờ, vĩ mô 6 giờ. Gọi lại ngay không ra số mới.
· Gateway chỉ cấp DỮ LIỆU, không có endpoint nào trả khuyến nghị mua/bán.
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
  Doanh nghiệp phi tài chính có thêm `revenue, gross_profit, operating_profit, eps_basic,
  interest_expense, total_liabilities, cash, inventories, short_term_debt, long_term_debt, capex`.
  Ngân hàng / chứng khoán / bảo hiểm chỉ có khoá chung (không có `revenue`…): giá trị lấy ở `values`
  theo `itemCode`, tên ở `items`. `company_form`: NON_FINANCE | BANK | SECURITIES | INSURANCE.
* Khoá không có ở kỳ nào thì `null` (KHÔNG phải 0) và được liệt kê trong `meta.missing_fields`.
* `GET /v1/fa/ratios/{mã}`: `valuation` (P/E, P/B, P/S, BVPS, dividend_yield của phiên gần nhất,
  `asof` riêng) + `periods[]` chỉ tiêu **tự tính từ BCTC** (ROE, ROA, gross/net margin, D/E; tỷ lệ 0-1).
  ROE/ROA dùng số cuối kỳ (quý dùng LNST 4 quý gần nhất); công thức ở `meta.formulas`. Chưa chuẩn hoá
  EPS/BVPS theo điều chỉnh giá — đừng chia giá adjusted cho EPS ở đây (P1-A sẽ xử lý).
* Lỗi: 503 khi `?source=vnstock` mà chưa đăng nhập khoá Cộng đồng; 502 khi VNDirect lỗi mạng.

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
