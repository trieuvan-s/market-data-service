"""FA service — orchestrate TCBS bridge cho Technical agent.

- Tự chọn biến thể Bank/NonBank theo companyType (NH = ngân hàng).
- Cache TTL (FA đổi theo quý) để né rate-limit + giảm gọi TCBS (nhất là khi có
  refresh-token rotation).
Worker chỉ gọi REST /v1/fa/* — không đụng OAuth.
"""
from __future__ import annotations

import time
from typing import Any, Optional

from .config import settings
from .providers.fa.tcbs_mcp import TCBSBridge


class _TTLCache:
    def __init__(self, ttl: int) -> None:
        self.ttl = ttl
        self._d: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        v = self._d.get(key)
        if not v:
            return None
        ts, val = v
        if time.time() - ts > self.ttl:
            self._d.pop(key, None)
            return None
        return val

    def set(self, key: str, val: Any) -> None:
        self._d[key] = (time.time(), val)


class FAService:
    def __init__(self) -> None:
        self._bridge = TCBSBridge()
        self._cache = _TTLCache(settings.fa_cache_ttl)

    # ----- trạng thái -----
    def token_present(self) -> bool:
        """Sync: có token đã lưu chưa (dùng cho /health)."""
        return bool(self._bridge.storage._data.get("tokens"))

    # ----- helper -----
    async def _tool(self, name: str, args: dict, cache_key: str) -> Any:
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        result = await self._bridge.call_tool(name, args)
        self._cache.set(cache_key, result)
        return result

    async def _is_bank(self, symbol: str) -> bool:
        ov = await self.overview(symbol)
        return isinstance(ov, dict) and ov.get("companyType") == "NH"

    def _vnstock(self, symbol: str, kind: str, period: str) -> Any:
        """Nguồn phụ vnstock (shape khác TCBS -> bọc nhãn _source)."""
        from .providers.fa import vnstock_provider as vns
        if not vns.available():
            raise RuntimeError("vnstock chưa cài (pip install .[fa-vnstock] trên Python <=3.13)")
        data = vns.fa(symbol, kind, period)
        return {"_source": "vnstock", "symbol": symbol.upper(), "kind": kind, "data": data}

    async def _statement(self, kind: str, symbol: str, period: str,
                         from_year: Optional[int]) -> Any:
        symbol = symbol.upper()
        yearly = 1 if period == "year" else 0
        bank = await self._is_bank(symbol)
        suffix = "ForBank" if bank else "ForNonBank"
        tool = f"tcinvest-get{kind}{suffix}"
        args: dict = {"ticker": symbol, "yearly": yearly}
        if from_year:
            args["fromYear"] = from_year
        return await self._tool(tool, args, f"{kind}:{symbol}:{yearly}:{from_year}")

    # ----- public (source="tcbs" chính, "vnstock" phụ) -----
    async def overview(self, symbol: str, source: str = "tcbs") -> Any:
        symbol = symbol.upper()
        if source == "vnstock":
            return self._vnstock(symbol, "overview", "year")
        return await self._tool("tcinvest-getTickerOverview", {"ticker": symbol},
                                f"ov:{symbol}")

    async def ratios(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "ratio", period)
        return await self._statement("FinancialRatio", symbol, period, from_year)

    async def income(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "income", period)
        return await self._statement("IncomeStatement", symbol, period, from_year)

    async def balance(self, symbol: str, period: str = "year",
                      from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "balance", period)
        return await self._statement("BalanceSheet", symbol, period, from_year)

    async def cashflow(self, symbol: str, period: str = "year",
                       from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "cashflow", period)
        return await self._statement("CashFlow", symbol, period, from_year)

    async def rating(self, symbol: str, ftype: str = "TICKER") -> Any:
        symbol = symbol.upper()
        return await self._tool("tcinvest-getGeneralRating",
                                {"ticker": symbol, "fType": ftype},
                                f"rating:{symbol}:{ftype}")


_svc: Optional[FAService] = None


def get_fa_service() -> FAService:
    global _svc
    if _svc is None:
        _svc = FAService()
    return _svc
