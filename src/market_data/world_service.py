"""World service — giá/chỉ số/vĩ mô thị trường THẾ GIỚI (Mỹ · Hàn · Nhật · Trung).

Vai trò giống fa_service/market_service nhưng cho dữ liệu ngoài VN: bọc provider,
cache TTL ngắn (giá) / dài (vĩ mô), chuẩn hoá mã theo thị trường, tái dùng
indicators.py để tính TA — agent không phải biết Yahoo/SEC/World Bank là gì.
"""
from __future__ import annotations

from typing import Any, Optional

from . import indicators as ind
from .config import settings
from .fa_service import _TTLCache
from .providers.world import UpstreamError
from .providers.world import macro as mc
from .providers.world import sec as sec_api
from .providers.world import yahoo

# ---------------------------------------------------------------------------
# Registry 4 thị trường mục tiêu: hậu tố mã Yahoo + chỉ số chính + mã quốc gia.
# `suffix` cho phép agent gọi "005930" với market=KR thay vì phải nhớ "005930.KS".
MARKETS: dict[str, dict[str, Any]] = {
    "US": {
        "name": "United States", "currency": "USD", "iso3": "USA",
        "timezone": "America/New_York", "suffix": "",
        "indices": {"sp500": "^GSPC", "dow": "^DJI", "nasdaq": "^IXIC",
                    "russell2000": "^RUT", "vix": "^VIX", "nasdaq100": "^NDX"},
        "exchanges": {"NYSE": "", "NASDAQ": ""},
    },
    "KR": {
        "name": "South Korea", "currency": "KRW", "iso3": "KOR",
        "timezone": "Asia/Seoul", "suffix": ".KS",
        "indices": {"kospi": "^KS11", "kospi200": "^KS200", "kosdaq": "^KQ11"},
        "exchanges": {"KOSPI": ".KS", "KOSDAQ": ".KQ"},
    },
    "JP": {
        "name": "Japan", "currency": "JPY", "iso3": "JPN",
        "timezone": "Asia/Tokyo", "suffix": ".T",
        "indices": {"nikkei225": "^N225", "topix": "^TOPX"},
        "exchanges": {"TSE": ".T"},
    },
    "CN": {
        "name": "China", "currency": "CNY", "iso3": "CHN",
        "timezone": "Asia/Shanghai", "suffix": ".SS",
        "indices": {"shanghai": "000001.SS", "shenzhen": "399001.SZ",
                    "csi300": "000300.SS", "star50": "000688.SS",
                    "hangseng": "^HSI", "hscei": "^HSCE"},
        "exchanges": {"SSE": ".SS", "SZSE": ".SZ", "HKEX": ".HK"},
    },
}

# Cặp tiền hay dùng khi phân tích 4 thị trường này.
FX_PAIRS = {"usdkrw": "USDKRW=X", "usdjpy": "USDJPY=X", "usdcny": "USDCNY=X",
            "usdvnd": "USDVND=X", "eurusd": "EURUSD=X", "dxy": "DX-Y.NYB",
            "usdtwd": "USDTWD=X", "usdhkd": "USDHKD=X"}


class UnknownMarket(ValueError):
    pass


def resolve(symbol: str, market: str = "") -> str:
    """Chuẩn hoá mã sang ký hiệu Yahoo.

    - có sẵn hậu tố/^index/FX -> giữ nguyên
    - alias chỉ số ("kospi", "sp500", "nikkei225") -> mã thật
    - mã trần + market -> gắn hậu tố của thị trường (005930 + KR -> 005930.KS)
    """
    s = (symbol or "").strip()
    if not s:
        raise UnknownMarket("thiếu symbol")
    mk = (market or "").strip().upper()
    if mk and mk not in MARKETS:
        raise UnknownMarket(f"market phải là một trong {sorted(MARKETS)}")
    low = s.lower()
    if low in FX_PAIRS:
        return FX_PAIRS[low]
    for code, m in ([(mk, MARKETS[mk])] if mk else list(MARKETS.items())):
        if low in m["indices"]:
            return m["indices"][low]
    if s.startswith("^") or "." in s or "=" in s or "-" in s:
        return s.upper() if not s.startswith("^") else s
    if mk:
        return s.upper() + MARKETS[mk]["suffix"]
    return s.upper()  # không có market -> coi là mã Mỹ (không hậu tố)


class WorldService:
    def __init__(self) -> None:
        self._px = _TTLCache(settings.world_price_cache_ttl)
        self._macro = _TTLCache(settings.world_macro_cache_ttl)

    def _cached(self, cache: _TTLCache, key: str, fn, *a, **kw) -> Any:
        hit = cache.get(key)
        if hit is not None:
            return hit
        val = fn(*a, **kw)
        cache.set(key, val)
        return val

    # ------------------------------------------------------------- giá / TA
    def markets(self) -> dict:
        return {"count": len(MARKETS),
                "markets": {k: {kk: vv for kk, vv in v.items()} for k, v in MARKETS.items()},
                "fx_aliases": FX_PAIRS,
                "note": "Gọi /v1/world/ohlcv/{symbol}?market=KR hoặc dùng alias chỉ số "
                        "(sp500, kospi, nikkei225, shanghai, csi300, hangseng...)."}

    def ohlcv(self, symbol: str, market: str = "", days: int = 120,
              resolution: str = "1d") -> dict:
        sym = resolve(symbol, market)
        key = f"px:{sym}:{days}:{resolution}"
        hit = self._px.get(key)
        if hit is not None:
            return hit
        bars, meta = yahoo.ohlcv(sym, days=days, resolution=resolution)
        out = {"symbol": sym, "requested": symbol.upper(), "market": market.upper() or None,
               "resolution": yahoo.interval(resolution), "currency": meta.get("currency"),
               "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
               "timezone": meta.get("exchangeTimezoneName"),
               "source": "yahoo", "count": len(bars), "bars": bars}
        self._px.set(key, out)
        return out

    def quote(self, symbol: str, market: str = "") -> dict:
        sym = resolve(symbol, market)
        return self._cached(self._px, f"q:{sym}", yahoo.quote, sym)

    def quotes(self, symbols: str, market: str = "") -> dict:
        """Nhiều mã một lần (Yahoo /quote đã khoá nên gọi chart lần lượt, có cache)."""
        syms = [s.strip() for s in (symbols or "").replace(";", ",").split(",") if s.strip()]
        if not syms:
            raise UnknownMarket("thiếu symbols")
        if len(syms) > settings.world_max_batch:
            raise UnknownMarket(f"tối đa {settings.world_max_batch} mã mỗi lần")
        data, errors = {}, {}
        for s in syms:
            try:
                q = self.quote(s, market)
                data[q["symbol"]] = q
            except (UpstreamError, UnknownMarket, ValueError) as e:
                errors[s.upper()] = str(e)
        return {"count": len(data), "data": data, "errors": errors or None}

    def indicators(self, symbol: str, market: str = "", days: int = 400,
                   resolution: str = "1d"):
        """TA tự tính bằng indicators.py — cùng bộ chỉ báo như cổ phiếu VN."""
        res = self.ohlcv(symbol, market, days=days, resolution=resolution)
        snap = ind.snapshot(res["symbol"], "yahoo", res["bars"])
        snap.currency = res.get("currency")          # giá/MA/EMA... cùng tiền tệ niêm yết của mã
        return snap

    def indices(self, market: str = "") -> dict:
        """Snapshot các chỉ số chính. Không truyền market -> cả 4 thị trường."""
        mk = (market or "").strip().upper()
        if mk and mk not in MARKETS:
            raise UnknownMarket(f"market phải là một trong {sorted(MARKETS)}")
        targets = {mk: MARKETS[mk]} if mk else MARKETS
        out: dict[str, Any] = {}
        errors: dict[str, str] = {}
        for code, m in targets.items():
            block = {}
            for alias, sym in m["indices"].items():
                try:
                    block[alias] = self.quote(sym)
                except (UpstreamError, ValueError) as e:
                    errors[f"{code}.{alias}"] = str(e)
            out[code] = {"name": m["name"], "currency": m["currency"], "indices": block}
        return {"markets": out, "errors": errors or None, "source": "yahoo"}

    def fx(self, pairs: str = "usdkrw,usdjpy,usdcny,usdvnd") -> dict:
        return self.quotes(pairs)

    # ------------------------------------------------------- FA Mỹ (SEC)
    def sec_filings(self, ident: str, forms: str = "", limit: int = 20) -> dict:
        return self._cached(self._macro, f"sec:f:{ident}:{forms}:{limit}",
                            sec_api.submissions, ident, forms, limit)

    def sec_concept(self, ident: str, tag: str, taxonomy: str = "us-gaap",
                    unit: str = "", limit: int = 20) -> dict:
        return self._cached(self._macro, f"sec:c:{ident}:{taxonomy}:{tag}:{unit}:{limit}",
                            sec_api.concept, ident, tag, taxonomy, unit, limit)

    def sec_frames(self, tag: str, period: str, taxonomy: str = "us-gaap",
                   unit: str = "USD", limit: int = 0) -> dict:
        return self._cached(self._macro, f"sec:fr:{taxonomy}:{tag}:{unit}:{period}:{limit}",
                            sec_api.frames, tag, period, taxonomy, unit, limit)

    def sec_lookup(self, query: str, limit: int = 10) -> dict:
        q = (query or "").strip().upper()
        if not q:
            raise UnknownMarket("thiếu query")
        tk = sec_api.tickers()
        rows = [{"ticker": t, **v} for t, v in tk.items()
                if q == t or q in (v["title"] or "").upper()]
        rows.sort(key=lambda r: (r["ticker"] != q, len(r["ticker"])))
        return {"query": q, "count": len(rows[:limit]), "data": rows[:limit],
                "source": "sec-edgar"}

    # ----------------------------------------------- chính sách / vĩ mô
    def macro(self, indicator: str, countries: str = "US;KR;JP;CN", mrv: int = 5) -> dict:
        return self._cached(self._macro, f"wb:{indicator}:{countries}:{mrv}",
                            mc.worldbank, indicator, countries, mrv)

    def macro_catalog(self) -> dict:
        return {"worldbank": mc.WB_INDICATORS, "imf": mc.IMF_INDICATORS,
                "note": "Có thể truyền trực tiếp mã gốc (vd NY.GDP.MKTP.CD) thay vì tên ngắn."}

    def imf(self, indicator: str, countries: str = "USA/KOR/JPN/CHN",
            periods: int = 8) -> dict:
        return self._cached(self._macro, f"imf:{indicator}:{countries}:{periods}",
                            mc.imf, indicator, countries, periods)

    def treasury_rates(self, limit: int = 20) -> dict:
        return self._cached(self._macro, f"tr:r:{limit}", mc.treasury_rates, limit)

    def treasury_debt(self, limit: int = 20) -> dict:
        return self._cached(self._macro, f"tr:d:{limit}", mc.treasury_debt, limit)

    def ecb(self, flow: str, key: str, last_n: int = 10) -> dict:
        return self._cached(self._macro, f"ecb:{flow}:{key}:{last_n}",
                            mc.ecb, flow, key, last_n)

    def fred(self, series_id: str, limit: int = 30) -> dict:
        return self._cached(self._macro, f"fred:{series_id}:{limit}",
                            mc.fred, series_id, limit)

    def crypto(self, ids: str = "bitcoin,ethereum", vs: str = "usd") -> dict:
        return self._cached(self._px, f"cg:{ids}:{vs}", mc.crypto, ids, vs)

    # ------------------------------------------------------------ tổng hợp
    def snapshot(self, market: str = "") -> dict:
        """Một cửa cho agent mở phiên: chỉ số + tỷ giá (+ lãi suất KB Mỹ)."""
        out: dict[str, Any] = {"indices": self.indices(market)}
        try:
            out["fx"] = self.fx()
        except (UpstreamError, ValueError) as e:
            out["fx"] = {"error": str(e)}
        try:
            out["us_treasury_rates"] = self.treasury_rates(limit=6)
        except UpstreamError as e:
            out["us_treasury_rates"] = {"error": str(e)}
        return out


_world: Optional[WorldService] = None


def get_world_service() -> WorldService:
    global _world
    if _world is None:
        _world = WorldService()
    return _world
