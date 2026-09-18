"""VNDirect dchart provider (primary). Public, no auth. Verified working."""
from __future__ import annotations

from typing import List, Optional

import requests

from ..models import Bar
from .base import parse_udf

# VNDirect uses TradingView-style resolutions: D, W, M, and minutes (1,15,60...).
_RESMAP = {"D": "D", "1D": "D", "W": "W", "M": "M"}


class VNDirectProvider:
    name = "vndirect"
    capabilities = frozenset({"eod"})
    BASE = "https://dchart-api.vndirect.com.vn/dchart/history"

    def fetch(self, session: requests.Session, symbol: str, frm: int, to: int,
              resolution: str) -> Optional[List[Bar]]:
        res = _RESMAP.get(resolution.upper(), resolution)
        url = f"{self.BASE}?symbol={symbol}&resolution={res}&from={frm}&to={to}"
        r = session.get(url, timeout=session.request_timeout)  # type: ignore[attr-defined]
        if r.status_code != 200:
            return None
        try:
            return parse_udf(r.json())
        except ValueError:
            return None  # unknown symbol -> empty body
