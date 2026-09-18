"""Runtime configuration, entirely env-driven so the service deploys anywhere."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List

_ROOT = Path(__file__).resolve().parents[2]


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

    # --- API ---
    api_title: str = "VN Market Data Service"
    api_version: str = "0.1.0"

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
