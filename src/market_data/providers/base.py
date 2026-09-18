"""Provider interface."""
from __future__ import annotations

from typing import List, Optional, Protocol

import requests

from ..models import Bar


class Provider(Protocol):
    name: str

    def fetch(self, session: "requests.Session", symbol: str, frm: int, to: int,
              resolution: str) -> Optional[List[Bar]]:
        """Return bars, or None if this provider has no data for the symbol."""
        ...


def parse_udf(payload: dict) -> Optional[List[Bar]]:
    """Parse TradingView UDF-style payload {s,t,o,h,l,c,v} -> list[Bar]."""
    if not isinstance(payload, dict):
        return None
    status = payload.get("s")
    if status not in (None, "ok") and "t" not in payload:
        return None
    t = payload.get("t") or []
    if not t:
        return None
    o = payload.get("o", [])
    h = payload.get("h", [])
    low = payload.get("l", [])
    c = payload.get("c", [])
    v = payload.get("v", [])
    bars: List[Bar] = []
    for i in range(len(t)):
        try:
            bars.append(Bar.from_udf(
                t[i], o[i], h[i], low[i], c[i],
                v[i] if i < len(v) else 0,
            ))
        except (IndexError, TypeError, ValueError):
            continue
    return bars or None
