"""Runtime configuration, entirely env-driven so the service deploys anywhere."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

_ROOT = Path(__file__).resolve().parents[2]

# Bản đóng gói .exe (PyInstaller) có bố cục khác hẳn source tree, nên MỌI đường dẫn mặc
# định phải phân theo 3 loại — trộn lẫn sẽ vỡ khi frozen (đã xác nhận thực nghiệm: symbols
# mặc định "biến mất" nếu dùng _ROOT thẳng cho tài nguyên bundle):
#   1) Tài nguyên ĐÓNG GÓI SẴN, chỉ đọc (vd symbols/all.txt, import_amibroker.js)
#      -> frozen: sys._MEIPASS (nơi --add-data giải nén vào, dạng "<exe>/_internal/...")
#      -> dev:    _ROOT (chạy từ source)
#   2) Config NGƯỜI DÙNG TỰ CHỈNH (settings.env) -> luôn cạnh chính file .exe, dễ tìm/sửa
#   3) Output GHI RA lúc chạy (export/, logs/) -> cũng cạnh file .exe (không ghi vào
#      _internal — thư mục đó coi như chỉ-đọc, có thể bị ghi đè khi cập nhật bản cài)
if getattr(sys, "frozen", False):
    _BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    _EXE_DIR = Path(sys.executable).resolve().parent
else:
    _BUNDLE_DIR = _ROOT
    _EXE_DIR = _ROOT


def _read_env_text(path: Path) -> "str | None":
    """Đọc file cấu hình, thử lần lượt các encoding Windows hay sinh ra.

    Trên Windows PowerShell 5.1, `echo "X=Y" >> .env` ghi ra **UTF-16LE**, không phải
    UTF-8. Trước đây hàm này chỉ đọc utf-8-sig và chỉ bắt OSError, nên một dòng thêm
    bằng PowerShell làm UnicodeDecodeError thoát ra lúc import config -> TOÀN BỘ
    service không khởi động được (đã xảy ra thật 2026-10-28). Giờ tự nhận encoding;
    không nhận được thì bỏ qua file đó và cảnh báo, chứ không làm sập service.
    """
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):          # BOM UTF-16
        encodings = ("utf-16", "utf-8-sig")
    elif b"\x00" in data[:400]:                               # UTF-16LE không BOM
        encodings = ("utf-16-le", "utf-16", "utf-8-sig")
    else:
        encodings = ("utf-8-sig", "utf-16", "latin-1")
    for enc in encodings:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return None


def _load_dotenv_files() -> None:
    """Tự đọc file cấu hình KEY=VALUE (không cần thư viện `dotenv`).

    Cần thiết cho bản đóng gói .exe (PyInstaller) — người dùng cuối chạy exe trực
    tiếp, không có shell/venv để `set` biến môi trường. Ưu tiên biến môi trường OS
    thật (không ghi đè nếu đã có); nạp theo thứ tự, file sau không ghi đè file trước:
      1. `settings.env` cạnh file .exe đang chạy (bản đóng gói)
      2. `.env` ở gốc repo (bản chạy từ source, dev)
    """
    candidates = [
        _EXE_DIR / "settings.env",   # cạnh .exe khi đóng gói, = _ROOT khi chạy từ source
        Path.cwd() / "settings.env",
        Path.cwd() / ".env",
        _ROOT / "settings.env",
        _ROOT / ".env",
    ]

    for path in candidates:
        if not path.is_file():
            continue
        try:
            text = _read_env_text(path)
        except OSError:
            continue  # file không đọc được -> bỏ qua, không chặn khởi động
        if text is None:
            print(f"[mds] CẢNH BÁO: không đọc được {path} (encoding lạ) -> bỏ qua",
                  file=sys.stderr)
            continue
        for raw in text.splitlines():
            line = raw.strip().lstrip("﻿")
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip(), val.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, val)


def _add_vnstock_addon_to_path() -> None:
    """Bản đóng gói .exe không bundle sẵn vnstock (giữ nhẹ). Nếu người dùng chọn cài
    thêm lúc setup, installer `pip install --target=<exe_dir>\\vnstock_addon vnstock`
    vào một thư mục RIÊNG cạnh exe. Ở đây chỉ cần thêm thư mục đó vào sys.path để
    `import vnstock` (vốn đã lazy-import trong vnstock_provider.py) tìm thấy được."""
    addon = _EXE_DIR / "vnstock_addon"
    if addon.is_dir() and str(addon) not in sys.path:
        sys.path.insert(0, str(addon))
    extra = os.getenv("MDS_VNSTOCK_ADDON_PATH", "")
    if extra and extra not in sys.path and Path(extra).is_dir():
        sys.path.insert(0, extra)


_load_dotenv_files()
_add_vnstock_addon_to_path()


def _get(name: str, default: str) -> str:
    return os.getenv(name, default)


class Settings:
    # --- HTTP fetch behaviour ---
    http_timeout: int = int(_get("MDS_HTTP_TIMEOUT", "25"))
    http_retries: int = int(_get("MDS_HTTP_RETRIES", "2"))
    max_workers: int = int(_get("MDS_MAX_WORKERS", "8"))
    user_agent: str = _get(
        "MDS_USER_AGENT",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    )

    # Provider order (comma-separated). Verified working: vndirect, ssi.
    provider_order: List[str] = [
        p.strip() for p in _get("MDS_PROVIDERS", "vndirect,ssi").split(",") if p.strip()
    ]

    # --- Symbol universe ---
    # A newline/comma file listing tickers; falls back to bundled symbols/all.txt.
    # Tài nguyên đóng gói sẵn -> đọc từ _BUNDLE_DIR (đúng cả dev lẫn .exe đã đóng gói).
    symbols_file: str = _get("MDS_SYMBOLS_FILE", str(_BUNDLE_DIR / "symbols" / "all.txt"))

    # --- AmiBroker export ---
    # 1.0 => giá theo nghìn đồng (VNDirect gốc). 1000 => đồng. Khớp DB của bạn.
    price_multiplier: float = float(_get("MDS_PRICE_MULTIPLIER", "1.0"))
    # Output ghi ra lúc chạy -> cạnh .exe (_EXE_DIR), không ghi vào _internal.
    export_dir: str = _get("MDS_EXPORT_DIR", str(_EXE_DIR / "export"))

    # --- EOD live daemon (Ⓐ) — poll trong phiên, cập nhật nến ngày "sống" cho AmiBroker ---
    eod_poll_interval: int = int(_get("MDS_EOD_POLL_INTERVAL", "60"))     # giây, khi thị trường MỞ
    eod_idle_check: int = int(_get("MDS_EOD_IDLE_CHECK", "120"))         # giây, khi thị trường ĐÓNG (kiểm tra định kỳ, tránh ngủ quá lâu nếu giờ hệ thống/cấu hình thay đổi)
    eod_morning_open: str = _get("MDS_EOD_MORNING_OPEN", "09:00")
    eod_morning_close: str = _get("MDS_EOD_MORNING_CLOSE", "11:30")
    eod_afternoon_open: str = _get("MDS_EOD_AFTERNOON_OPEN", "13:00")
    eod_afternoon_close: str = _get("MDS_EOD_AFTERNOON_CLOSE", "15:00")   # bao gồm ATC + đệm
    eod_days: int = int(_get("MDS_EOD_DAYS", "5"))                       # số ngày kéo mỗi vòng (đủ nến hôm nay + liên tục qua cuối tuần)
    eod_auto_import: bool = _get("MDS_EOD_AUTO_IMPORT", "0") == "1"      # 1 = tự cscript import vào AmiBroker mỗi vòng
    eod_amibroker_db: str = _get("MDS_AMIBROKER_DB", "")                 # đường dẫn DB AmiBroker (rỗng = import vào DB đang mở)

    # --- Realtime / intraday (cần API KEY của tài khoản bạn) ---
    # Nhà cung cấp intraday: "ssi" (FastConnect Data) hoặc "dnse" (EntradeX).
    realtime_provider: str = _get("MDS_REALTIME_PROVIDER", "ssi")
    # SSI FastConnect Data
    ssi_consumer_id: str = _get("MDS_SSI_CONSUMER_ID", "")
    ssi_consumer_secret: str = _get("MDS_SSI_CONSUMER_SECRET", "")
    # DNSE EntradeX (JWT). Có thể dùng token sẵn hoặc user/pass.
    dnse_token: str = _get("MDS_DNSE_TOKEN", "")
    dnse_username: str = _get("MDS_DNSE_USERNAME", "")
    dnse_password: str = _get("MDS_DNSE_PASSWORD", "")

    def realtime_configured(self) -> bool:
        p = self.realtime_provider.lower()
        if p == "ssi":
            return bool(self.ssi_consumer_id and self.ssi_consumer_secret)
        if p == "dnse":
            return bool(self.dnse_token or (self.dnse_username and self.dnse_password))
        return False

    # --- TCBS FA bridge (MCP + OAuth) — nguồn FA chính cho Technical agent ---
    tcbs_mcp_url: str = _get("MDS_TCBS_MCP_URL", "https://mcp.tcbs.com.vn/mcp/tcinvest/")
    tcbs_token_file: str = _get("MDS_TCBS_TOKEN_FILE",
                                str(Path.home() / ".mds" / "tcbs_tokens.json"))
    # OAuth gateway của TCBS (client dùng chung + callback cố định — xác minh 2026-09-19).
    # Bootstrap kiểu OOB: mở authorize ở trình duyệt bất kỳ, dán URL callback lại.
    tcbs_authorize_url: str = _get("MDS_TCBS_AUTHORIZE_URL",
                                   "https://mcp.tcbs.com.vn/tcinvest/authorize")
    tcbs_token_url: str = _get("MDS_TCBS_TOKEN_URL",
                               "https://mcp.tcbs.com.vn/tcinvest/token")
    tcbs_callback_url: str = _get("MDS_TCBS_CALLBACK_URL",
                                  "https://mcp.tcbs.com.vn/callback")
    tcbs_client_id: str = _get("MDS_TCBS_CLIENT_ID", "tcinvest")
    tcbs_client_secret: str = _get("MDS_TCBS_CLIENT_SECRET", "dummy")
    fa_cache_ttl: int = int(_get("MDS_FA_CACHE_TTL", "21600"))  # 6h; FA đổi theo quý
    market_cache_ttl: int = int(_get("MDS_MARKET_CACHE_TTL", "60"))  # market/sector: đổi liên tục trong phiên
    # Nguồn market/sector: derived (tự tính từ VNDirect/SSI, mặc định) | tcbs | auto (tcbs -> derived)
    market_source: str = _get("MDS_MARKET_SOURCE", "derived").lower()
    market_cache_dir: str = _get("MDS_MARKET_CACHE_DIR", str(_EXE_DIR / "data" / "market"))
    fa_cache_dir: str = _get("MDS_FA_CACHE_DIR", str(_EXE_DIR / "data" / "fa"))   # bảng tên chỉ tiêu BCTC (VNDirect)
    # Tự chuyển vnstock khi TCBS lỗi/chưa login (FA). 1=bật.
    fa_auto_fallback: bool = _get("MDS_FA_AUTO_FALLBACK", "1") == "1"

    # --- Thị trường THẾ GIỚI (Mỹ/Hàn/Nhật/Trung) — nguồn công khai, không key ---
    # Giá đổi liên tục trong phiên -> cache ngắn; vĩ mô theo tháng/năm -> cache dài.
    world_price_cache_ttl: int = int(_get("MDS_WORLD_PRICE_CACHE_TTL", "60"))
    world_macro_cache_ttl: int = int(_get("MDS_WORLD_MACRO_CACHE_TTL", "21600"))  # 6h
    world_max_batch: int = int(_get("MDS_WORLD_MAX_BATCH", "20"))
    # SEC BẮT BUỘC User-Agent kèm EMAIL LIÊN HỆ THẬT (đã kiểm chứng 2026-10-27: email
    # dạng @localhost hoặc UA trình duyệt -> 403). Không có mặc định hợp lệ nào đặt hộ
    # được, nên để rỗng; /v1/world/sec/* sẽ trả 503 kèm hướng dẫn tới khi bạn đặt:
    #   MDS_SEC_USER_AGENT=market-data-service/1.0 (ten-ban@email.com)
    sec_user_agent: str = _get("MDS_SEC_USER_AGENT", "")
    # FRED: tuỳ chọn, chỉ cần nếu muốn /v1/policy/us/fred/* (key miễn phí).
    fred_api_key: str = _get("MDS_FRED_API_KEY", "")

    # --- Health / readiness (self-check nguồn phụ thuộc) ---
    # Chu kỳ tự kiểm tra các nguồn (giây). 0 = tắt vòng lặp, chỉ kiểm khi có request.
    health_check_interval: int = int(_get("MDS_HEALTH_CHECK_INTERVAL", "300"))
    # Timeout RIÊNG cho probe — ngắn hơn http_timeout để /health/* không bị treo lâu.
    health_probe_timeout: int = int(_get("MDS_HEALTH_PROBE_TIMEOUT", "8"))
    # Mã dùng để probe nguồn giá VN (phải là mã luôn có dữ liệu).
    health_probe_symbol: str = _get("MDS_HEALTH_PROBE_SYMBOL", "FPT")

    # --- API ---
    api_title: str = "VN Market Data Service"
    api_version: str = "1.0.0"

    def load_symbols(self) -> List[str]:
        p = Path(self.symbols_file)
        if not p.exists():
            return []
        raw = p.read_text(encoding="utf-8")
        out, seen = [], set()
        for tok in raw.replace(",", "\n").split("\n"):
            s = tok.strip().upper()
            if s and not s.startswith("#") and s not in seen:
                seen.add(s)
                out.append(s)
        return out


settings = Settings()
