# market-data-service

Service dữ liệu thị trường chứng khoán Việt Nam từ **nguồn công khai, hợp pháp, không cần account/token**. Cung cấp OHLCV cho hai consumer:

1. **AmiBroker** — xuất CSV chuẩn ASCII + nạp tự động qua OLE.
2. **technical-agent** — HTTP API trả OHLCV + bộ chỉ báo kỹ thuật (RSI, MACD, Bollinger, ATR, SMA/EMA...).

Deploy được ở bất kỳ đâu: chạy trực tiếp, qua `uvicorn`, hoặc Docker.

## Nguồn dữ liệu (đã kiểm chứng chạy thật)
| Provider | Endpoint | Auth | Vai trò |
|---|---|---|---|
| VNDirect dchart | `dchart-api.vndirect.com.vn/dchart/history` | Không | Chính |
| SSI iBoard | `iboard-api.ssi.com.vn/statistics/charts/history` | Không | Dự phòng |

Phủ được cổ phiếu, chỉ số (VNINDEX...), phái sinh (VN30F2M). TCBS public đã bị gỡ (404) nên không dùng.

## Cấu trúc — CORE + SURFACES
Một lõi dùng chung, ba bề mặt phân phối độc lập (xem [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).
```
src/market_data/          # CORE (thư viện dùng chung cho cả 3 dự án)
  config.py               # cấu hình qua biến môi trường (MDS_*)
  models.py               # Bar, OHLCVResponse, IndicatorSnapshot
  providers/              # eod: vndirect, ssi (+ parser UDF, registry)
  realtime.py             # intraday/realtime: SSI FastConnect, DNSE (stub, cần key)
  service.py              # fetch EOD + fallback + batch song song
  indicators.py           # chỉ báo kỹ thuật thuần Python
  router.py               # DataRouter: chọn nguồn theo intent
  exporters/amibroker.py  # CSV + .format
  api.py                  # ASGI app (FastAPI)
  cli.py / client.py      # lệnh mds-fetch / mds-indicators
surfaces/                 # BỀ MẶT (mỗi consumer một entrypoint, chạy độc lập)
  amibroker/              # dự án 3: fetch_to_csv.py, import_amibroker.js, .bat, task xml, install_task.ps1
  api/serve.py            # dự án 1 (trợ lý): chạy API giá/chỉ báo
  realtime/run_stream.py  # dự án 2 (bot): ví dụ subscribe realtime (stub)
symbols/all.txt           # universe mặc định (~1800 mã)
tests/                    # unit test offline + smoke test live (MDS_LIVE=1)
```

## Cài đặt
```bash
python -m pip install -r requirements.txt
```

## Chạy API service
```bash
uvicorn market_data.api:app --host 0.0.0.0 --port 8000 --app-dir src
```

### Chạy nền "kiểu Metakit" (bật là chạy tới khi tắt)
```powershell
# Windows (không cần Docker) — dùng venv .venv312
powershell -ExecutionPolicy Bypass -File surfaces\api\start_daemon.ps1        # bật nền
powershell -ExecutionPolicy Bypass -File surfaces\api\stop_daemon.ps1         # tắt
```
```bash
# Docker (deploy nơi khác) — tự chặn vnai, token TCBS ở ./data
docker compose up -d --build      # bật nền, tự chạy lại sau reboot
docker compose down               # tắt
```
Docker: bootstrap token 1 lần bằng `mds-tcbs-login` rồi copy `~/.mds/tcbs_tokens.json` vào `./data/tcbs_tokens.json`.

### Endpoints
| Method | Path | Mô tả |
|---|---|---|
| GET | `/health` | trạng thái + số provider/mã |
| GET | `/v1/symbols` | universe hiện tại |
| GET | `/v1/data?symbol=FPT&intent=eod\|intraday\|realtime` | **một cửa theo intent** (router) |
| GET | `/v1/ohlcv/{symbol}?days=40&resolution=D` | OHLCV JSON |
| GET | `/v1/indicators/{symbol}?days=400` | **snapshot chỉ báo cho technical-agent** |
| GET | `/v1/export/amibroker?symbols=FPT,VNM&days=40` | CSV cho AmiBroker |
| GET | `/v1/export/amibroker.format` | file định nghĩa import |
| GET | `/v1/intraday/{symbol}?resolution=1&days=1` | nến trong phiên — **cần API key** (503 nếu chưa cấu hình) |
| GET | `/v1/fa/{overview,ratios,income,balance,cashflow,rating}/{symbol}` | **phân tích cơ bản** (TCBS qua bridge; `mds-tcbs-login` một lần) |

Tích hợp cho technical-agent (client Python, CLI, tool spec, prompt mẫu): xem [docs/technical-agent.md](docs/technical-agent.md).

Ví dụ technical-agent gọi:
```bash
curl "http://localhost:8000/v1/indicators/FPT?days=400"
# -> {"symbol":"FPT","close":74.6,"ma10":..,"ma20":..,"ma50":..,"ma100":..,"ma200":..,
#     "ema10":..,"ema20":..,"ema50":..,"ema100":..,"ema200":..,"rsi14":..,"macd":..}
```

## Feed cho AmiBroker (không cần API service)
```bash
# 1) kéo -> CSV + .format vào export/
python surfaces/amibroker/fetch_to_csv.py --days 40
# 2) nạp vào AmiBroker (Windows, OLE)
cscript //nologo surfaces\amibroker\import_amibroker.js "E:\Fireant_Database\AmiBroker"
```
## Tự động hằng ngày & deploy máy khác (Task Scheduler)
Không cần tạo task thủ công — dùng installer tự dò đường dẫn repo:
```powershell
# cài (chạy T2-T6 lúc 15:15)
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1 -Time 15:20
# gỡ
powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1 -Uninstall
```
`surfaces/amibroker/market-data-eod.xml` là template (chứa `__REPO_DIR__`); installer thay bằng đường dẫn thật rồi đăng ký. Nhớ đặt `DB_PATH` trong `surfaces/amibroker/update_eod.bat` trước.

## Realtime / intraday (cần API key của bạn)
Hạ tầng đã dựng sẵn cho **SSI FastConnect** và **DNSE EntradeX**. Điền key vào `.env`
(`MDS_SSI_CONSUMER_ID/SECRET` hoặc `MDS_DNSE_*`), chọn `MDS_REALTIME_PROVIDER`, khởi động lại
→ endpoint `/v1/intraday/{symbol}` hoạt động. Chưa có key thì endpoint trả HTTP 503 kèm hướng dẫn.
> Phần gọi API của SSI/DNSE đánh dấu `VERIFY` trong `src/market_data/realtime.py` — cần chạy xác minh lần đầu khi có key thật.

## ⚠️ Đơn vị giá — kiểm tra trước khi nạp đè
VNDirect trả giá theo **nghìn đồng** (FPT = 74.0). DB AmiBroker hiện có thể lưu khác (vd 74000).
- So giá close gần nhất của một mã (vd FPT) giữa AmiBroker và CSV.
- Nếu DB là `74000` còn CSV là `74.00` → chạy lại với `--multiplier 1000` (hoặc đặt `MDS_PRICE_MULTIPLIER=1000`).
- **Backup DB trước lần import đầu.** `$OVERWRITE 1` nên chạy lại an toàn với ngày trùng.

## Test
```bash
pytest -q                 # offline
MDS_LIVE=1 pytest -q      # + smoke test gọi API thật
```

## Giấy phép
MIT — xem [LICENSE](LICENSE).
