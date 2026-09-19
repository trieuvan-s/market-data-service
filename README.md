# market-data-service `v1.0.0`

Service dữ liệu **thị trường chứng khoán Việt Nam** cho AmiBroker và các **AI agent phân tích** (Technical/Analysis worker — Hermes/DeepSeek). Gom nhiều nguồn sau một REST API thống nhất; worker chỉ gọi HTTP, không phải đụng OAuth.

Cung cấp **3 nhóm dữ liệu**:

| Nhóm | Endpoint | Nguồn | Auth |
|---|---|---|---|
| **Price / TA** (giá EOD + chỉ báo kỹ thuật) | `/v1/indicators`, `/v1/ohlcv`, `/v1/data` | VNDirect + SSI (+ vnstock dự phòng); TA **tự tính** | Không |
| **FA** (phân tích cơ bản: BCTC, chỉ số, rating) | `/v1/fa/*` | **TCBS MCP** (chính) + vnstock (dự phòng) | TCBS OAuth (1 lần) |
| **Realtime / intraday** (cho trading bot) | `/v1/intraday`, `/v1/data?intent=realtime` | SSI FastConnect / DNSE | API key (chưa bật) |
| **Feed AmiBroker** — batch (1 lần) | CLI `mds-fetch` + Task Scheduler | VNDirect + SSI | Không |
| **Feed AmiBroker** — **Ⓐ live daemon** (poll trong phiên, thay Metakit) | `surfaces/amibroker/eod_live_daemon.py` | VNDirect + SSI | Không |

> 📖 **Deploy sang thiết bị khác:** đọc kỹ **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.
> 🏛 Thiết kế: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** · Tích hợp agent: **[docs/technical-agent.md](docs/technical-agent.md)** · System prompt 4 agent (Technical/Analyst/Report/Orchestrator): **[docs/agent-prompts.md](docs/agent-prompts.md)**.

---

## Nguồn dữ liệu & vai trò (đã kiểm chứng chạy thật)

| Nguồn | Dùng cho | Vai trò | Auth |
|---|---|---|---|
| **VNDirect** dchart | Giá EOD (cổ phiếu/chỉ số/phái sinh) | Giá **chính** | Không |
| **SSI** iBoard | Giá EOD | Dự phòng giá | Không |
| **TCBS MCP** (tcinvest) | **FA sâu** + rating; TA precomputed (`?source=tcbs`) | FA **chính** | OAuth (tài khoản TCBS của bạn) |
| **vnstock** (VCI) | FA + giá | **Dự phòng** (opt-in / auto-fallback) | Không (free 4 kỳ) |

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
  fa_service.py             # FA: bridge TCBS + cache + auto bank/nonbank + fallback vnstock
  realtime.py               # SSI/DNSE intraday (stub, cần key)
  providers/                # eod: vndirect, ssi, vnstock; fa: tcbs_mcp, vnstock_provider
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

**Yêu cầu:** Python **3.10–3.13** (KHÔNG 3.14 — vnstock/numpy chưa hỗ trợ). Cài:
```bash
python -m pip install -r requirements.txt          # core
python -m pip install -e ".[fa-vnstock]"           # + vnstock (dự phòng), Python <=3.13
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

---

## Endpoints

| Method | Path | Mô tả |
|---|---|---|
| GET | `/health` | trạng thái: providers, `fa.authenticated`, routing |
| GET | `/v1/symbols` | universe hiện tại |
| GET | `/v1/ohlcv/{sym}?days=40&resolution=D` | OHLCV JSON |
| GET | `/v1/data?symbol=..&intent=eod\|intraday\|realtime` | một cửa theo intent (router) |
| GET | `/v1/indicators/{sym}?days=400&source=computed\|tcbs` | **chỉ báo kỹ thuật đủ bộ** |
| GET | `/v1/fa/overview/{sym}?source=tcbs\|vnstock` | hồ sơ DN + rating |
| GET | `/v1/fa/ratios/{sym}?period=year\|quarter&from_year=2022` | chỉ số: P/E, P/B, ROE, ROA, EPS… |
| GET | `/v1/fa/income\|balance\|cashflow/{sym}?period=&from_year=` | BCTC (tự nhận Bank/NonBank) |
| GET | `/v1/fa/rating/{sym}?ftype=TICKER\|TOP200\|INDUSTRY` | điểm đánh giá đa chiều |
| GET | `/v1/intraday/{sym}?resolution=1&days=1` | nến trong phiên — **cần API key** (503 nếu chưa cấu hình) |
| GET | `/v1/export/amibroker?symbols=FPT,VNM&days=40` + `.format` | CSV + định nghĩa import AmiBroker |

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
| `MDS_PRICE_MULTIPLIER` | `1.0` | Đơn vị giá xuất AmiBroker (1.0=nghìn đồng, 1000=đồng) |
| `MDS_EOD_POLL_INTERVAL` | `60` | (Ⓐ daemon) giây giữa các lần poll khi thị trường MỞ |
| `MDS_EOD_MORNING_OPEN/CLOSE`, `MDS_EOD_AFTERNOON_OPEN/CLOSE` | `09:00`/`11:30`/`13:00`/`15:00` | (Ⓐ daemon) khung giờ phiên sáng/chiều (giờ hệ thống — server phải chạy múi giờ VN) |
| `MDS_EOD_DAYS` | `5` | (Ⓐ daemon) số ngày kéo mỗi vòng |
| `MDS_EOD_AUTO_IMPORT` / `MDS_AMIBROKER_DB` | `0` / — | (Ⓐ daemon) tự nạp OLE mỗi vòng + đường dẫn DB |
| `VNSTOCK_DISABLE_GLOBAL_AGENT` / `VNSTOCK_DISABLE_AGENT_SETUP` / `VNSTOCK_TELEMETRY` | `1`/`1`/`off` | **Chặn vnai** ghi cấu hình AI/global (bắt buộc) |
| `MDS_SSI_*` / `MDS_DNSE_*` | — | Key realtime (chưa bật) |

Xem đầy đủ trong [.env.example](.env.example).

---

## ⚠️ Lưu ý quan trọng (đọc trước khi deploy)

1. **Token TCBS là credential** — chỉ ở `~/.mds` (đã gitignore). **Không commit, không in, không share.**
2. **Refresh token rotation theo LƯỢT DÙNG (đã kiểm chứng thực nghiệm), không theo lần đăng nhập.** Đăng nhập độc lập ở thiết bị khác (cùng tài khoản) **không** giết session hiện tại — mỗi lần login tạo 1 chuỗi rotation riêng. Rủi ro thật là **share CHUNG 1 file token cho nhiều instance đang chạy** (ai refresh trước làm giá trị cũ chết). → **Mỗi instance bootstrap token riêng**, không share file giữa các máy đang chạy song song. Access token 8h, bridge tự refresh (bắt cả lỗi 401/403). Chi tiết: [DEPLOYMENT.md §0.2](docs/DEPLOYMENT.md).
3. **vnstock/vnai** tự ghi `~/.claude/CLAUDE.md` + `AGENTS.md`. Các biến `VNSTOCK_DISABLE_*` đã chặn (Docker set sẵn). Khuyến nghị chạy vnstock trong Docker để cô lập khỏi HOME.
4. **Đơn vị giá AmiBroker:** VNDirect trả **nghìn đồng** (74.0). Nếu DB lưu `74000` → dùng `--multiplier 1000`. **Backup DB trước lần import đầu.**
5. **Python ≤3.13** cho vnstock (3.14 fail numpy). Core chạy 3.10+.
6. **Repo private** → clone máy khác cần PAT/deploy key.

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
pytest -q                 # 23 unit test offline
MDS_LIVE=1 pytest -q      # + smoke test gọi API thật
```

## Giấy phép
MIT — xem [LICENSE](LICENSE). *(vnstock có giấy phép riêng cho mục đích thương mại — tự cân nhắc khi bật nguồn phụ.)*
