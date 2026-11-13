"""FA service — orchestrate TCBS bridge cho Technical agent.

- Tự chọn biến thể Bank/NonBank theo companyType (NH = ngân hàng).
- Cache TTL (FA đổi theo quý) để né rate-limit + giảm gọi TCBS (nhất là khi có
  refresh-token rotation).
Worker chỉ gọi REST /v1/fa/* — không đụng OAuth.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Optional

from .config import settings
from .providers.fa import tcbs_shape as sh
from .providers.fa.tcbs_mcp import TCBSBridge, TCBSToolError

_TTL_SLOW = 6 * 3600      # quản trị, chuẩn ngành, dự phóng, mô tả: đổi theo quý/năm
_TTL_NEWS = 300           # tin, sự kiện, khuyến nghị
_TTL_DAY = 1800           # dòng tiền, RS rating, biên độ giá: đổi theo phiên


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


def _iso_day(s: Any) -> Optional[str]:
    """Ngày TCBS (dd/mm/yyyy hoặc ISO, có thể kèm giờ) -> yyyy-mm-dd; không nhận ra -> None (không đoán)."""
    if not isinstance(s, str):
        return None
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = re.match(r"^\d{4}-\d{2}-\d{2}", s)
    return m.group(0) if m else None


def _num(v: Any, mul: float = 1.0) -> Optional[float]:
    return v * mul if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalize_overview_v2(symbol: str, ov: Any, ratio: Any, tech: Any) -> dict:
    """TCBS overview + stockratio + technical -> shape v2 cố định (vnstock 5 đã bị tắt 11/11/2026).
    Trường nguồn không cấp -> null + lý do (không 0). Ba lời gọi TCBS khác thời điểm: asof = ngày của giá."""
    ov = ov if isinstance(ov, dict) else {}
    ratio = ratio if isinstance(ratio, dict) else {}
    tech = tech if isinstance(tech, dict) else {}
    f = {"name": None, "short_name": ov.get("shortName"), "current_price": _num(tech.get("close")),
         "market_cap": _num(ratio.get("capitalize"), 1e9), "outstanding_shares": _num(ov.get("outstandingShare"), 1e6),
         "exchange": ov.get("exchange"), "icb_l1": None, "icb_l2": ov.get("industryIdLevel2"),
         "icb_l3": None, "icb_l4": ov.get("industryIdLevel4"), "industry": ov.get("industry"),
         "company_type": ov.get("companyType")}
    why = {"name": "TCBS chỉ cấp tên ngắn (short_name)",
           "icb_l1": "TCBS không cấp; xem /v1/reference/{mã}/industry",
           "icb_l3": "TCBS không cấp; xem /v1/reference/{mã}/industry",
           "current_price": "TCBS technical không có giá cho mã này",
           "market_cap": "TCBS stockratio không có vốn hoá cho mã này"}
    missing = {k: why.get(k, "nguồn không trả giá trị cho mã này") for k, v in f.items() if v is None}
    return {"schema": "v2", "_source": "tcbs", "symbol": symbol, "kind": "overview",
            "currency": "VND", "unit": "VND (đồng; giá, vốn hoá), số cổ phiếu = cổ phiếu",
            "price_unit_vnd": 1,          # giá/vốn hoá bằng ĐỒNG, khác thang nghìn của /v1/ohlcv
            "asof": tech.get("asof"), **f, "meta": {"missing_fields": missing}}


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
            res = await tcbs_coro
            # TCBS trả thẳng payload của họ: gắn nhãn nguồn (khác với _fallback_from = đang chạy dự phòng).
            return {"_source": "tcbs", **res} if isinstance(res, dict) and "_source" not in res else res
        except Exception as e:  # noqa: BLE001
            if not settings.fa_auto_fallback:
                raise
            try:
                return await self._fallbacks(symbol.upper(), kind, period, from_year,
                                             f"tcbs:{type(e).__name__}")
            except Exception:
                # TCBS nói rõ "không có mã này" (400) thì giữ lỗi gốc: rõ nghĩa hơn lỗi của nguồn dự phòng
                if isinstance(e, TCBSToolError):
                    raise e from None
                raise

    async def technical(self, symbol: str) -> Any:
        """TA precomputed từ TCBS (source=tcbs cho /v1/indicators)."""
        symbol = symbol.upper()
        r = await self._tool("tcinvest-getTechnicalIndicator", {"ticker": symbol}, f"ta:{symbol}")
        rows = r.get("listTechnicalIndicator") if isinstance(r, dict) else None
        if not rows:
            raise RuntimeError("TCBS technical không có dữ liệu cho mã này. "
                               "Dùng /v1/indicators mặc định (tự tính, đủ ADX/Stochastic).")
        last = rows[-1]
        return {"symbol": symbol, "source": "tcbs", "asof": _iso_day(last.get("dateReport")),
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

    # ----- schema=v2: shape BẤT BIẾN, `_source` chỉ là nhãn (P0-B) -----
    # Chỉ phục vụ từ nguồn đã có adapter kiểm chứng: BCTC/ratio = VNDirect, overview = TCBS (vnstock 5 đã tắt).
    # KHÔNG fallback ngầm sang nguồn có shape khác: lỗi nguồn -> lỗi rõ ràng (502/503), không đổi hình dạng.
    _V2_SOURCES = {"overview": ("tcbs",), "ratio": ("vndirect",), "income": ("vndirect",),
                   "balance": ("vndirect",), "cashflow": ("vndirect",)}

    async def _v2(self, symbol: str, kind: str, period: str, from_year: Optional[int], source: str) -> Any:
        from .market_service import BadScope
        allowed = self._V2_SOURCES[kind]
        if source and source not in allowed:
            raise BadScope(f"schema=v2 cho '{kind}' hiện chỉ có nguồn {'/'.join(allowed)}, không có '{source}' "
                           "(chưa có adapter đưa nguồn đó về cùng shape). Bỏ ?source= hoặc dùng schema=v1.")
        symbol = symbol.upper()
        if kind == "overview":
            ov, ratio, tech = await asyncio.gather(
                self._tool("tcinvest-getTickerOverview", {"ticker": symbol}, f"ov:{symbol}"),
                self._tool("tcinvest-getStockRatio", {"ticker": symbol}, f"sr:{symbol}"),
                self.technical(symbol), return_exceptions=True)
            if isinstance(ov, BaseException):      # không có overview thì không còn gì để chuẩn hoá
                raise ov
            return normalize_overview_v2(symbol, ov, ratio, tech)   # ratio/tech lỗi -> null + lý do
        res = await asyncio.to_thread(self._vndirect, symbol, kind, period, from_year)
        return {"schema": "v2", **res}

    @staticmethod
    def _schema(schema: str) -> str:
        if schema not in ("v1", "v2"):
            from .market_service import BadScope
            raise BadScope(f"schema không hợp lệ: {schema!r} (v1 | v2)")
        return schema

    # ----- P1-B: tra ngành + screen theo lô (VNDirect finfo, không cần khoá) -----
    async def industry(self, symbol: str, peers_level: int = 2) -> Any:
        from .market_service import BadScope
        from .providers.fa.vndirect_fa import get_vndirect_fa
        key = f"ind:{symbol.upper()}:{peers_level}"
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        try:
            res = await asyncio.to_thread(get_vndirect_fa().industry, symbol, peers_level)
        except ValueError as e:
            raise BadScope(str(e))
        self._cache.set(key, res)
        return res

    async def screen(self, sector: str, metrics: str, period: str = "year", from_year: Optional[int] = None,
                     sort: str = "", order: str = "desc", limit: int = 0) -> Any:
        from .market_service import BadScope
        from .providers.fa.vndirect_fa import get_vndirect_fa
        if period not in ("year", "quarter"):
            raise BadScope("period phải là year hoặc quarter")
        if order not in ("asc", "desc"):
            raise BadScope("order phải là asc hoặc desc")
        fa = get_vndirect_fa()
        ms = [m.strip() for m in metrics.split(",") if m.strip()]
        key = f"screen:{sector}:{','.join(sorted(ms))}:{period}:{from_year}"
        res = self._cache.get(key)
        if res is None:
            try:
                res = await asyncio.to_thread(fa.screen, sector, ms, period, from_year)
            except ValueError as e:
                raise BadScope(str(e))
            self._cache.set(key, res)
        sort = fa.SCREEN_ALIAS.get(sort, sort)
        if sort and sort not in res["metrics"]:
            raise BadScope(f"sort={sort!r} phải nằm trong metrics: {res['metrics']}")
        if not sort and not limit:
            return res
        rows = list(res["rows"])
        if sort:   # None luôn xếp cuối, bất kể chiều sắp xếp
            have = sorted((r for r in rows if r[sort] is not None), key=lambda r: r[sort], reverse=(order == "desc"))
            rows = have + [r for r in rows if r[sort] is None]
        if limit:
            rows = rows[:limit]
        return {**res, "rows": rows, "returned": len(rows), "sorted_by": {"metric": sort, "order": order} if sort else None}

    # ----- P1-C cổ tức, P1-E vĩ mô VN -----
    async def dividends(self, symbol: str, years: int = 10) -> Any:
        from .providers.fa.vndirect_fa import get_vndirect_fa
        key = f"div:{symbol.upper()}:{years}"
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        res = await asyncio.to_thread(get_vndirect_fa().dividends, symbol, years)
        self._cache.set(key, res)
        return res

    async def vn_macro(self, indicator: str) -> Any:
        from .market_service import BadScope
        from .providers.fa import vnstock_provider as vns
        if not vns.available():
            raise RuntimeError("vnstock chưa cài")
        key = f"vnmacro:{indicator}"
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        try:
            body = await asyncio.to_thread(vns.macro, indicator)
        except ValueError as e:
            raise BadScope(str(e))
        res = {"_source": "vnstock", "indicator": indicator, "group": vns.macro_catalog()[indicator], **body}
        self._cache.set(key, res)
        return res

    # ----- public (source="tcbs" chính, "vnstock" phụ) -----
    async def overview(self, symbol: str, source: str = "", schema: str = "v1") -> Any:
        if self._schema(schema) == "v2":
            return await self._v2(symbol, "overview", "year", None, source)
        symbol = symbol.upper()
        if source == "vnstock":
            return self._vnstock(symbol, "overview", "year")
        return await self._tcbs_or_fallback(
            self._tool("tcinvest-getTickerOverview", {"ticker": symbol}, f"ov:{symbol}"),
            symbol, "overview", "year")

    async def ratios(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "", schema: str = "v1") -> Any:
        if self._schema(schema) == "v2":
            return await self._v2(symbol, "ratio", period, from_year, source)
        if source == "vnstock":
            return self._vnstock(symbol, "ratio", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "ratio", period, from_year)
        return await self._statement("FinancialRatio", symbol, period, from_year)

    async def income(self, symbol: str, period: str = "year",
                     from_year: Optional[int] = None, source: str = "", schema: str = "v1") -> Any:
        if self._schema(schema) == "v2":
            return await self._v2(symbol, "income", period, from_year, source)
        if source == "vnstock":
            return self._vnstock(symbol, "income", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "income", period, from_year)
        return await self._statement("IncomeStatement", symbol, period, from_year)

    async def balance(self, symbol: str, period: str = "year",
                      from_year: Optional[int] = None, source: str = "", schema: str = "v1") -> Any:
        if self._schema(schema) == "v2":
            return await self._v2(symbol, "balance", period, from_year, source)
        if source == "vnstock":
            return self._vnstock(symbol, "balance", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "balance", period, from_year)
        return await self._statement("BalanceSheet", symbol, period, from_year)

    async def cashflow(self, symbol: str, period: str = "year",
                       from_year: Optional[int] = None, source: str = "", schema: str = "v1") -> Any:
        if self._schema(schema) == "v2":
            return await self._v2(symbol, "cashflow", period, from_year, source)
        if source == "vnstock":
            return self._vnstock(symbol, "cashflow", period)
        if source == "vndirect":
            return await asyncio.to_thread(self._vndirect, symbol, "cashflow", period, from_year)
        return await self._statement("CashFlow", symbol, period, from_year)

    # ----- P1-D + P2 mở rộng (2026-11-13): các tool TCBS trước đây chưa có endpoint -----
    async def _ov(self, symbol: str) -> Any:
        return await self._tool("tcinvest-getTickerOverview", {"ticker": symbol}, f"ov:{symbol}")

    @staticmethod
    def _period(period: str) -> int:
        from .market_service import BadScope
        if period not in ("year", "quarter"):
            raise BadScope("period phải là year hoặc quarter")
        return 1 if period == "year" else 0

    async def specialized(self, symbol: str, period: str = "year",
                          from_year: Optional[int] = None) -> Any:
        """Chỉ tiêu chuyên ngành (NH: NIM/NPL/CIR/LDR...). Loại hình khác -> rỗng + lý do."""
        symbol, yearly = symbol.upper(), self._period(period)
        ov = await self._ov(symbol)
        ctype = ov.get("companyType") if isinstance(ov, dict) else None
        body = None
        if sh.company_form(ctype) == "BANK":
            args: dict = {"ticker": symbol, "yearly": yearly}
            if from_year:
                args["fromYear"] = from_year
            body = await self._tool("tcinvest-getFinancialRatioForBank", args,
                                    f"spec:{symbol}:{yearly}:{from_year}")
        return sh.specialized(symbol, ctype, period, body)

    async def governance(self, symbol: str) -> Any:
        """Ban lãnh đạo, cổ đông lớn, công ty con, đơn vị kiểm toán (4 tool TCBS gọi song song)."""
        symbol = symbol.upper()
        ov, off, hold, subs, aud = await asyncio.gather(
            self._ov(symbol),
            self._tool("tcinvest-getKeyOfficers", {"ticker": symbol, "size": 100}, f"off:{symbol}", _TTL_SLOW),
            self._tool("tcinvest-getLargeShareHolders", {"ticker": symbol, "size": 100}, f"hold:{symbol}", _TTL_SLOW),
            self._tool("tcinvest-getSubCompany", {"ticker": symbol, "size": 100}, f"sub:{symbol}", _TTL_SLOW),
            self._tool("tcinvest-getListAuditFirm", {"ticker": symbol, "size": 100}, f"aud:{symbol}", _TTL_SLOW),
            return_exceptions=True)
        if isinstance(ov, BaseException):      # không có overview thì không biết cả loại hình lẫn sàn
            raise ov
        return sh.governance(symbol, ov, off, hold, subs, aud)

    async def insider_dealing(self, symbol: str, size: int = 50) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getInsiderDealing", {"ticker": symbol, "size": size},
                                f"ins:{symbol}:{size}", _TTL_SLOW)
        return sh.insider_dealing(symbol, body)

    async def events(self, symbol: str, size: int = 30) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getTickerEventNews", {"ticker": symbol, "size": size},
                                f"ev:{symbol}:{size}", _TTL_NEWS)
        return sh.events(symbol, body)

    async def news(self, symbol: str, size: int = 30) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getTickerActivityNews", {"ticker": symbol, "size": size},
                                f"nw:{symbol}:{size}", _TTL_NEWS)
        return sh.news(symbol, body)

    async def detail(self, kind: str, item_id: int) -> Any:
        tool = {"event": "tcinvest-getEventNewsDetail", "news": "tcinvest-getActivityNewsDetail"}[kind]
        body = await self._tool(tool, {"id": item_id}, f"dt:{kind}:{item_id}", _TTL_SLOW)
        return sh.detail(body, kind)

    async def flow_symbol(self, symbol: str, days: int = 30) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getVolumeAndForeign", {"ticker": symbol}, f"vf:{symbol}", _TTL_DAY)
        return sh.flow_symbol(symbol, body, days)

    async def investor_classify(self, exchange: str = "HOSE", industry: str = "ALL", days: int = 30) -> Any:
        from .market_service import BadScope
        exchange, industry = exchange.upper(), industry.upper()
        if exchange != "ALL" and industry != "ALL":
            raise BadScope("TCBS chỉ cho một trong hai: exchange cụ thể (industry=ALL) hoặc industry cụ thể "
                           "(exchange=ALL)")
        body = await self._tool("tcinvest-getInvestorClassify", {"exchange": exchange, "industry": industry},
                                f"ic:{exchange}:{industry}", _TTL_DAY)
        return sh.investor_classify(body, {"exchange": exchange, "industry": industry}, days)

    async def industry_fa(self, code: str, kind: str, period: str = "year",
                          from_year: Optional[int] = None) -> Any:
        """BCTC/ratio GỘP toàn ngành theo mã ICB L2 (TCBS tự gộp)."""
        from .market_service import BadScope
        yearly = self._period(period)
        if kind not in sh._IND_KINDS:
            raise BadScope(f"kind phải là một trong {sorted(sh._IND_KINDS)}")
        if not re.fullmatch(r"\d{4}", code or ""):
            raise BadScope("code phải là mã ICB cấp 2 gồm 4 chữ số (xem /v1/sector/list)")
        form = "BANK" if code == "8300" else "NON_FINANCE"
        tool = f"tcinvest-get{sh._IND_KINDS[kind]}Industry{'ForBank' if form == 'BANK' else 'ForNonBank'}"
        args: dict = {"icbCodeL2": code, "yearly": yearly}
        if from_year:
            args["fromYear"] = from_year
        body = await self._tool(tool, args, f"indfa:{code}:{kind}:{yearly}:{from_year}", _TTL_SLOW)
        return sh.industry_fa(code, kind, form, period, body)

    async def projection(self, symbol: str) -> Any:
        symbol = symbol.upper()
        ratio, fin = await asyncio.gather(
            self._tool("tcinvest-getProjectionRatio", {"ticker": symbol}, f"pr:{symbol}", _TTL_SLOW),
            self._tool("tcinvest-getFinancialdata", {"ticker": symbol}, f"pf:{symbol}", _TTL_SLOW),
            return_exceptions=True)
        if isinstance(ratio, BaseException) and isinstance(fin, BaseException):
            raise ratio
        return sh.projection(symbol, None if isinstance(ratio, BaseException) else ratio,
                             None if isinstance(fin, BaseException) else fin)

    async def recommendations(self, symbol: str, size: int = 20, time_range: str = "A") -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getHistoryRecommendation",
                                {"fType": "tickers", "fData": symbol, "fTime": time_range, "size": size},
                                f"rec:{symbol}:{size}:{time_range}", _TTL_NEWS)
        return sh.recommendations(symbol, body)

    async def peers(self, symbol: str) -> Any:
        symbol = symbol.upper()
        same, rec = await asyncio.gather(
            self._tool("tcinvest-getStockSameIndustry", {"ticker": symbol}, f"si:{symbol}", _TTL_SLOW),
            self._tool("tcinvest-getStockRecommend", {"ticker": symbol}, f"sr2:{symbol}", _TTL_SLOW),
            return_exceptions=True)
        if isinstance(same, BaseException) and isinstance(rec, BaseException):
            raise same
        return sh.peers(symbol, same, rec)

    async def rs_rating(self, symbol: str, days: int = 60) -> Any:
        symbol = symbol.upper()
        to = int(time.time())
        body = await self._tool("tcinvest-getRsRating", {"ticker": symbol, "countBack": days, "to": to},
                                f"rs:{symbol}:{days}:{to // 3600}", _TTL_DAY)
        return sh.rs_rating(symbol, body)

    async def price_range(self, symbol: str) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getPriceVolatility", {"ticker": symbol}, f"pv:{symbol}", _TTL_DAY)
        return sh.price_range(symbol, body)

    async def gauge(self, symbol: str, period: str = "D") -> Any:
        from .market_service import BadScope
        if period not in ("1m", "5m", "15m", "30m", "1h", "D", "W"):
            raise BadScope("period phải là 1m|5m|15m|30m|1h|D|W")
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getGaugeChart", {"ticker": symbol, "period": period},
                                f"gz:{symbol}:{period}", _TTL_DAY)
        return sh.tagged(symbol, body, currency=None, unit="tín hiệu Buy/Sell/Neutral; signal là số đếm "
                         "(sell âm); giá trị chỉ báo theo định nghĩa từng chỉ báo",
                         note="tín hiệu TỔNG HỢP của TCBS từ 12 chỉ báo + 12 đường MA, không phải MDS tự tính; "
                              "khung dưới 1 ngày phụ thuộc dữ liệu trong phiên của nguồn")

    async def company(self, symbol: str) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getCompanyOverview", {"ticker": symbol}, f"co:{symbol}", _TTL_SLOW)
        return sh.tagged(symbol, body, currency=None, unit=None,
                         note="mô tả doanh nghiệp dạng HTML thô do TCBS biên tập (lịch sử, triển vọng, rủi ro, "
                              "chiến lược) — làm sạch HTML trước khi hiển thị; không có ngày cập nhật")

    async def asset_structure(self, symbol: str, period: str = "year") -> Any:
        symbol, yearly = symbol.upper(), self._period(period)
        body = await self._tool("tcinvest-getAssetProPortion", {"ticker": symbol, "yearly": yearly},
                                f"ap:{symbol}:{yearly}", _TTL_SLOW)
        return sh.tagged(symbol, body, currency="VND", unit=sh.MONEY_UNIT,
                         note="cơ cấu tài sản/nguồn vốn theo kỳ (quarter 5 = cả năm). topAsset/topEquity dùng "
                              "MÃ NỘI BỘ của TCBS (BSA..., BSB...), không phải tên khoản mục")

    async def cashflow_analyze(self, symbol: str, period: str = "year") -> Any:
        symbol, yearly = symbol.upper(), self._period(period)
        body = await self._tool("tcinvest-getCashFlowAnalyze", {"ticker": symbol, "yearly": yearly},
                                f"ca:{symbol}:{yearly}", _TTL_SLOW)
        return sh.tagged(symbol, body, currency="VND", unit=sh.MONEY_UNIT,
                         note="phân tích dòng tiền của TCBS (vốn lưu động, nợ, capex, cổ tức, EBITDA) — "
                              "bổ sung cho /v1/fa/cashflow, tên field theo TCBS")

    async def dividends_tcbs(self, symbol: str, size: int = 50) -> Any:
        symbol = symbol.upper()
        body = await self._tool("tcinvest-getDividendPaymentHistories", {"ticker": symbol, "size": size},
                                f"dvt:{symbol}:{size}", _TTL_SLOW)
        return sh.dividends_tcbs(symbol, body)

    async def rating(self, symbol: str, ftype: str = "TICKER") -> Any:
        symbol = symbol.upper()
        res = await self._tool("tcinvest-getGeneralRating",
                               {"ticker": symbol, "fType": ftype},
                               f"rating:{symbol}:{ftype}")
        return {"_source": "tcbs", **res} if isinstance(res, dict) else res


_svc: Optional[FAService] = None


def get_fa_service() -> FAService:
    global _svc
    if _svc is None:
        _svc = FAService()
    return _svc
