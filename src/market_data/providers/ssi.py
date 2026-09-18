"""SSI iBoard provider (fallback). Public, no auth. Verified working."""
from __future__ import annotations

from typing import List, Optional

import requests

from ..models import Bar
from .base import parse_udf

_RESMAP = {"D": "1D", "1D": "1D", "W": "1W", "M": "1M"}


class SSIProvider:
    name = "ssi"
    capabilities = frozenset({"eod"})
    BASE = "https://iboard-api.ssi.com.vn/statistics/charts/history"
    EXTRA = {"Origin": "https://iboard.ssi.com.vn", "Referer": "https://iboard.ssi.com.vn/"}

    def fetch(self, session: requests.Session, symbol: str, frm: int, to: int,
              resolution: str) -> Optional[List[Bar]]:
        res = _RESMAP.get(resolution.upper(), "1D")
        url = f"{self.BASE}?resolution={res}&symbol={symbol}&from={frm}&to={to}"
        r = session.get(url, timeout=session.request_timeout, headers=self.EXTRA)  # type: ignore[attr-defined]
        if r.status_code != 200:
            return None
        try:
            j = r.json()
        except ValueError:
            return None
        data = j.get("data") if isinstance(j, dict) else j
        return parse_udf(data if isinstance(data, dict) else {})
