# PACKAGING — Đóng gói installer (.exe) cho market-data-service

Dành cho việc build lại installer khi có thay đổi code. Người dùng cuối (Hermes/team
khác) chỉ cần chạy file `market-data-service-setup.exe` — không cần đọc file này.

## Toolchain (verify 1 lần)
```powershell
py -3.12 -m venv .venv312   # nếu chưa có
.venv312\Scripts\pip install -r requirements.txt pyinstaller
winget install -e --id JRSoftware.InnoSetup
```
ISCC.exe (Inno Setup compiler) thường cài per-user tại:
`%LocalAppData%\Programs\Inno Setup 6\ISCC.exe`

## Cấu trúc `packaging/`
```
packaging/
  build_exes.ps1              # build 4 file .exe bằng PyInstaller (onedir)
  entry/mds_tcbs_login_entry.py
  vnstock_addon/install_vnstock_addon.ps1   # cài vnstock lúc SETUP (không bundle sẵn)
  innosetup/
    setup.iss                 # script Inno Setup chính — 3 component
    bat/*.bat                 # start/stop API, EOD daemon, tcbs_login, verify_ole
    notes/HUONG_DAN_*.txt     # hướng dẫn hiện sau khi cài (theo component)
    Output/market-data-service-setup.exe   # kết quả build (không commit)
  dist/                       # output PyInstaller (không commit)
```

## Build lại installer (2 bước)
```powershell
# 1) Build 4 exe (MarketDataAPI, MdsTcbsLogin, MarketDataEODDaemon, MdsVerifyOle)
powershell -ExecutionPolicy Bypass -File packaging\build_exes.ps1

# 2) Build installer từ 4 exe đó
& "$env:LocalAppData\Programs\Inno Setup 6\ISCC.exe" packaging\innosetup\setup.iss
# -> packaging\innosetup\Output\market-data-service-setup.exe
```

## Component & cơ chế (quan trọng khi sửa)

| Component | Nội dung | Cần Internet lúc cài? |
|---|---|---|
| `api` | `MarketDataAPI.exe` + `MdsTcbsLogin.exe` + bat wrapper | Không |
| `eod` | `MarketDataEODDaemon.exe` + `MdsVerifyOle.exe` + bat wrapper | Không |
| `vnstock` | Chỉ 1 script PowerShell nhỏ trong installer — **tải vnstock thật từ PyPI lúc setup** | **Có** (~150-250MB) |

**Vì sao vnstock không bundle sẵn:** file `.exe` đã đóng gói (PyInstaller) không thể
`pip install` thêm gói vào chính nó lúc chạy — giới hạn cứng của công nghệ đóng gói.
Cách giải quyết: `install_vnstock_addon.ps1` tải **Python "embeddable"** (chỉ giải nén,
không đụng registry/Python đã cài trên máy) + bootstrap `pip` + `pip install --target`
vào thư mục `vnstock_addon` cạnh `MarketDataAPI.exe`. App tự thêm thư mục đó vào
`sys.path` lúc khởi động (`config.py::_add_vnstock_addon_to_path`).

**Đã verify:** gói cài bởi Python embeddable 3.12 **dùng được** bởi exe build từ một
Python 3.12 khác (cùng ABI CPython 3.12 win_amd64) — không cần Python embeddable và
Python build phải là "cùng một bản cài".

## ⚠️ 3 lỗi thật đã gặp khi đóng gói (đã sửa, đừng lặp lại)

1. **`__file__` bên trong exe PyInstaller trỏ vào `_internal/`, KHÁC thư mục chứa
   `.exe`.** Mọi đường dẫn mặc định phải phân loại: tài nguyên đóng gói sẵn (đọc từ
   `sys._MEIPASS`) vs config/output (đặt cạnh `.exe` qua `sys.executable`). Xem
   `config.py` (`_BUNDLE_DIR` / `_EXE_DIR`).
2. **`uvicorn.run("market_data.api:app", ...)` dùng chuỗi** — PyInstaller phân tích
   tĩnh không thấy được, gây `ModuleNotFoundError`. Phải import module/app **object**
   trực tiếp rồi truyền cho `uvicorn.run(app, ...)`.
3. **File `.bat` chứa dấu tiếng Việt (ộ, ậ, ớ...) bị `cmd.exe` parse sai** (ra lỗi
   `'_api.bat' is not recognized` hoặc các mảnh ký tự lạ). Toàn bộ `.bat`/`.ps1` trong
   repo dùng ASCII không dấu — giữ nguyên quy ước này.

## Test sau khi build (checklist)
```powershell
packaging\innosetup\Output\market-data-service-setup.exe
```
- [ ] Cài thử **chỉ API**, **chỉ EOD**, **cả hai + vnstock** — mỗi lần cài vào thư mục
  khác nhau hoặc gỡ cài giữa các lần test
- [ ] Sau cài "chỉ API": `start_api.bat` → `curl http://localhost:8000/health` → 200
- [ ] Sau cài "chỉ EOD": `start_eod_daemon.bat` → xem `logs\eod.log` có dòng khởi động
- [ ] Nếu chọn `vnstock`: sau cài, gọi `/v1/fa/ratios/FPT?source=vnstock` → trả
  `_source:"vnstock"`
- [ ] `verify_ole.bat` chạy được với DB AmiBroker thật (mã ảo, an toàn)
- [ ] Gỡ cài (`unins000.exe` / Control Panel) — dừng service đang chạy, xoá sạch thư mục
