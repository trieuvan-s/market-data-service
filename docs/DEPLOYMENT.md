# DEPLOYMENT — Triển khai lên thiết bị khác

Hướng dẫn cho **người hoặc agent** deploy `market-data-service` lên một máy mới. Đọc hết mục **[0] Điều bắt buộc phải biết** trước khi làm.

---

## [0] Điều BẮT BUỘC phải biết (đọc trước)

1. **Token TCBS = credential cấp tài khoản.** Ai có file token đều truy cập được dữ liệu TCBS của chủ tài khoản. **Không commit, không gửi qua chat/log, không để công khai.** File nằm ở `~/.mds/tcbs_tokens.json` (hoặc `./data/` khi dùng Docker) — đã được gitignore.

2. **Refresh token CÓ ROTATION — nhưng THEO LƯỢT DÙNG, không theo lần đăng nhập.** Đã kiểm
   chứng thực nghiệm (2026-09-19):
   - ✅ **Đăng nhập độc lập trên thiết bị khác (cùng tài khoản TCBS) KHÔNG giết session hiện
     tại của bạn.** Mỗi lần `mds-tcbs-login` tạo một **chuỗi rotation độc lập** — các chuỗi
     không ảnh hưởng nhau. Đã test: refresh bằng token cũ vẫn HTTP 200 sau khi một thiết bị
     khác đăng nhập mới bằng cùng tài khoản.
   - ⚠️ **Rủi ro thật là dùng CHUNG một FILE token cho 2 instance chạy song song.** Mỗi lần
     `/token` được gọi, giá trị refresh_token đó bị "đốt" (dùng lại lần 2 → lỗi ngay,
     HTTP 500). Nếu 2 instance cùng đọc 1 file và cùng tự refresh, instance nào refresh
     trước sẽ làm giá trị cũ chết, instance kia cầm giá trị đã chết → lỗi. **Do đó: mỗi
     instance (mỗi máy chạy service) cần bootstrap token RIÊNG** (`mds-tcbs-login` trên từng
     máy, không copy/share cùng một file `tcbs_tokens.json` giữa các instance đang chạy).
   - Access token sống ~8h; service **tự refresh** (đã vá: phát hiện cả lỗi 401 lẫn 403 từ
     upstream). Chỉ khi refresh_token chết (dùng trùng giá trị / lâu không dùng / bị thu hồi
     thủ công) mới cần chạy lại `mds-tcbs-login` trên MÁY ĐÓ.

3. **Python ≤ 3.13** nếu bật vnstock (3.14 fail numpy). Core chạy 3.10+. Docker đã dùng 3.12.

4. **Repo PRIVATE** (`github.com/trieuvan-s/market-data-service`) → clone máy khác cần **Personal Access Token** hoặc **deploy key**.

5. **vnstock/vnai tự ghi vào HOME** (`~/.claude/CLAUDE.md`, `AGENTS.md`). Phải đặt `VNSTOCK_DISABLE_GLOBAL_AGENT=1`, `VNSTOCK_DISABLE_AGENT_SETUP=1`, `VNSTOCK_TELEMETRY=off` (Docker đã set sẵn; native nên set ở môi trường).

6. **vnstock 5.x KHÔNG có trên PyPI** — phải cài qua index riêng
   (`--extra-index-url https://vnstocks.com/api/packages`). `pip install vnstock` trần sẽ
   lấy bản 4.x từ PyPI, mà bản 4.x **đã hết hạn license từ 10/11/2026** → FA dự phòng
   không chạy. Xem lệnh đúng ở mục [0.5].

---

## [0.5] Phần mềm cần cài TRƯỚC (checklist)

| Cần | Bắt buộc? | Ghi chú |
|---|---|---|
| **Git** | ✅ | Repo private → cần **PAT** (`https://`) hoặc **deploy key** (`ssh://`) |
| **Python 3.10–3.13** (khuyến nghị **3.12**) | ✅ nếu chạy native | 3.14 fail numpy khi bật vnstock. Windows: dùng bản python.org, KHÔNG Microsoft Store |
| **Docker + Docker Compose** | ✅ nếu chạy Docker | Thay cho Python — Cách A ở mục [2] |
| **Tài khoản TCBS (TCInvest)** | ⬜ chỉ khi cần FA/Market | Không có → `/v1/fa/*` tự fallback VNDirect; `/v1/market/*`, `/v1/sector/*` trả 503 |
| **Trình duyệt** | ⬜ chỉ khi login TCBS | Dùng 1 lần cho `mds-tcbs-login` (mục [1]), có thể làm ở máy khác |
| **AmiBroker + `pywin32`** | ⬜ chỉ khi feed AmiBroker | Windows only. `pip install pywin32` |
| `MDS_SEC_USER_AGENT` (email thật) | ⬜ chỉ khi cần `/v1/world/sec/*` | Không phải phần mềm — biến môi trường, xem mục [2]/[3] |
| `MDS_FRED_API_KEY` | ⬜ chỉ khi cần `/v1/policy/us/fred/*` | Key miễn phí tại fred.stlouisfed.org |

**Không cần** API key cho: giá EOD (VNDirect/SSI), TA (tự tính), FA qua VNDirect finfo,
giá/chỉ số thế giới (Yahoo), vĩ mô (World Bank/IMF/US Treasury/ECB).

---

## [1] Chuẩn bị token TCBS (làm 1 lần, máy nào cũng được)

Bootstrap **không cần chạy trên máy đích** — làm ở bất kỳ máy nào có trình duyệt:

```bash
# trên máy có trình duyệt, trong repo đã cài đặt:
mds-tcbs-login
#  -> in ra URL, mở trình duyệt, đăng nhập TCBS, dán URL callback lại
#  -> tạo file ~/.mds/tcbs_tokens.json
```

Sau đó **copy file token** sang máy đích (qua kênh an toàn — USB, scp, secrets manager; KHÔNG qua chat/email thường):
- Docker: đặt vào `<repo>/data/tcbs_tokens.json`
- Native: đặt vào `~/.mds/tcbs_tokens.json` (hoặc trỏ `MDS_TCBS_TOKEN_FILE`)

> Nếu máy đích có trình duyệt, có thể chạy thẳng `mds-tcbs-login` trên đó thay vì copy.

---

## [2] Cách A — Docker (khuyến nghị)

```bash
git clone https://github.com/trieuvan-s/market-data-service   # cần PAT/deploy key (repo private)
cd market-data-service

mkdir -p data
cp /đường/dẫn/tcbs_tokens.json data/                          # token (mục [1])

docker compose up -d --build                                  # chạy nền, restart unless-stopped
curl http://localhost:8000/health                             # kiểm tra: fa.authenticated=true
```

- `docker-compose.yml` đã set: guard vnai, `MDS_TCBS_TOKEN_FILE=/data/tcbs_tokens.json`, volume `./data:/data`, `restart: unless-stopped`.
- Đổi nguồn giá: sửa `MDS_PROVIDERS` trong compose (vd `vndirect,ssi,vnstock`).
- Tắt: `docker compose down`. Log: `docker compose logs -f`.

> ⚠️ **Docker KHÔNG đọc file `.env`.** `docker-compose.yml` khai biến trực tiếp trong khối
> `environment:`, nên `.env.example` chỉ dùng cho bản native (mục [3]/[4]). Muốn thêm biến
> (vd `MDS_SEC_USER_AGENT`, `MDS_FRED_API_KEY`, `MDS_HEALTH_CHECK_INTERVAL`) thì **sửa thẳng
> vào `docker-compose.yml`**, hoặc tự thêm `env_file: .env` vào service rồi tạo `.env`.
>
> **vnstock trong Docker:** `Dockerfile` đã cài `vnstock>=5.0,<6` qua index riêng
> (`ARG VNSTOCK_INDEX`). Không cần vnstock thì build nhẹ hơn nhiều:
> ```bash
> docker compose build --build-arg INSTALL_VNSTOCK=0     # FA vẫn chạy qua VNDirect finfo
> ```
> vnstock chỉ là **nguồn FA dự phòng cuối** — không có nó service vẫn đủ FA qua VNDirect.

---

## [3] Cách B — Windows native (không Docker)

```powershell
git clone https://github.com/trieuvan-s/market-data-service
cd market-data-service
py -3.12 -m venv .venv312
.venv312\Scripts\pip install -e .                        # BẮT BUỘC -e . (không chỉ -r) để có lệnh mds-*
copy .env.example .env                                   # rồi sửa .env theo máy (tuỳ chọn)

# vnstock (nguồn FA dự phòng cuối, tuỳ chọn) — PHẢI có extra-index, nếu không pip lấy 4.x đã hết hạn
.venv312\Scripts\pip install -e ".[fa-vnstock]" --extra-index-url https://vnstocks.com/api/packages

# token: đặt vào %USERPROFILE%\.mds\tcbs_tokens.json  (hoặc chạy .venv312\Scripts\mds-tcbs-login.exe)

powershell -ExecutionPolicy Bypass -File surfaces\api\start_daemon.ps1        # chạy nền
#   log ở logs\daemon.log ; tắt: surfaces\api\stop_daemon.ps1
```

- `pip install -e .` đã kéo đủ `requirements.txt` **và** tạo 3 lệnh `mds-fetch`,
  `mds-indicators`, `mds-tcbs-login` trong `.venv312\Scripts\`. Chỉ chạy
  `pip install -r requirements.txt` thì **không có** `mds-tcbs-login` → không login TCBS được.
- Kiểm tra vnstock đúng bản: `.venv312\Scripts\python -c "import vnstock; print(vnstock.__version__)"`
  → phải là `5.x` (bản đang dùng: 5.2.2). Ra `4.x` là thiếu `--extra-index-url`.

### [3.1] Tự chạy + tự hồi phục bằng Task Scheduler (khuyến nghị cho bản native)

`start_daemon.ps1` chỉ bật service một lần — tắt máy hay tiến trình chết là hết. Muốn
"bật là chạy mãi" thì đăng ký **task `market-data-api`** gọi `watchdog.ps1`: mỗi 5 phút nó
tự kiểm tra và **bật lại gateway** nếu cổng không ai nghe hoặc `/health/live` treo 3 lần
liên tiếp, đồng thời ghi trạng thái nguồn ra `logs\gateway_status.json`.

Chạy **một lần** trong PowerShell, **tại thư mục repo** (không cần quyền admin — task chạy
dưới user đang đăng nhập):

```powershell
$Repo = (Get-Location).Path.TrimEnd('\')
$act = New-ScheduledTaskAction -Execute "wscript.exe" `
        -Argument "//B //Nologo `"$Repo\surfaces\api\run_hidden.vbs`" `"$Repo\surfaces\api\watchdog.ps1`"" `
        -WorkingDirectory $Repo
$t1  = New-ScheduledTaskTrigger -AtLogOn
$t2  = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
$set = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "market-data-api" -Action $act -Trigger $t1,$t2 -Settings $set `
        -Description "market-data-service API :8000 (127.0.0.1)" -Force
```

Kiểm tra:
```powershell
Start-ScheduledTask market-data-api        # chạy ngay, không đợi 5 phút
Get-ScheduledTaskInfo market-data-api      # LastTaskResult = 0 là OK
curl http://127.0.0.1:8000/health/live
Get-Content logs\watchdog.log -Tail 20     # chỉ ghi khi trạng thái ĐỔI hoặc có restart
Get-Content logs\gateway_status.json       # ready / nguồn đang fail / có EOD daemon không
```

**Vì sao qua `run_hidden.vbs` mà không gọi thẳng `powershell.exe`:** `powershell.exe
-WindowStyle Hidden` vẫn chớp console một thoáng mỗi 5 phút trước khi tự ẩn — rất phiền khi
đang làm việc. `wscript.exe` không có console nên mở PowerShell với cửa sổ ẩn ngay từ đầu,
và wrapper trả về đúng exit code để Task Scheduler biết thành/bại.

**TẮT HẲN gateway** phải tắt task trước, không thì watchdog bật lại trong ≤ 5 phút:
```powershell
Disable-ScheduledTask market-data-api
powershell -ExecutionPolicy Bypass -File surfaces\api\stop_daemon.ps1
# bật lại: Enable-ScheduledTask market-data-api
# bỏ hẳn:  Unregister-ScheduledTask market-data-api -Confirm:$false
```

| Tham số `watchdog.ps1` | Mặc định | Ý nghĩa |
|---|---|---|
| `-Port` / `-BindHost` | `8000` / `127.0.0.1` | Cổng và địa chỉ cần giám sát (khớp `start_daemon.ps1`) |
| `-MaxLiveFails` | `3` | Số lần `/health/live` không trả lời liên tiếp thì coi là treo → kill + bật lại |
| `-WatchEod` | **tắt** | Giám sát luôn Ⓐ EOD live daemon. Mặc định tắt vì AmiX cấp EOD cho AmiBroker; gateway vẫn phục vụ EOD qua API |

> Muốn watchdog giám sát cả EOD daemon thì thêm `-WatchEod` vào cuối `-Argument` ở trên
> (sau đường dẫn `watchdog.ps1`), rồi đăng ký lại task.
>
> Chỉ muốn **bật lúc đăng nhập, không tự hồi phục**: tạo shortcut `start_daemon.ps1` vào
> `shell:startup` là đủ — nhưng mất phần tự bật lại khi tiến trình chết.

---

## [4] Cách C — Linux native (systemd)

```bash
git clone https://github.com/trieuvan-s/market-data-service && cd market-data-service
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e .                                  # BẮT BUỘC -e . để có lệnh mds-*
cp .env.example .env                              # rồi sửa .env theo máy (tuỳ chọn)

# vnstock (tuỳ chọn) — PHẢI có extra-index, nếu không pip lấy 4.x đã hết hạn license
pip install -e ".[fa-vnstock]" --extra-index-url https://vnstocks.com/api/packages

mkdir -p ~/.mds && cp /path/tcbs_tokens.json ~/.mds/
```
`/etc/systemd/system/market-data.service`:
```ini
[Unit]
Description=market-data-service
After=network-online.target
[Service]
WorkingDirectory=/opt/market-data-service
Environment=PYTHONPATH=/opt/market-data-service/src
Environment=VNSTOCK_DISABLE_GLOBAL_AGENT=1
Environment=VNSTOCK_DISABLE_AGENT_SETUP=1
Environment=VNSTOCK_TELEMETRY=off
Environment=MDS_PROVIDERS=vndirect,ssi,vnstock
ExecStart=/opt/market-data-service/.venv/bin/uvicorn market_data.api:app --host 0.0.0.0 --port 8000
Restart=always
[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl enable --now market-data
```

---

## [5] Checklist verify sau deploy

```bash
curl -s http://<host>:8000/health
```
- [ ] `"status":"ok"` và `routing.eod.providers` có nguồn mong muốn
- [ ] `"fa":{"authenticated":true}`  → TCBS token OK
- [ ] `GET /v1/indicators/FPT` trả đủ `ma*/ema*/rsi14/macd/adx14/stoch_k`
- [ ] `GET /v1/fa/ratios/FPT` trả `result:[...]` (không phải `{raw:...}` → nếu raw = token hỏng)
- [ ] `GET /v1/fa/ratios/FPT?source=vnstock` trả `_source:"vnstock"` (dự phòng OK)

**Nếu dùng Ⓐ EOD live daemon (thay Metakit) — verify AN TOÀN trước khi bật auto-import
trên DB thật** (chỉ dùng mã ảo, không đụng dữ liệu thật, cần Windows + pywin32):
```powershell
python surfaces\amibroker\verify_ole_import.py --db "E:\Fireant_Database\AmiBroker"
```
- [ ] In ra `[HOÀN TẤT] ... KHÔNG đụng mã thật nào` và giá đọc-lại khớp giá đã ghi
- [ ] (một lần, thủ công) thử `--only <1 mã thật> --auto-import 1`, mở AmiBroker kiểm tra
  chart mã đó trước khi bật auto-import cho toàn bộ universe
- [ ] Symbol test để lại trong DB (nếu có, rỗng 0 dòng) không ảnh hưởng gì — xoá tuỳ ý qua
  GUI AmiBroker: chuột phải mã → *Delete Symbol* (OLE của AmiBroker không hỗ trợ xoá tự động)

---

## [6] Vận hành

| Việc | Cách |
|---|---|
| Xem log | Docker: `docker compose logs -f` · Windows: `logs\daemon.log` · Linux: `journalctl -u market-data -f` |
| Watchdog (Windows, task `market-data-api`) — xem trạng thái | `Get-ScheduledTaskInfo market-data-api` · `logs\watchdog.log` (chỉ ghi khi trạng thái ĐỔI) · `logs\gateway_status.json`. Đăng ký/tắt: mục **[3.1]** |
| Tắt hẳn gateway trên Windows | `Disable-ScheduledTask market-data-api` **rồi** `stop_daemon.ps1` — bỏ bước đầu thì watchdog bật lại trong ≤ 5 phút |
| Token hết hạn 8h | **Tự refresh**, không cần làm gì |
| `fa.authenticated=false` hoặc FA trả `{raw:401}` sau refresh | refresh_token đã chết → chạy lại `mds-tcbs-login`, thay token file, restart |
| Đổi nguồn giá | sửa `MDS_PROVIDERS` rồi restart |
| Tắt vnstock fallback | `MDS_FA_AUTO_FALLBACK=0` |
| Ⓐ EOD daemon (MẶC ĐỊNH TẮT từ 2026-11-04: AmiX cấp EOD cho AmiBroker; task `market-data-eod-daemon` đã Disable, watchdog chỉ giám sát nó khi có `-WatchEod`). Gateway vẫn phục vụ EOD qua `/v1/ohlcv`, `/v1/data`, `/v1/export/amibroker` — không phụ thuộc daemon. Bật lại: `Enable-ScheduledTask market-data-eod-daemon` | xem log / tắt | `logs\eod_daemon.log` · `stop_eod_daemon.ps1` |
| Ⓐ EOD daemon: bật tự nạp AmiBroker | `start_eod_daemon.ps1 -AutoImport 1 -DbPath "..."` (làm [5] trước) |

---

## [7] Sự cố thường gặp

| Triệu chứng | Nguyên nhân | Xử lý |
|---|---|---|
| FA trả `{"raw":"...401..."}` | Token hết hạn/không hợp lệ | Đợi tự refresh; nếu vẫn → `mds-tcbs-login` lại |
| FA tự nhảy sang `_source:vnstock` | TCBS lỗi + auto-fallback bật | Kiểm token TCBS; hoặc chấp nhận dữ liệu vnstock |
| `pip install vnstock` fail (numpy) | Python 3.14 | Dùng Python ≤3.13 / Docker |
| Xuất hiện `~/.claude/CLAUDE.md` lạ | vnai chưa bị chặn | Set `VNSTOCK_DISABLE_*`; xoá file; chạy vnstock trong Docker |
| `/v1/intraday` trả 503 | Chưa có key SSI/DNSE | Điền `MDS_SSI_*`/`MDS_DNSE_*` (tính năng chưa bật) |
| Giá AmiBroker sai 1000 lần | Lệch đơn vị | `--multiplier 1000` / `MDS_PRICE_MULTIPLIER=1000` |
| clone repo bị từ chối | Repo private | Dùng PAT/deploy key |
| `verify_ole_import.py` báo thiếu pywin32 | Chưa cài `pywin32` | `pip install pywin32` (chỉ cần cho công cụ verify này, Windows) |
| Ⓐ daemon: `Thị trường đang ĐÓNG cửa` khi tưởng đang giờ giao dịch | Sai múi giờ server | Set TZ server = Asia/Ho_Chi_Minh (mục [0].3) hoặc kiểm `MDS_EOD_*_OPEN/CLOSE` |
| Symbol test (vd `MDSTEST`) còn trong AmiBroker sau verify | OLE AmiBroker không hỗ trợ xoá symbol tự động | Vô hại (0 dòng dữ liệu); xoá tuỳ ý qua GUI: chuột phải → Delete Symbol |

---

## [8] Thông báo cho Hermes-Lead / DeepSeek worker

Đưa cho worker khối cấu hình (worker chỉ gọi HTTP, KHÔNG đụng OAuth):

```
SERVICE_BASE_URL = http://<host>:8000
Kiểm tra sẵn sàng:  GET /health  -> {"fa":{"authenticated":true}}
TA:   GET /v1/indicators/{symbol}?days=400
FA:   GET /v1/fa/{overview,ratios,income,balance,cashflow,rating}/{symbol}
Giá:  GET /v1/data?symbol={symbol}&intent=eod&days=40
Lỗi:  503=TCBS chưa login · 502=lỗi TCBS tạm thời (thử ?source=vnstock) · 404=không có dữ liệu
```

Tool-spec JSON đầy đủ + client Python + prompt mẫu: **[technical-agent.md](technical-agent.md)**.

---

## [9] Checklist bảo mật

- [ ] Token file quyền hạn chế (chỉ user chạy service đọc được), KHÔNG trong repo
- [ ] `VNSTOCK_DISABLE_*` đã set (không để vnai ghi HOME)
- [ ] Chỉ **1 instance** dùng 1 token TCBS
- [ ] Nếu mở API ra mạng: đặt sau reverse-proxy + auth/firewall (API hiện không có auth riêng)
- [ ] Không log/echo nội dung token
