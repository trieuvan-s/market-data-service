"""Runtime configuration, entirely env-driven so the service deploys anywhere."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

_ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv_files() -> None:
    """Tự đọc file cấu hình KEY=VALUE (không cần thư viện `dotenv`).

    Cần thiết cho bản đóng gói .exe (PyInstaller) — người dùng cuối chạy exe trực
    tiếp, không có shell/venv để `set` biến môi trường. Ưu tiên biến môi trường OS
    thật (không ghi đè nếu đã có); nạp theo thứ tự, file sau không ghi đè file trước:
      1. `settings.env` cạnh file .exe đang chạy (bản đóng gói)
      2. `.env` ở gốc repo (bản chạy từ source, dev)
    """
    candidates = []
    if getattr(sys, "frozen", False):  # đang chạy dưới dạng .exe (PyInstaller)
        candidates.append(Path(sys.executable).resolve().parent / "settings.env")
    candidates.append(Path.cwd() / "settings.env")
    candidates.append(Path.cwd() / ".env")
    candidates.append(_ROOT / "settings.env")
    candidates.append(_ROOT / ".env")

    for path in candidates:
        if not path.is_file():
            continue
        try:
            for raw in path.read_text(encoding="utf-8-sig").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key, val = key.strip(), val.strip().strip('"').strip("'")
                if key:
                    os.environ.setdefault(key, val)
        except OSError:
            continue  # file không đọc được -> bỏ qua, không chặn khởi động


def _add_vnstock_addon_to_path() -> None:
    """Bản đóng gói .exe không bundle sẵn vnstock (giữ nhẹ). Nếu người dùng chọn cài
    thêm lúc setup, installer `pip install --target=<exe_dir>\\vnstock_addon vnstock`
    vào một thư mục RIÊNG cạnh exe. Ở đây chỉ cần thêm thư mục đó vào sys.path để
    `import vnstock` (vốn đã lazy-import trong vnstock_provider.py) tìm thấy được."""
    if getattr(sys, "frozen", False):
        addon = Path(sys.executable).resolve().parent / "vnstock_addon"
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
    symbols_file: str = _get("MDS_SYMBOLS_FILE", str(_ROOT / "symbols" / "all.txt"))

    # --- AmiBroker export ---
    # 1.0 => giá theo nghìn đồng (VNDirect gốc). 1000 => đồng. Khớp DB của bạn.
    price_multiplier: float = float(_get("MDS_PRICE_MULTIPLIER", "1.0"))
    export_dir: str = _get("MDS_EXPORT_DIR", str(_ROOT / "export"))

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
    # Tự chuyển vnstock khi TCBS lỗi/chưa login (FA). 1=bật.
    fa_auto_fallback: bool = _get("MDS_FA_AUTO_FALLBACK", "1") == "1"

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
