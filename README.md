# market-data-service `v1.0.0`

Service dữ liệu **thị trường chứng khoán Việt Nam** cho AmiBroker và các **AI agent phân tích** (Technical/Analysis worker — Hermes/DeepSeek). Gom nhiều nguồn sau một REST API thống nhất; worker chỉ gọi HTTP, không phải đụng OAuth.

Cung cấp **3 nhóm dữ liệu**:

| Nhóm | Endpoint | Nguồn | Auth |
|---|---|---|---|
| **Price / TA** (giá EOD + chỉ báo kỹ thuật) | `/v1/indicators`, `/v1/ohlcv`, `/v1/data` | VNDirect + SSI (+ vnstock dự phòng); TA **tự tính** | Không |
| **FA** (phân tích cơ bản: BCTC, chỉ số, rating) | `/v1/fa/*` | **TCBS MCP** (chính) → **VNDirect finfo** (BCTC/ratio) → vnstock (overview) | TCBS OAuth (1 lần); VNDirect không cần |
| **Market / Sector** (độ rộng, ngoại ròng, dòng tiền ngành, heatmap) | `/v1/market/*`, `/v1/sector/*` | **TCBS MCP** (cache ngắn 60s) | TCBS OAuth |
| **Realtime / intraday** (cho trading bot) | `/v1/intraday`, `/v1/data?intent=realtime` | SSI FastConnect / DNSE | API key (chưa bật) |
| **Feed AmiBroker** — batch (1 lần) | CLI `mds-fetch` + Task Scheduler | VNDirect + SSI | Không |
| **Feed AmiBroker** — **Ⓐ live daemon** (poll trong phiên, thay Metakit) | `surfaces/amibroker/eod_live_daemon.py` | VNDirect + SSI | Không |
| **🌍 Thế giới** (giá/chỉ số/TA Mỹ·Hàn·Nhật·Trung) | `/v1/world/*` | Yahoo chart · SEC EDGAR | Không (SEC cần đặt UA email) |
| **🌍 Chính sách & vĩ mô** (GDP, CPI, lãi suất, nợ công, tỷ giá) | `/v1/policy/*` | World Bank · IMF · US Treasury · ECB (· FRED) | Không (FRED cần key miễn phí) |

> 📖 **Deploy sang thiết bị khác:** đọc kỹ **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.
> 🏛 Thiết kế: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** · Tích hợp agent: **[docs/technical-agent.md](docs/technical-agent.md)** · System prompt 4 agent (Technical/Analyst/Report/Orchestrator): **[docs/agent-prompts.md](docs/agent-prompts.md)** · 🔌 Tích hợp gateway cho service khác: **[docs/gateway-prompt.md](docs/gateway-prompt.md)**.

---

## Nguồn dữ liệu & vai trò (đã kiểm chứng chạy thật)

| Nguồn | Dùng cho | Vai trò | Auth |
|---|---|---|---|
| **VNDirect** dchart | Giá EOD (cổ phiếu/chỉ số/phái sinh) | Giá **chính** | Không |
| **SSI** iBoard | Giá EOD | Dự phòng giá | Không |
| **TCBS MCP** (tcinvest) | **FA sâu** + rating; TA precomputed (`?source=tcbs`) | FA **chính** | OAuth (tài khoản TCBS của bạn) |
| **VNDirect finfo** | BCTC (KQKD/CĐKT/LCTT) 12 năm + ratio tự tính + P/E, P/B | FA **dự phòng chính** khi TCBS ngưng | Không |
| **vnstock** 5.x (VCI) | overview + giá | **Dự phòng** (BCTC/ratio cần khoá Cộng đồng) | `vnstock register` cho BCTC |

**TA (chỉ báo)** được **tự tính** từ giá bằng `indicators.py` — đủ bộ thông dụng, đã cross-check khớp TCBS:
`SMA & EMA (10/20/50/100/200)`, `Bollinger`, `MACD`, `RSI`, `ATR`, `ADX`, `Stochastic %K/%D`.

---

## Cấu trúc — CORE + SURFACES
```
src/market_data/            # CORE (thư viện dùng chung)
  config.py                 # cấu hình qua biến môi trường MDS_* / VNSTOCK_*
  models.py                 # Bar, OHLCVResponse, IndicatorSnapshot
  indicators.py             # TA thuần Python (SMA/EMA/RSI/MACD/BB/ATR/ADX/Stoch)
  service.py                # fetch giá EOD + fallback đa nguồn
  router.py                 # DataRouter: chọn nguồn theo intent
  fa_service.py             # FA: bridge TCBS + cache + auto bank/nonbank + fallback VNDirect -> vnstock
  realtime.py               # SSI/DNSE intraday (stub, cần key)
  providers/                # eod: vndirect, ssi, vnstock; fa: tcbs_mcp, vndirect_fa, vnstock_provider
  exporters/amibroker.py    # CSV + .format cho AmiBroker
  api.py                    # ASGI app (FastAPI)
  cli.py / client.py        # mds-fetch / mds-indicators / mds-tcbs-login
surfaces/                   # BỀ MẶT chạy độc lập
  api/serve.py              #   API daemon (giá + TA + FA) — cho agent
  api/start_daemon.ps1      #   chạy nền Windows (+ stop_daemon.ps1)
  api/agent_demo.py         #   demo Technical agent lấy TA+FA
  amibroker/                #   feed EOD → AmiBroker (fetch_to_csv, import OLE, Task Scheduler)
  realtime/run_stream.py    #   ví dụ bot subscribe realtime (stub)
symbols/all.txt             # universe mặc định (~1800 mã)
tests/                      # unit test
docs/                       # ARCHITECTURE, DEPLOYMENT, technical-agent
```

---

## Chạy nhanh (local)

**Cần có trước:** **Git** (repo private → PAT/deploy key) · **Python 3.10–3.13**, khuyến
nghị **3.12** (KHÔNG 3.14 — vnstock/numpy chưa hỗ trợ) *hoặc* **Docker**. Tuỳ chọn: tài
khoản **TCBS** (bật FA sâu + `/v1/market/*`), **AmiBroker + pywin32** (feed EOD). Giá EOD,
TA, FA qua VNDirect và dữ liệu thế giới **không cần key**. Checklist đầy đủ:
[DEPLOYMENT.md §0.5](docs/DEPLOYMENT.md).

```bash
python -m pip install -e .                         # core + 3 lệnh mds-* (cần -e . , không chỉ -r)
cp .env.example .env                               # rồi sửa theo máy (tuỳ chọn)

# + vnstock 5.x (nguồn FA dự phòng cuối, tuỳ chọn, Python <=3.13)
# PHẢI có --extra-index-url: thiếu thì pip lấy vnstock 4.x trên PyPI — bản 4.x ĐÃ HẾT HẠN
# license từ 10/11/2026 nên không dùng được nữa.
python -m pip install -e ".[fa-vnstock]" --extra-index-url https://vnstocks.com/api/packages
```

**Đăng nhập TCBS một lần** (để bật FA — mở trình duyệt bất kỳ, dán URL callback):
```bash
mds-tcbs-login
```

**Chạy service:**
```bash
uvicorn market_data.api:app --host 0.0.0.0 --port 8000 --app-dir src
curl http://localhost:8000/health
```

**Chạy nền (kiểu Metakit — bật là chạy tới khi tắt):**
```powershell
# Windows, không cần Docker (dùng venv .venv312)
powershell -ExecutionPolicy Bypass -File surfaces\api\start_daemon.ps1     # bật
powershell -ExecutionPolicy Bypass -File surfaces\api\stop_daemon.ps1      # tắt
```
```bash
# Docker (khuyến nghị khi deploy nơi khác)
docker compose up -d --build     # tự chạy lại sau reboot
docker compose down
```

> **Tự chạy lúc đăng nhập + tự hồi phục khi chết:** đăng ký task `market-data-api` chạy
> `surfaces\api\watchdog.ps1` mỗi 5 phút (qua `run_hidden.vbs` để không chớp cửa sổ). Lệnh
> `Register-ScheduledTask` đầy đủ + cách tắt hẳn: **[DEPLOYMENT.md §3.1](docs/DEPLOYMENT.md)**.
> Lưu ý: còn task thì `stop_daemon.ps1` chỉ tắt được ≤ 5 phút, watchdog sẽ bật lại.

---

## Endpoints

| Method | Path | Mô tả |
|---|---|---|
| GET | `/health` | tổng quan: providers, `fa.authenticated`, routing + `self_check` gần nhất |
| GET | `/health/live` | **liveness** — tiến trình còn sống (dùng cho Docker/orchestrator restart) |
| GET | `/health/ready?refresh=0\|1` | **readiness** — đủ nguồn để phục vụ? **503** nếu một nhóm nguồn bắt buộc chết hết (dùng cho load balancer) |
| GET | `/health/deps?refresh=0\|1` | **deep check** — từng nguồn: `ok/fail/skipped`, độ trễ, lý do lỗi |
| GET | `/v1/symbols` | universe hiện tại |
| GET | `/v1/ohlcv/{sym}?days=40&resolution=D` | OHLCV JSON |
| GET | `/v1/data?symbol=..&intent=eod\|intraday\|realtime` | một cửa theo intent (router) |
| GET | `/v1/indicators/{sym}?days=400&source=computed\|tcbs` | **chỉ báo kỹ thuật đủ bộ** |
| GET | `/v1/fa/overview/{sym}?source=tcbs\|vnstock` | hồ sơ DN + rating |
| GET | `/v1/fa/ratios/{sym}?period=year\|quarter&from_year=2022` | chỉ số: P/E, P/B, ROE, ROA, EPS… |
| GET | `/v1/fa/income\|balance\|cashflow/{sym}?period=&from_year=` | BCTC (tự nhận Bank/NonBank) |
| GET | `/v1/fa/rating/{sym}?ftype=TICKER\|TOP200\|INDUSTRY` | điểm đánh giá đa chiều |
| GET | `/v1/market/overview?exchange=HOSE` | snapshot một cửa: độ rộng + ngoại ròng + dòng tiền + mã dẫn dắt |
| GET | `/v1/market/breadth\|foreign\|flow?exchange=HOSE&days=30` | độ rộng (tăng/giảm/đứng) · ngoại mua/bán ròng (VND, luỹ kế) · GTGD/vốn hoá |
| GET | `/v1/market/index?exchange=VN30&days=0` · `/v1/market/leaders?exchange=VN30` | chuỗi chỉ số trong ngày · top 10 mã kéo tăng/giảm (1 tháng) |
| GET | `/v1/market/heatmap?exchange=HOSE&limit=0&sort=mc` | giá, GTGD, ngoại, RSI, RS từng mã (giá **đồng**). VN30/ALL: TCBS trả rỗng → có `note` |
| GET | `/v1/sector/list` · `/v1/sector/overview` | 19 ngành ICB L2 · snapshot toàn ngành (chỉ số, %đổi, GTGD, ngoại ròng, FMI), xếp theo %đổi |
| GET | `/v1/sector/money-flow?industries=8300,8600&days=30` | FMI: tỷ trọng GTGD của top-5 mã hút tiền trong ngành (0–1) |
| GET | `/v1/sector/{icb}/breadth\|foreign\|flow\|index\|leaders\|heatmap` | như `/v1/market/*` nhưng theo ngành (vd `8300` = Ngân hàng) |
| GET | `/v1/intraday/{sym}?resolution=1&days=1` | nến trong phiên — **cần API key** (503 nếu chưa cấu hình) |
| GET | `/v1/export/amibroker?symbols=FPT,VNM&days=40` + `.format` | CSV + định nghĩa import AmiBroker |

### 🌍 Thị trường thế giới — Mỹ · Hàn · Nhật · Trung (`/v1/world/*`)

| Method | Path | Mô tả |
|---|---|---|
| GET | `/v1/world/markets` | **đọc 1 lần**: 4 thị trường, hậu tố mã, alias chỉ số, cặp FX |
| GET | `/v1/world/ohlcv/{sym}?market=KR&days=120&resolution=1d` | OHLCV (`1d/1wk/1mo` hoặc `1m/5m/15m/60m`) |
| GET | `/v1/world/quote/{sym}?market=JP` · `/v1/world/quotes?symbols=AAPL,7203.T` | snapshot 1 mã · nhiều mã (tối đa 20) |
| GET | `/v1/world/indicators/{sym}?market=CN&days=400` | **TA đủ bộ** — cùng bộ chỉ báo với cổ phiếu VN |
| GET | `/v1/world/indices?market=US` | snapshot chỉ số chính (bỏ `market` = cả 4 thị trường) |
| GET | `/v1/world/fx?pairs=usdkrw,usdjpy,usdcny,usdvnd` · `/v1/world/crypto` | tỷ giá · crypto |
| GET | `/v1/world/snapshot?market=` | **một cửa đầu phiên**: chỉ số + tỷ giá + lãi suất KB Mỹ |
| GET | `/v1/world/sec/lookup?query=apple` | tra ticker ⇄ CIK trong danh bạ SEC |
| GET | `/v1/world/sec/filings/{ticker\|cik}?forms=10-K,8-K` | hồ sơ công bố gần nhất (kèm URL) |
| GET | `/v1/world/sec/concept/{ticker}/{tag}` | chỉ tiêu XBRL theo thời gian (`Revenues`, `Assets`, `NetIncomeLoss`…) |
| GET | `/v1/world/sec/frames/{tag}/{period}` | so sánh 1 chỉ tiêu giữa **mọi** công ty 1 kỳ (`CY2024Q4I`) |

**Mã:** gọi `005930&market=KR` (service tự thành `005930.KS`), hoặc alias chỉ số: `sp500`, `nasdaq`, `dow`, `vix`, `kospi`, `kosdaq`, `nikkei225`, `topix`, `shanghai`, `csi300`, `hangseng`.

### 🌍 Chính sách & vĩ mô (`/v1/policy/*`)

| Method | Path | Mô tả |
|---|---|---|
| GET | `/v1/policy/catalog` | danh mục tên chỉ tiêu ngắn → mã World Bank/IMF |
| GET | `/v1/policy/macro?indicator=inflation&countries=US;KR;JP;CN&mrv=5` | World Bank: GDP, CPI, lãi suất, nợ công, vốn hoá/GDP… (số **thực hiện**) |
| GET | `/v1/policy/imf?indicator=govt_debt_pct_gdp&countries=USA/KOR/JPN/CHN` | IMF WEO — có cả **dự báo** các năm tới |
| GET | `/v1/policy/us/treasury-rates` · `/v1/policy/us/debt` | lãi suất bình quân TPKB Mỹ · nợ công Mỹ theo ngày |
| GET | `/v1/policy/us/fred/{series_id}` | chuỗi Mỹ **theo ngày** — đã kiểm chứng chạy: `DGS10`/`DGS2` (lợi suất 10y/2y), `T10Y2Y` (spread), `FEDFUNDS`/`DFF`, `T10YIE`, `CPIAUCSL`, `UNRATE`, `WALCL`. Cần `MDS_FRED_API_KEY`, chưa có → 503 |
| GET | `/v1/policy/ecb?flow=EXR&key=D.USD.EUR.SP00.A` | ECB SDMX: tỷ giá tham chiếu, lãi suất chính sách |

> **SEC bắt buộc User-Agent kèm email liên hệ thật** (email giả → 403). Chưa đặt thì `/v1/world/sec/*` trả 503 kèm hướng dẫn. Thêm vào `.env`/`settings.env`:
> `MDS_SEC_USER_AGENT=market-data-service/1.0 (ten-ban@domain.com)`
>
> Nguồn **đã thử và loại**: `stooq.com`, `data.nasdaq.com` (chặn bot bằng JS challenge). Yahoo `v7/finance/quote` và `v1/finance/search` **đã bị khoá** (401/rỗng) → snapshot suy ra từ `chart.meta`.
>
> 🤖 **Prompt + hợp đồng dữ liệu cho agent/service khác gọi gateway (cả VN lẫn thế giới):** [docs/gateway-prompt.md](docs/gateway-prompt.md)

### Tự kiểm tra nguồn (startup + định kỳ)

Service **tự probe mọi nguồn phụ thuộc** ngay khi khởi động rồi lặp lại mỗi
`MDS_HEALTH_CHECK_INTERVAL` giây (mặc định 300; `0` = tắt, chỉ kiểm khi có request).
Mỗi probe là 1 request nhỏ với timeout riêng, chạy song song.

* **Readiness theo nhóm, không theo từng nguồn:** nhóm bắt buộc (`eod_vn`: VNDirect+SSI ·
  `world_price`: Yahoo) chỉ cần **còn ≥1 nguồn sống** là vẫn `ready` — đúng với cơ chế
  fallback đa nguồn. Nhóm tuỳ chọn (FA, vĩ mô) chết **không** làm service mất readiness.
* **Chưa cấu hình ≠ lỗi:** nguồn tuỳ chọn thiếu key (SEC, FRED) hay chưa login TCBS được
  đánh dấu `skipped`, không phải `fail` — khỏi đi tìm sự cố không có thật.
* **Probe TCBS không gọi thật** (chỉ xem có token), vì refresh-token TCBS rotate theo lượt
  dùng — probe định kỳ gọi thật sẽ đốt token vô ích.
* Mỗi lần một nguồn **đổi trạng thái** (ok↔fail) đều ghi log `mds.health`, kèm lý do.

```bash
curl -s localhost:8000/health/ready            # 200 ready / 503 chưa sẵn sàng
curl -s localhost:8000/health/deps | jq .sources   # từng nguồn + độ trễ
curl -s "localhost:8000/health/deps?refresh=1"     # kiểm tra lại ngay, không đợi chu kỳ
```

Ví dụ agent lấy gói TA+FA hợp nhất:
```bash
python surfaces/api/agent_demo.py FPT VCB --url http://localhost:8000
```

---

## Cấu hình (biến môi trường)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `MDS_PROVIDERS` | `vndirect,ssi` | Thứ tự nguồn giá EOD (thêm `,vnstock` để bật dự phòng giá) |
| `MDS_TCBS_TOKEN_FILE` | `~/.mds/tcbs_tokens.json` | Nơi lưu token TCBS |
| `MDS_FA_CACHE_TTL` | `21600` (6h) | TTL cache FA |
| `MDS_FA_AUTO_FALLBACK` | `1` | TCBS lỗi → tự chuyển vnstock |
| `MDS_MARKET_CACHE_TTL` | `60` | TTL cache `/v1/market/*` và `/v1/sector/*` (giây; dữ liệu đổi trong phiên) |
| `MDS_PRICE_MULTIPLIER` | `1.0` | Đơn vị giá xuất AmiBroker (1.0=nghìn đồng, 1000=đồng) |
| `MDS_EOD_POLL_INTERVAL` | `60` | (Ⓐ daemon) giây giữa các lần poll khi thị trường MỞ |
| `MDS_EOD_MORNING_OPEN/CLOSE`, `MDS_EOD_AFTERNOON_OPEN/CLOSE` | `09:00`/`11:30`/`13:00`/`15:00` | (Ⓐ daemon) khung giờ phiên sáng/chiều (giờ hệ thống — server phải chạy múi giờ VN) |
| `MDS_EOD_DAYS` | `5` | (Ⓐ daemon) số ngày kéo mỗi vòng |
| `MDS_EOD_AUTO_IMPORT` / `MDS_AMIBROKER_DB` | `0` / — | (Ⓐ daemon) tự nạp OLE mỗi vòng + đường dẫn DB |
| `VNSTOCK_DISABLE_GLOBAL_AGENT` / `VNSTOCK_DISABLE_AGENT_SETUP` / `VNSTOCK_TELEMETRY` | `1`/`1`/`off` | **Chặn vnai** ghi cấu hình AI/global (bắt buộc) |
| `MDS_SSI_*` / `MDS_DNSE_*` | — | Key realtime (chưa bật) |
| `MDS_WORLD_PRICE_CACHE_TTL` / `MDS_WORLD_MACRO_CACHE_TTL` | `60` / `21600` | TTL cache `/v1/world/*` (giá) và vĩ mô `/v1/policy/*` |
| `MDS_WORLD_MAX_BATCH` | `20` | Số mã tối đa mỗi lần `/v1/world/quotes` |
| `MDS_SEC_USER_AGENT` | — | **Bắt buộc để bật `/v1/world/sec/*`** — phải kèm email liên hệ thật |
| `MDS_FRED_API_KEY` | — | Tuỳ chọn, bật `/v1/policy/us/fred/*` (key miễn phí) |
| `MDS_HEALTH_CHECK_INTERVAL` | `300` | Chu kỳ self-check nguồn (giây); `0` = tắt vòng lặp |
| `MDS_HEALTH_PROBE_TIMEOUT` / `MDS_HEALTH_PROBE_SYMBOL` | `8` / `FPT` | Timeout riêng cho probe · mã dùng probe nguồn giá VN |

Xem đầy đủ trong [.env.example](.env.example).

---

## ⚠️ Lưu ý quan trọng (đọc trước khi deploy)

1. **Token TCBS là credential** — chỉ ở `~/.mds` (đã gitignore). **Không commit, không in, không share.**
2. **TCBS dùng OAuth động (DCR) — không còn client dùng chung.** Từ 2026-10-28, client
   `tcinvest` bị gateway từ chối (`203036 Invalid client`). `mds-tcbs-login` nay tự đọc
   metadata OAuth rồi **đăng ký client riêng** cho máy bạn, lưu cùng token file. Hai lưu ý
   đã trả giá để biết: **metadata phải lấy bản có tenant**
   (`/.well-known/oauth-authorization-server/tcinvest`) — bản ở gốc trỏ sang `/authorize`,
   `/token`, `/register` và **cả ba đều bị Cloudflare chặn 403**; và **đừng copy URL
   authorize từ màn hình terminal** (bị ngắt dòng → `redirect_uri` cụt → `invalid_request`),
   lệnh đã ghi sẵn file `logs/tcbs_login_url.url` để bấm đúp.
3. **Refresh token rotation theo LƯỢT DÙNG (đã kiểm chứng thực nghiệm), không theo lần đăng nhập.** Đăng nhập độc lập ở thiết bị khác (cùng tài khoản) **không** giết session hiện tại — mỗi lần login tạo 1 chuỗi rotation riêng. Rủi ro thật là **share CHUNG 1 file token cho nhiều instance đang chạy** (ai refresh trước làm giá trị cũ chết). → **Mỗi instance bootstrap token riêng**, không share file giữa các máy đang chạy song song. Access token 8h, bridge tự refresh (bắt cả lỗi 401/403). Chi tiết: [DEPLOYMENT.md §0.2](docs/DEPLOYMENT.md).
4. **vnstock/vnai** tự ghi `~/.claude/CLAUDE.md` + `AGENTS.md`. Các biến `VNSTOCK_DISABLE_*` đã chặn (Docker set sẵn). Khuyến nghị chạy vnstock trong Docker để cô lập khỏi HOME.
5. **Cài vnstock PHẢI kèm `--extra-index-url https://vnstocks.com/api/packages`** — gen5 không có trên PyPI, còn gen4 trên PyPI **đã hết hạn license từ 10/11/2026**. Extra đã pin `>=5.0,<6` nên thiếu index là pip báo lỗi ngay (không âm thầm lấy bản cũ).
6. **Đơn vị giá AmiBroker:** VNDirect trả **nghìn đồng** (74.0). Nếu DB lưu `74000` → dùng `--multiplier 1000`. **Backup DB trước lần import đầu.**
7. **Python ≤3.13** cho vnstock (3.14 fail numpy). Core chạy 3.10+.
8. **Repo private** → clone máy khác cần PAT/deploy key.

Chi tiết deploy từng bước + xử lý sự cố: **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

---

## Feed AmiBroker

### Batch — 1 lần/ngày (đơn giản)
```bash
python surfaces/amibroker/fetch_to_csv.py --days 40                    # kéo → CSV
cscript //nologo surfaces\amibroker\import_amibroker.js "E:\...\AmiBroker"   # nạp OLE (Windows)
```
Tự động hằng ngày: `surfaces\amibroker\install_task.ps1` (Task Scheduler, T2–T6 15:15).

### Ⓐ EOD live daemon — poll liên tục trong phiên (thay thế Metakit)
Khác batch (chạy 1 lần cuối ngày), daemon này **chạy nền suốt phiên**: mỗi
`MDS_EOD_POLL_INTERVAL` giây (mặc định 60s) kéo lại giá và cập nhật **nến ngày đang
hình thành** (O/H/L/C=giá hiện tại/V cộng dồn) vào AmiBroker — đúng vai trò luồng EOD
của Metakit. Ngoài giờ giao dịch, daemon tự ngủ và kiểm tra định kỳ tới khi mở cửa lại.

> Từ 2026-11-04 daemon này **tắt mặc định** (AmiX cấp EOD cho AmiBroker). EOD qua API gateway
> (`/v1/ohlcv`, `/v1/data`, `/v1/export/amibroker`) vẫn đầy đủ, không phụ thuộc daemon.

```powershell
# chạy nền (Windows) — không tự nạp AmiBroker (mặc định, an toàn để thử trước)
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\start_eod_daemon.ps1

# chạy nền + TỰ NẠP AmiBroker mỗi vòng (bật khi đã xác nhận đơn vị giá khớp — xem cảnh báo dưới)
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\start_eod_daemon.ps1 `
    -AutoImport 1 -DbPath "E:\Fireant_Database\AmiBroker"

# tắt
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\stop_eod_daemon.ps1
```
```bash
# chạy tay / test (bỏ qua cổng giờ giao dịch để ép chạy ngay)
python surfaces/amibroker/eod_live_daemon.py --once --ignore-market-hours --only FPT,VNM
```
Log: `logs/eod_daemon.log`. Cấu hình giờ giao dịch/nhịp poll qua `MDS_EOD_*` (xem `.env.example`).

**⚠️ Trước khi bật `-AutoImport 1` trên DB thật:** xác nhận đơn vị giá khớp (mục cảnh
báo bên dưới) và cân nhắc chạy thử `--only <1 mã>` trước khi bật cho toàn bộ universe.

**Kiểm chứng an toàn (không đụng dữ liệu thật):** script `verify_ole_import.py` test
trọn vẹn pipeline CSV → OLE Import → AmiBroker → đọc lại xác nhận, dùng **mã ảo**
(không tồn tại trong DB) nên **không rủi ro** cho dữ liệu thật:
```bash
python surfaces/amibroker/verify_ole_import.py --db "E:\Fireant_Database\AmiBroker"
```

## Test
```bash
pytest -q                 # 191 unit test offline (một số tự skip nếu thiếu pandas/pywin32)
MDS_LIVE=1 pytest -q      # + smoke test gọi API thật
```

## Giấy phép
MIT — xem [LICENSE](LICENSE). *(vnstock có giấy phép riêng cho mục đích thương mại — tự cân nhắc khi bật nguồn phụ.)*
