"""FA service — orchestrate TCBS bridge cho Technical agent.

- Tự chọn biến thể Bank/NonBank theo companyType (NH = ngân hàng).
- Cache TTL (FA đổi theo quý) để né rate-limit + giảm gọi TCBS (nhất là khi có
  refresh-token rotation).
Worker chỉ gọi REST /v1/fa/* — không đụng OAuth.
"""
from __future__ import annotations

import asyncio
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
        expiry, val = v
        if time.time() > expiry:
            self._d.pop(key, None)
            return None
        return val

    def set(self, key: str, val: Any, ttl: Optional[int] = None) -> None:
        self._d[key] = (time.time() + (self.ttl if ttl is None else ttl), val)


class FAService:
    def __init__(self) -> None:
        self._bridge = TCBSBridge()
        self._cache = _TTLCache(settings.fa_cache_ttl)

    # ----- trạng thái -----
    def token_present(self) -> bool:
        """Sync: có token đã lưu chưa (dùng cho /health)."""
        return bool(self._bridge.storage._data.get("tokens"))

    # ----- helper -----
    async def _tool(self, name: str, args: dict, cache_key: str,
                    ttl: Optional[int] = None) -> Any:
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        result = await self._bridge.call_tool(name, args)
        self._cache.set(cache_key, result, ttl)
        return result

    async def _is_bank(self, symbol: str) -> bool:
        # Dùng TCBS trực tiếp (không fallback) để định tuyến ForBank/ForNonBank chuẩn.
        try:
            ov = await self._tool("tcinvest-getTickerOverview",
                                  {"ticker": symbol.upper()}, f"ov:{symbol.upper()}")
            return isinstance(ov, dict) and ov.get("companyType") == "NH"
        except Exception:  # noqa: BLE001 - TCBS lỗi -> coi non-bank; statement sẽ tự fallback
            return False

    def _vnstock(self, symbol: str, kind: str, period: str) -> Any:
        """Nguồn phụ vnstock (shape khác TCBS -> bọc nhãn _source)."""
        from .providers.fa import vnstock_provider as vns
        if not vns.available():
            raise RuntimeError("vnstock chưa cài (pip install .[fa-vnstock] trên Python <=3.13)")
        data = vns.fa(symbol, kind, period)
        return {"_source": "vnstock", "symbol": symbol.upper(), "kind": kind, "data": data}

    def _vndirect(self, symbol: str, kind: str, period: str, from_year: Optional[int]) -> Any:
        """Nguồn VNDirect finfo: BCTC + chỉ tiêu tự tính, không cần khoá. kind: income|balance|cashflow|ratio."""
        from .providers.fa.vndirect_fa import get_vndirect_fa
        fa = get_vndirect_fa()
        if kind == "ratio":
            return fa.ratios(symbol, period, from_year)
        if kind in ("income", "balance", "cashflow"):
            return fa.statement(symbol, kind, period, from_year)
        raise RuntimeError(f"VNDirect finfo không có dữ liệu '{kind}'")

    async def _fallbacks(self, symbol: str, kind: str, period: str, from_year: Optional[int],
                         origin: str):
        """TCBS lỗi -> thử lần lượt VNDirect (BCTC đầy đủ, không khoá) rồi vnstock. Gắn _fallback_from."""
        last: Optional[Exception] = None
        chain = [("vndirect", lambda: self._vndirect(symbol, kind, period, from_year)),
                 ("vnstock", lambda: self._vnstock(symbol, kind, period))]
        for name, fn in chain:
            try:
                res = await asyncio.to_thread(fn)
            except Exception as e:  # noqa: BLE001
                last = e
                origin += f" -> {name}:{type(e).__name__}"
                continue
            res["_fallback_from"] = origin
            return res
        raise last  # type: ignore[misc]

    async def _tcbs_or_fallback(self, tcbs_coro, symbol: str, kind: str, period: str,
                                from_year: Optional[int] = None):
        """Chạy TCBS; nếu lỗi và bật auto-fallback -> VNDirect -> vnstock (nhãn _source, _fallback_from)."""
        try:
            return await tcbs_coro
        except Exception as e:  # noqa: BLE001
            if not settings.fa_auto_fallback:
                raise
            return await self._fallbacks(symbol.upper(), kind, period, from_year,
                                         f"tcbs:{type(e).__name__}")

    async def technical(self, symbol: str) -> Any:
        """TA precomputed từ TCBS (source=tcbs cho /v1/indicators)."""
        symbol = symbol.upper()
        r = await self._tool("tcinvest-getTechnicalIndicator", {"ticker": symbol}, f"ta:{symbol}")
        rows = r.get("listTechnicalIndicator") if isinstance(r, dict) else None
        if not rows:
            raise RuntimeError("TCBS technical không có dữ liệu cho mã này. "
                               "Dùng /v1/indicators mặc định (tự tính, đủ ADX/Stochastic).")
        last = rows[-1]
        return {"symbol": symbol, "source": "tcbs", "asof": last.get("dateReport"),
                "close": last.get("closePrice"), "sma5": last.get("sma5"), "sma20": last.get("sma20"),
                "bb_upper": last.get("upper"), "bb_lower": last.get("lower"),
                "macd": last.get("macd"), "macd_signal": last.get("macdema"),
                "macd_hist": last.get("macdhist"), "stoch_k": last.get("stochk"),
                "stoch_d": last.get("stochd"), "rsi14": last.get("rsi"), "adx14": last.get("adx")}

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
        vns_kind = {"FinancialRatio": "ratio", "IncomeStatement": "income",
                    "BalanceSheet": "balance", "CashFlow": "cashflow"}[kind]
        return await self._tcbs_or_fallback(
            self._tool(tool, args, f"{kind}:{symbol}:{yearly}:{from_year}"),
            symbol, vns_kind, period, from_year)

    # ----- public (source="tcbs" chính, "vnstock" phụ) -----
    async def overview(self, symbol: str, source: str = "tcbs") -> Any:
        symbol = symbol.upper()
        if source == "vnstock":
            return self._vnstock(symbol, "overview", "year")
        return await self._tcbs_or_fallback(
            self._tool("tcinvest-getTickerOverview", {"ticker": symbol}, f"ov:{symbol}"),
            symbol, "overview", "year")

    async def ratios(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "ratio", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "ratio", period, from_year)
        return await self._statement("FinancialRatio", symbol, period, from_year)

    async def income(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "income", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "income", period, from_year)
        return await self._statement("IncomeStatement", symbol, period, from_year)

    async def balance(self, symbol: str, period: str = "year",
                      from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "balance", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "balance", period, from_year)
        return await self._statement("BalanceSheet", symbol, period, from_year)

    async def cashflow(self, symbol: str, period: str = "year",
                       from_year: Optional[int] = None, source: str = "tcbs") -> Any:
        if source == "vnstock":
            return self._vnstock(symbol, "cashflow", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "cashflow", period, from_year)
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
