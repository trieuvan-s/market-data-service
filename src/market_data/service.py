"""Core market-data service: fetch with provider fallback, in-memory caching."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple

import requests

from .config import settings
from .models import Bar
from .providers import get_providers


class MarketDataService:
    def __init__(self) -> None:
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": settings.user_agent,
                                      "Accept": "application/json, text/plain, */*"})
        # attach timeout so providers can read it off the session
        self._session.request_timeout = settings.http_timeout  # type: ignore[attr-defined]
        self._providers = get_providers(settings.provider_order)
        if not self._providers:
            raise RuntimeError(f"No valid providers in MDS_PROVIDERS={settings.provider_order}")

    # ----- symbol universe -----
    def symbols(self) -> List[str]:
        return settings.load_symbols()

    # ----- single symbol -----
    def get_ohlcv(self, symbol: str, days: int = 40, resolution: str = "D",
                  ) -> Tuple[Optional[List[Bar]], str]:
        symbol = symbol.strip().upper()
        to = int(time.time())
        frm = to - days * 86400
        for provider in self._providers:
            for attempt in range(settings.http_retries + 1):
                try:
                    bars = provider.fetch(self._session, symbol, frm, to, resolution)
                    if bars:
                        return bars, provider.name
                    break  # provider reachable but no data -> try next provider
                except requests.RequestException:
                    if attempt >= settings.http_retries:
                        break
                    time.sleep(0.4 * (attempt + 1))
        return None, "-"

    # ----- batch (used by the AmiBroker exporter) -----
    def get_many(self, symbols: List[str], days: int = 40, resolution: str = "D",
                 ) -> Dict[str, Tuple[Optional[List[Bar]], str]]:
        result: Dict[str, Tuple[Optional[List[Bar]], str]] = {}
        with ThreadPoolExecutor(max_workers=settings.max_workers) as ex:
            futs = {ex.submit(self.get_ohlcv, s, days, resolution): s for s in symbols}
            for fut in futs:
                s = futs[fut]
                try:
                    result[s] = fut.result()
                except Exception:  # noqa: BLE001
                    result[s] = (None, "ERR")
        return result


_service: Optional[MarketDataService] = None


def get_service() -> MarketDataService:
    global _service
    if _service is None:
        _service = MarketDataService()
    return _service
