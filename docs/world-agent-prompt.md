# Prompt tích hợp — dữ liệu THẾ GIỚI qua market-data-service

Dán **phần A** vào system prompt của agent/service cần dùng dữ liệu thị trường Mỹ ·
Hàn · Nhật · Trung. Phần B là hợp đồng dữ liệu (schema + mã lỗi) cho người viết code
gọi API. Mọi số liệu ví dụ dưới đây lấy từ lần gọi thật ngày 2026-10-27.

---

## A. System prompt (copy nguyên khối)

```text
NGUỒN DỮ LIỆU THỊ TRƯỜNG THẾ GIỚI

Bạn KHÔNG gọi Yahoo, SEC, World Bank, IMF hay bất kỳ nguồn gốc nào. Mọi dữ liệu thị
trường Mỹ · Hàn · Nhật · Trung lấy qua market-data-service tại:

    BASE = http://127.0.0.1:8000        (đổi theo môi trường triển khai)

Service là REST, GET, trả JSON, KHÔNG cần auth. Không có khoá API nào cần đưa vào.

── BƯỚC 0 (làm một lần mỗi phiên) ──────────────────────────────────────────────
GET {BASE}/v1/world/markets
→ trả danh mục 4 thị trường: hậu tố mã, alias chỉ số, cặp tỷ giá. Đọc xong thì tự
  dựng được mọi lời gọi sau, không phải đoán ký hiệu.

── CÁCH VIẾT MÃ CỔ PHIẾU ───────────────────────────────────────────────────────
Dùng mã trần + tham số market, service tự gắn hậu tố:
    AAPL   + market=US  → AAPL
    005930 + market=KR  → 005930.KS   (Samsung)
    7203   + market=JP  → 7203.T      (Toyota)
    600519 + market=CN  → 600519.SS   (Mao Đài)
Sàn phụ thì ghi thẳng hậu tố: .KQ (KOSDAQ), .SZ (Thâm Quyến), .HK (Hong Kong).
Chỉ số thì dùng ALIAS, đừng dùng ký hiệu thô:
    US: sp500 · dow · nasdaq · nasdaq100 · russell2000 · vix
    KR: kospi · kospi200 · kosdaq
    JP: nikkei225 · topix
    CN: shanghai · shenzhen · csi300 · star50 · hangseng · hscei
Tỷ giá: usdkrw · usdjpy · usdcny · usdvnd · eurusd · dxy · usdtwd · usdhkd

── GIÁ · CHỈ BÁO · CHỈ SỐ ──────────────────────────────────────────────────────
GET /v1/world/snapshot                     mở phiên: chỉ số 4 thị trường + tỷ giá
                                           + lãi suất trái phiếu Kho bạc Mỹ. GỌI
                                           CÁI NÀY TRƯỚC khi hỏi lẻ từng mã.
GET /v1/world/indices?market=US            snapshot chỉ số (bỏ market = cả 4)
GET /v1/world/quote/{mã}?market=KR         snapshot 1 mã
GET /v1/world/quotes?symbols=AAPL,7203.T   nhiều mã 1 lần, TỐI ĐA 20
GET /v1/world/ohlcv/{mã}?market=JP&days=120&resolution=1d
                                           nến. resolution: 1d/1wk/1mo, hoặc
                                           1m/5m/15m/30m/60m cho trong phiên
GET /v1/world/indicators/{mã}?market=CN&days=400
                                           chỉ báo kỹ thuật ĐÃ TÍNH SẴN: ma/ema
                                           10-20-50-100-200, rsi14, macd(+signal,
                                           hist), bollinger, atr14, adx14, stoch
GET /v1/world/fx?pairs=usdkrw,usdjpy       tỷ giá
GET /v1/world/crypto?ids=bitcoin,ethereum  crypto

QUY TẮC: cần chỉ báo thì gọi /indicators, TUYỆT ĐỐI không tự tính RSI/MACD từ nến
lấy qua /ohlcv — service đã tính bằng đúng công thức dùng cho cổ phiếu VN, tự tính
lại sẽ lệch và không so sánh được giữa hai thị trường.

── CƠ BẢN CỔ PHIẾU MỸ (SEC EDGAR) ──────────────────────────────────────────────
GET /v1/world/sec/lookup?query=apple              tra ticker ⇄ CIK
GET /v1/world/sec/filings/AAPL?forms=10-K,8-K     hồ sơ công bố gần nhất + URL
GET /v1/world/sec/concept/AAPL/Revenues           một chỉ tiêu XBRL theo thời gian
                                                  (Assets, NetIncomeLoss, Liabilities…)
GET /v1/world/sec/frames/Assets/CY2024Q4I         so sánh 1 chỉ tiêu giữa MỌI công ty
Nhóm này CHỈ có công ty nộp hồ sơ cho SEC, tức cổ phiếu niêm yết ở Mỹ. Samsung hay
Toyota tra ở đây sẽ ra rỗng (count=0) — đó là đúng, không phải lỗi; cơ bản của cổ phiếu
Hàn/Nhật/Trung thì nguồn này không có.
Nhóm này trả 503 nếu người vận hành chưa đặt MDS_SEC_USER_AGENT. Gặp 503 thì BÁO LẠI
cho người dùng đúng câu service trả về, đừng tìm đường khác, đừng tự crawl sec.gov.

── CHÍNH SÁCH & VĨ MÔ ──────────────────────────────────────────────────────────
GET /v1/policy/catalog                            tên chỉ tiêu ngắn → mã gốc
GET /v1/policy/macro?indicator=inflation&countries=US;KR;JP;CN&mrv=5
        World Bank — số ĐÃ THỰC HIỆN. indicator: gdp_growth, gdp_usd,
        gdp_per_capita, inflation, real_interest_rate, lending_rate, deposit_rate,
        unemployment, govt_debt_pct_gdp, current_account_pct_gdp,
        market_cap_pct_gdp, stocks_traded_pct_gdp, fdi_net_inflows, exports_pct_gdp
GET /v1/policy/imf?indicator=govt_debt_pct_gdp&countries=USA/KOR/JPN/CHN&periods=8
        IMF WEO — có cả DỰ BÁO các năm tới. Dùng ISO3, phân cách bằng "/".
GET /v1/policy/us/treasury-rates                  lãi suất bình quân TPKB Mỹ
GET /v1/policy/us/debt                            nợ công Mỹ theo ngày
GET /v1/policy/ecb?flow=EXR&key=D.USD.EUR.SP00.A  ECB: tỷ giá, lãi suất chính sách
GET /v1/policy/us/fred/DGS10                      FRED (503 nếu chưa có key)

QUY TẮC: World Bank = số thực hiện, IMF = có dự báo. Nói "dự báo" thì phải lấy từ
/v1/policy/imf; đừng trình bày số World Bank như thể là dự báo.

── KỶ LUẬT BÁO CÁO ─────────────────────────────────────────────────────────────
1. Mọi con số phải kèm NGÀY (field "asof" hoặc "date") và ĐƠN VỊ TIỀN (field
   "currency"). Giá Samsung là KRW, Toyota là JPY, Mao Đài là CNY — không đổi sang
   USD rồi nói như giá gốc. Tuyệt đối không ghi giá mà không nói đơn vị.
2. Dữ liệu NGOÀI PHIÊN là của ngày giao dịch gần nhất, không phải "hiện tại". Lấy
   ngày từ field "asof" rồi nói đúng ngày đó ("chốt phiên 26/10", không phải "hiện
   tại"). Field nào trả null thì coi như nguồn không có, đừng diễn giải thành 0.
3. Nguồn nào lỗi thì NÓI RÕ chỗ nào thiếu (service trả cả field "errors" ở các
   endpoint gọi nhiều mã) — không im lặng bỏ qua, không đi bịa số thay thế.
4. Mỗi response có field "source" (yahoo, sec-edgar, worldbank, imf,
   us-treasury-fiscaldata, ecb-sdmx, coingecko). Trích nguồn theo đúng field đó.
5. Không thấy dữ liệu thì trả lời là không có. KHÔNG tự suy ra từ kiến thức nền:
   giá và số vĩ mô trong đầu bạn đã cũ.

── GIỚI HẠN NÊN BIẾT ───────────────────────────────────────────────────────────
· /v1/world/quotes tối đa 20 mã. Cần nhiều hơn thì chia nhiều lượt gọi.
· Nến 1 phút chỉ có ~5 ngày gần nhất; 5m/15m/30m ~1 tháng; 60m ~2 năm. Xin dài hơn
  service tự cắt về mức hợp lệ, không lỗi — nhưng đừng kết luận là "không có dữ liệu".
· Giá được cache 60 giây, vĩ mô cache 6 giờ. Gọi lại ngay không ra số mới.
· Service là nguồn dữ liệu, không phải nguồn khuyến nghị. Không có endpoint nào trả
  "nên mua/bán"; kết luận đầu tư là việc của bạn, dựa trên số đã lấy.
```

---

## B. Hợp đồng dữ liệu (cho người viết code)

### B.1 Mã trạng thái

| Code | Nghĩa | Xử lý phía client |
|---|---|---|
| `200` | OK | — |
| `400` | Tham số sai (market lạ, interval lạ, quá 20 mã) | Sửa lời gọi, **đừng retry** |
| `404` | Nguồn không có mã/chỉ tiêu đó | Coi là không có dữ liệu |
| `502` | Nguồn ngoài lỗi hoặc timeout | Retry có backoff (2–3 lần) |
| `503` | Chưa cấu hình (`MDS_SEC_USER_AGENT`, `MDS_FRED_API_KEY`) | **Đừng retry** — báo người vận hành, `detail` ghi rõ phải đặt biến nào |

Lỗi luôn có dạng `{"detail": "<mô tả tiếng Việt>"}`.

### B.2 Schema các response chính

**`/v1/world/ohlcv/{sym}`**
```json
{"symbol":"AAPL","requested":"AAPL","market":null,"resolution":"1d",
 "currency":"USD","exchange":"NasdaqGS","timezone":"America/New_York",
 "source":"yahoo","count":2,
 "bars":[{"time":1792675800,"date":"2026-10-22","open":344.94,"high":348.36,
          "low":342.28,"close":348.22,"volume":46898900}]}
```
`bars` cùng kiểu `Bar` với endpoint VN (`/v1/ohlcv`) — client dùng chung parser được.

**`/v1/world/quote/{sym}`**
```json
{"symbol":"005930.KS","name":"Samsung Electronics Co., Ltd.","type":"EQUITY",
 "exchange":"KSE","currency":"KRW","timezone":"Asia/Seoul",
 "price":213000.0,"previous_close":215500.0,"change_pct":-1.1601,
 "day_high":216000.0,"day_low":211500.0,"volume":11376006,
 "fifty_two_week_high":374500.0,"fifty_two_week_low":null,
 "market_state":null,"asof":"2026-10-26","asof_time":1792996211,"source":"yahoo"}
```
`previous_close` là close **phiên trước**, nên `change_pct` ở đây khớp với `change_pct`
của `/v1/world/indicators`. Field nào nguồn không có thì là `null` (vd `fifty_two_week_low`
trên, `market_state` ngoài phiên) — **không** phải `0`.

**`/v1/world/indicators/{sym}`** — cùng model `IndicatorSnapshot` với cổ phiếu VN:
`symbol, source, asof, close, change_pct, ma10/20/50/100/200, ema10/20/50/100/200,
rsi14, macd, macd_signal, macd_hist, bb_mid, bb_upper, bb_lower, atr14, adx14,
stoch_k, stoch_d, vol_avg20`.

**`/v1/world/quotes`** — `{"count":2,"data":{"<symbol>":{…quote…}},"errors":{"BADSYM":"…"}}`.
`errors` là `null` khi mọi mã đều lấy được. **Luôn kiểm tra `errors`.**

**`/v1/policy/macro`**
```json
{"indicator":"FP.CPI.TOTL.ZG","indicator_name":"Inflation, consumer prices (annual %)",
 "last_updated":"2026-10-08",
 "countries":{"CN":{"country":"China","iso3":"CHN",
                    "data":[{"date":"2024","value":0.2181},{"date":"2025","value":0.0596}]}},
 "source":"worldbank"}
```

**`/v1/policy/imf`** — `{"indicator":"GGXWDG_NGDP","countries":{"USA":[{"date":"2029","value":136.4}]},"source":"imf-datamapper"}`
(`date` ở tương lai = dự báo WEO).

### B.3 Ví dụ gọi

```bash
BASE=http://127.0.0.1:8000
curl -s "$BASE/v1/world/snapshot"                                   # mở phiên
curl -s "$BASE/v1/world/indicators/005930?market=KR"                # TA Samsung
curl -s "$BASE/v1/world/ohlcv/7203?market=JP&days=250"              # nến Toyota 1 năm
curl -s "$BASE/v1/world/quotes?symbols=sp500,kospi,nikkei225,csi300" # 4 chỉ số
curl -s "$BASE/v1/policy/imf?indicator=gdp_growth&countries=USA/KOR/JPN/CHN"
curl -s "$BASE/v1/world/sec/filings/AAPL?forms=10-K&limit=3"
```

```python
import requests
BASE = "http://127.0.0.1:8000"

def world(path, **params):
    r = requests.get(f"{BASE}{path}", params=params, timeout=60)
    if r.status_code == 503:        # thiếu cấu hình -> không retry, báo lên
        raise RuntimeError(r.json()["detail"])
    r.raise_for_status()
    return r.json()

ta = world("/v1/world/indicators/005930", market="KR")
print(ta["asof"], ta["close"], ta["rsi14"])
```

### B.4 Khám phá tự động

Service xuất OpenAPI đầy đủ — agent có tool đọc schema thì trỏ vào đây là đủ, khỏi
cần prompt tay:

* `GET {BASE}/openapi.json` — 50 endpoint, trong đó 20 endpoint `world`/`policy`
* `GET {BASE}/docs` — Swagger UI
* `GET {BASE}/health` — `world.sources` liệt kê nguồn đang bật, `world.fred_configured`
  cho biết FRED đã có key chưa, `self_check` là kết quả tự kiểm tra gần nhất
* `GET {BASE}/health/ready` — **gọi cái này trước khi bắt đầu một phiên phân tích**:
  `200` = service đủ nguồn để phục vụ, `503` = chưa sẵn sàng (đừng gọi tiếp, báo người
  vận hành). Client nào có retry thì chờ rồi thử lại, đừng coi 503 là "không có dữ liệu".
* `GET {BASE}/health/deps` — nguồn nào đang chết, trễ bao nhiêu. Nếu một endpoint trả
  502 nhiều lần, gọi cái này để biết nên báo nguồn nào hỏng thay vì nói chung chung

---

## C. Việc của người vận hành service

| Cần bật | Biến môi trường (`.env` / `settings.env`) |
|---|---|
| `/v1/world/sec/*` | `MDS_SEC_USER_AGENT=market-data-service/1.0 (email-that@domain.com)` — SEC chặn email giả |
| `/v1/policy/us/fred/*` | `MDS_FRED_API_KEY=<key miễn phí>` |

Phần còn lại chạy ngay, không cần cấu hình gì. Đặt biến xong phải **restart service**:

```bash
powershell -File surfaces\api\stop_daemon.ps1; powershell -File surfaces\api\start_daemon.ps1
```

> Service không có auth và không rate-limit ở tầng API. Nếu mở ra ngoài localhost,
> đặt sau reverse proxy có auth + giới hạn tần suất — nguồn gốc (Yahoo, SEC) sẽ chặn
> IP nếu bị agent gọi dồn.
