"""DataRouter — một cửa chọn nguồn theo *intent* (mục đích công việc).

    from market_data.router import DataRouter
    r = DataRouter()
    bars, src = r.get("eod", "FPT", days=400)          # -> VNDirect/SSI công khai
    bars, src = r.get("intraday", "VN30F2M", days=1)    # -> SSI/DNSE (cần key)

Ba mặt phẳng:
  - eod                : dữ liệu ngày (bulk, miễn phí) -> feed AmiBroker + PTKT
  - intraday/realtime  : nến/giá trong phiên -> trading bot (cần API key)
  - fa                 : phân tích cơ bản -> KHÔNG ở đây; do TCBS MCP đảm nhận
                         (agent gọi trực tiếp, hoặc bridge MCP->REST riêng)
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from .models import Bar
from .realtime import RealtimeNotConfigured, get_realtime_provider
from .service import get_service

EOD = "eod"
INTRADAY = "intraday"
REALTIME = "realtime"

_KNOWN = {EOD, INTRADAY, REALTIME}


class DataRouter:
    def get(self, intent: str, symbol: str, days: int = 40,
            resolution: str = "D") -> Tuple[Optional[List[Bar]], str]:
        intent = intent.lower()
        if intent == EOD:
            return get_service().get_ohlcv(symbol, days=days, resolution=resolution)
        if intent in (INTRADAY, REALTIME):
            provider = get_realtime_provider()   # raise RealtimeNotConfigured nếu thiếu key
            res = resolution if resolution != "D" else "1"
            import time
            to = int(time.time())
            frm = to - days * 86400
            return provider.get_intraday(symbol.upper(), res, frm, to), provider.name
        raise ValueError(f"intent không hỗ trợ: {intent} (dùng: {sorted(_KNOWN)})")


def describe() -> dict:
    """Bản đồ intent -> nguồn khả dụng (cho /health và tài liệu)."""
    from .config import settings
    from .providers import get_providers
    eod = [p.name for p in get_providers(settings.provider_order)]
    try:
        rt_ready = settings.realtime_configured()
    except Exception:  # noqa: BLE001
        rt_ready = False
    return {
        "eod": {"providers": eod, "auth": False},
        "intraday/realtime": {"provider": settings.realtime_provider,
                              "auth": True, "ready": rt_ready},
        "fa": {"provider": "tcbs-mcp", "note": "agent gọi trực tiếp / bridge riêng"},
    }
