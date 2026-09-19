"""HTTP client + CLI để technical-agent (hoặc bất kỳ script nào) lấy dữ liệu.

Dùng như thư viện:
    from market_data.client import MarketDataClient
    c = MarketDataClient("http://localhost:8000")
    snap = c.indicators("FPT")          # dict chỉ báo
    print(snap["ema50"], snap["rsi14"])

Dùng như CLI (cho agent shell-out):
    mds-indicators FPT VCB MSN --days 400
    python -m market_data.client FPT --url http://localhost:8000
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List, Optional

import requests


class MarketDataClient:
    def __init__(self, base_url: str = "http://localhost:8000", timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._s = requests.Session()

    def _get(self, path: str, **params) -> Any:
        r = self._s.get(f"{self.base_url}{path}", params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def health(self) -> Dict[str, Any]:
        return self._get("/health")

    def symbols(self) -> List[str]:
        return self._get("/v1/symbols")["symbols"]

    def ohlcv(self, symbol: str, days: int = 40, resolution: str = "D") -> Dict[str, Any]:
        return self._get(f"/v1/ohlcv/{symbol.upper()}", days=days, resolution=resolution)

    def indicators(self, symbol: str, days: int = 400) -> Dict[str, Any]:
        """Snapshot chỉ báo kỹ thuật: MA/EMA(10..200), RSI, MACD, Bollinger, ATR..."""
        return self._get(f"/v1/indicators/{symbol.upper()}", days=days)

    # ----- Fundamental (nguồn TCBS qua bridge; source="vnstock" để dùng nguồn phụ) -----
    def fa_overview(self, symbol: str, source: str = "tcbs") -> Dict[str, Any]:
        return self._get(f"/v1/fa/overview/{symbol.upper()}", source=source)

    def fa_ratios(self, symbol: str, period: str = "year",
                  from_year: int = 0, source: str = "tcbs") -> Any:
        return self._get(f"/v1/fa/ratios/{symbol.upper()}",
                         period=period, from_year=from_year, source=source)

    def fa_income(self, symbol: str, period: str = "year", from_year: int = 0) -> Any:
        return self._get(f"/v1/fa/income/{symbol.upper()}", period=period, from_year=from_year)

    def fa_balance(self, symbol: str, period: str = "year", from_year: int = 0) -> Any:
        return self._get(f"/v1/fa/balance/{symbol.upper()}", period=period, from_year=from_year)

    def fa_cashflow(self, symbol: str, period: str = "year", from_year: int = 0) -> Any:
        return self._get(f"/v1/fa/cashflow/{symbol.upper()}", period=period, from_year=from_year)

    def fa_rating(self, symbol: str, ftype: str = "TICKER") -> Dict[str, Any]:
        return self._get(f"/v1/fa/rating/{symbol.upper()}", ftype=ftype)

    def analysis_packet(self, symbol: str) -> Dict[str, Any]:
        """Gói dữ liệu hợp nhất TA + FA cho Technical agent (1 lần lấy đủ)."""
        symbol = symbol.upper()
        packet: Dict[str, Any] = {"symbol": symbol}
        try:
            packet["technical"] = self.indicators(symbol)
        except Exception as e:  # noqa: BLE001
            packet["technical_error"] = str(e)
        for key, fn in (("overview", self.fa_overview), ("rating", self.fa_rating)):
            try:
                packet[key] = fn(symbol)
            except Exception as e:  # noqa: BLE001
                packet[f"{key}_error"] = str(e)
        try:
            r = self.fa_ratios(symbol, period="quarter")
            rows = r.get("result", r) if isinstance(r, dict) else r
            packet["ratios_latest"] = rows[0] if isinstance(rows, list) and rows else rows
        except Exception as e:  # noqa: BLE001
            packet["ratios_error"] = str(e)
        return packet

    def indicators_many(self, symbols: List[str], days: int = 400,
                        ) -> Dict[str, Optional[Dict[str, Any]]]:
        out: Dict[str, Optional[Dict[str, Any]]] = {}
        for s in symbols:
            try:
                out[s.upper()] = self.indicators(s, days=days)
            except requests.HTTPError:
                out[s.upper()] = None
        return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mds-indicators",
                                 description="Lấy snapshot chỉ báo cho 1..n mã (JSON ra stdout)")
    ap.add_argument("symbols", nargs="+", help="vd: FPT VCB MSN")
    ap.add_argument("--url", default="http://localhost:8000", help="địa chỉ service")
    ap.add_argument("--days", type=int, default=400)
    ap.add_argument("--pretty", action="store_true")
    args = ap.parse_args(argv)

    c = MarketDataClient(args.url)
    result = c.indicators_many(args.symbols, days=args.days)
    print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if any(v for v in result.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
