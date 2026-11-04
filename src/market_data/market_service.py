"""Market & Sector service — dữ liệu thị trường/dòng tiền.

Nguồn: tự tính từ VNDirect/SSI (mặc định, market_derived.py) hoặc TCBS MCP (qua bridge FA) —
chọn bằng MDS_MARKET_SOURCE. TCBS bị Cloudflare chặn client không phải trình duyệt từ 2026-10-28.

Chuẩn hoá các quirk đã kiểm chứng thật (2026-10-03):
- getMarketForeignVal trả điểm KHÔNG theo thứ tự ngày, có ngày trùng, cột `av` luỹ kế sai
  -> sắp xếp, giữ bản ghi cuối mỗi ngày, tính lại luỹ kế.
- Ngày dạng dd/MM/yy (breadth điểm cuối có thể kèm giờ "dd/MM/yy HH:mm").
- Ràng buộc TCBS: exchange và industry không được cùng cụ thể (một bên phải là ALL).
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Any, Optional

from .config import settings
from .fa_service import FAService, get_fa_service

EXCHANGES = {"HOSE", "HNX", "UPCOM", "VN30", "HNX30"}
_ICB = re.compile(r"^\d{4}$")
_P = "tcinvest-"
log = logging.getLogger("mds.market")


class BadScope(ValueError):
    pass


def scope(exchange: str = "ALL", industry: str = "ALL") -> tuple[str, str]:
    """Chuẩn hoá + kiểm tra ràng buộc exchange/industry."""
    ex, ind = (exchange or "ALL").upper(), (industry or "ALL").upper()
    if ex != "ALL" and ex not in EXCHANGES:
        raise BadScope(f"exchange phải là ALL hoặc một trong {sorted(EXCHANGES)}")
    if ind != "ALL" and not _ICB.match(ind):
        raise BadScope("industry phải là ALL hoặc mã ICB L2 4 chữ số (xem /v1/sector/list)")
    if ex != "ALL" and ind != "ALL":
        raise BadScope("exchange và industry không được cùng cụ thể (một bên phải là ALL)")
    return ex, ind


def _d(s: str) -> str:
    """dd/MM/yy[ HH:mm] -> yyyy-MM-dd (giữ nguyên nếu không parse được)."""
    try:
        return datetime.strptime(s.split(" ")[0], "%d/%m/%y").strftime("%Y-%m-%d")
    except (ValueError, AttributeError):
        return s


def _tail(rows: list, days: Optional[int]) -> list:
    return rows[-days:] if days and days > 0 else rows


class MarketService:
    def __init__(self, fa: Optional[FAService] = None) -> None:
        self._fa = fa or get_fa_service()
        self._d = None  # DerivedMarket, tạo lười

    async def _t(self, name: str, args: dict, ttl: Optional[int] = None) -> Any:
        key = f"mkt:{name}:{sorted(args.items())}"
        return await self._fa._tool(_P + name, args, key, ttl or settings.market_cache_ttl)

    # ---------- chuỗi thị trường / ngành ----------
    async def _tcbs_breadth(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        ex, ind = scope(exchange, industry)
        r = await self._t("getMarketBreadth", {"exchange": ex, "industry": ind})
        rows = [{"date": _d(b["t"]), "asof": b["t"], "advancing": b["a"], "declining": b["d"],
                 "unchanged": b["s"]} for b in (r.get("b") or [])]
        for x in rows:
            n = x["advancing"] + x["declining"] + x["unchanged"]
            x["adv_ratio"] = round(x["advancing"] / n, 4) if n else None
        return {"exchange": ex, "industry": ind, "data": _tail(rows, days)}

    async def _tcbs_foreign(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        ex, ind = scope(exchange, industry)
        r = await self._t("getMarketForeignVal", {"exchange": ex, "industry": ind})
        by_date: dict[str, float] = {}
        for p in r.get("data") or []:  # giữ bản ghi cuối của mỗi ngày
            by_date[_d(p["t"])] = p["v"]
        cum, rows = 0.0, []
        for dt in sorted(by_date):
            cum += by_date[dt]
            rows.append({"date": dt, "net_value": by_date[dt], "cumulative": cum})
        return {"exchange": ex, "industry": ind, "unit": "VND",
                "note": "net_value>0 = ngoại mua ròng; cumulative tính lại từ chuỗi đã sắp xếp",
                "data": _tail(rows, days)}

    async def _tcbs_flow(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        """Giá trị GD / vốn hoá (cường độ dòng tiền) theo ngày."""
        ex, ind = scope(exchange, industry)
        r = await self._t("getFlowMarketValuePercentTrading", {"exchange": ex, "industry": ind})
        rows = [{"date": _d(x["seqTime"]), "trading_value": x["accValue"],
                 "market_cap": x["marketCap"], "market_cap_weight": x["marketCapPercent"],
                 "value_to_cap": x["accValuePercent"]} for x in (r.get("result") or [])]
        return {"exchange": ex, "industry": ind, "unit": "VND", "data": _tail(rows, days)}

    async def _tcbs_index(self, exchange="ALL", industry="ALL", days: int = 0) -> dict:
        ex, ind = scope(exchange, industry)
        r = await self._t("getIndustryIndex", {"exchange": ex, "industry": ind})
        rows = [{"time": x["s"], "index": x["i"], "volume": x["v"]} for x in (r.get("data") or [])]
        return {"exchange": ex, "industry": ind, "reference": r.get("referencePrice"),
                "data": _tail(rows, days)}

    async def _tcbs_leaders(self, exchange="ALL", industry="ALL") -> dict:
        ex, ind = scope(exchange, industry)
        r = await self._t("getMarketLeader", {"exchange": ex, "industry": ind})
        return {"exchange": ex, "industry": ind, "period": r.get("time"),
                "top_gain_points": r.get("topInc"), "top_loss_points": r.get("topDesc"),
                "gainers": r.get("listInc") or [], "losers": r.get("listDesc") or []}

    async def _tcbs_heatmap(self, exchange="ALL", industry="ALL", limit: int = 0,
                      sort: str = "mc") -> dict:
        """Heatmap theo cổ phiếu (giá, GTGD, ngoại, RSI, RS...). industry có thể là CSV mã ICB."""
        ex = (exchange or "ALL").upper()
        inds = [i.strip() for i in (industry or "ALL").upper().split(",") if i.strip()] or ["ALL"]
        for i in inds:
            scope(ex, i)
        r = await self._t("getMarketVolatility", {"exchange": ex, "industrys": ",".join(inds)})
        out = []
        for g in r.get("data") or []:
            stocks = sorted(g.get("data") or [], key=lambda s: s.get(sort) or 0, reverse=True)
            out.append({"exchange": g.get("e"), "industry": g.get("i"), "index": g.get("ii"),
                        "change_pct": g.get("ic"), "market_cap": g.get("mc"), "volume": g.get("vol"),
                        "value": g.get("val"), "foreign_net_value": g.get("fval"),
                        "stocks": stocks[:limit] if limit else stocks})
        res = {"unit": "VND (giá đồng, không phải nghìn)", "groups": out}
        if not any(g["stocks"] for g in out):
            res["note"] = ("TCBS không có heatmap cho scope này (đã thấy rỗng với VN30 và ALL; "
                           "HOSE và theo ngành chạy được)")
        return res

    # ---------- ngành ----------
    async def _tcbs_sector_list(self) -> dict:
        r = await self._t("getIndustries", {"x-language": "vi"}, ttl=86400)
        return {"industries": r.get("listIndustry") or []}

    async def _tcbs_money_flow(self, industries: str = "ALL", days: int = 30) -> dict:
        """FMI: tỷ trọng GTGD của top-5 mã hút tiền trong ngành (0-1)."""
        codes = [c.strip().upper() for c in industries.split(",") if c.strip()]
        if not codes or any(c != "ALL" and not _ICB.match(c) for c in codes):
            raise BadScope("industries: CSV mã ICB L2 4 số (hoặc ALL)")
        r = await self._t("getFiTimeSeries", {"industryCodes": ",".join(codes)})
        res = {}
        for g in r.get("data") or []:
            res[g["industryCode"]] = _tail(
                [{"date": s["tradingDate"], "fmi": s["fmi"]} for s in g.get("seriesList") or []], days)
        return {"data": res}

    # ---------- định tuyến nguồn ----------
    # MDS_MARKET_SOURCE: derived (mặc định; tự tính từ VNDirect/SSI) | tcbs | auto (tcbs, lỗi -> derived)
    def _derived(self):
        if self._d is None:
            from .market_derived import DerivedMarket
            self._d = DerivedMarket()
        return self._d

    async def _route(self, tcbs, derived) -> dict:
        mode = settings.market_source
        if mode == "tcbs":
            return await tcbs()
        if mode == "auto":
            try:
                return await tcbs()
            except Exception as e:  # noqa: BLE001 - TCBS chết/bị chặn -> dùng nguồn tự tính
                log.warning("TCBS market lỗi (%s: %s) -> dùng nguồn tự tính", type(e).__name__, e)
        res = await derived()
        res["_source"] = "derived:vndirect+ssi"
        return res

    async def breadth(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        ex, ind = scope(exchange, industry)
        return await self._route(lambda: self._tcbs_breadth(ex, ind, days),
                                 lambda: self._derived().breadth(ex, ind, days))

    async def foreign(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        ex, ind = scope(exchange, industry)
        return await self._route(lambda: self._tcbs_foreign(ex, ind, days),
                                 lambda: self._derived().foreign(ex, ind, days))

    async def flow(self, exchange="ALL", industry="ALL", days: int = 30) -> dict:
        ex, ind = scope(exchange, industry)
        return await self._route(lambda: self._tcbs_flow(ex, ind, days),
                                 lambda: self._derived().flow(ex, ind, days))

    async def index(self, exchange="ALL", industry="ALL", days: int = 0) -> dict:
        ex, ind = scope(exchange, industry)
        return await self._route(lambda: self._tcbs_index(ex, ind, days),
                                 lambda: self._derived().index(ex, ind, days))

    async def leaders(self, exchange="ALL", industry="ALL") -> dict:
        ex, ind = scope(exchange, industry)
        return await self._route(lambda: self._tcbs_leaders(ex, ind),
                                 lambda: self._derived().leaders(ex, ind))

    async def heatmap(self, exchange="ALL", industry="ALL", limit: int = 0,
                      sort: str = "mc") -> dict:
        ex = (exchange or "ALL").upper()
        inds = [i.strip() for i in (industry or "ALL").upper().split(",") if i.strip()] or ["ALL"]
        for i in inds:
            scope(ex, i)
        return await self._route(lambda: self._tcbs_heatmap(ex, industry, limit, sort),
                                 lambda: self._derived().heatmap(ex, inds, limit, sort))

    async def sector_list(self) -> dict:
        return await self._route(self._tcbs_sector_list, lambda: self._derived().sector_list())

    async def money_flow(self, industries: str = "ALL", days: int = 30) -> dict:
        codes = [c.strip().upper() for c in industries.split(",") if c.strip()]
        if not codes or any(c != "ALL" and not _ICB.match(c) for c in codes):
            raise BadScope("industries: CSV mã ICB L2 4 số (hoặc ALL)")
        return await self._route(lambda: self._tcbs_money_flow(industries, days),
                                 lambda: self._derived().money_flow(codes, days))

    # ---------- tổng hợp ----------
    async def market_overview(self, exchange: str = "HOSE") -> dict:
        """Snapshot một cửa: độ rộng + ngoại + dòng tiền (GTGD/vốn hoá) + dẫn dắt."""
        ex, _ = scope(exchange, "ALL")
        b, f, fl, ld = await asyncio.gather(
            self.breadth(ex, "ALL", 5), self.foreign(ex, "ALL", 5),
            self.flow(ex, "ALL", 5), self.leaders(ex, "ALL"))
        fd = f["data"]
        return {"_source": b.get("_source", "tcbs"), "exchange": ex,
                "breadth": {"latest": (b["data"] or [None])[-1], "last5": b["data"]},
                "foreign": {"latest": (fd or [None])[-1],
                            "net_5d": sum(x["net_value"] for x in fd) if fd else None},
                "flow": {"latest": (fl["data"] or [None])[-1]},
                "leaders": {"period": ld["period"], "gainers": ld["gainers"][:5],
                            "losers": ld["losers"][:5]}}

    async def sector_overview(self) -> dict:
        """Snapshot toàn bộ ngành ICB L2: chỉ số, %thay đổi, GTGD, ngoại ròng, FMI mới nhất."""
        inds = (await self.sector_list())["industries"]
        codes = [i["code"] for i in inds]
        names = {i["code"]: i["name"] for i in inds}
        hm, fmi = await asyncio.gather(self.heatmap("ALL", ",".join(codes), limit=1),
                                       self.money_flow(",".join(codes), 1))
        rows = []
        for g in hm["groups"]:
            c = g["industry"]
            f = (fmi["data"].get(c) or [{}])[-1]
            rows.append({"industry": c, "name": names.get(c), "index": g["index"],
                         "change_pct": g["change_pct"], "market_cap": g["market_cap"],
                         "value": g["value"], "foreign_net_value": g["foreign_net_value"],
                         "fmi": f.get("fmi"), "fmi_date": f.get("date")})
        rows.sort(key=lambda x: x["change_pct"] or 0, reverse=True)
        return {"_source": hm.get("_source", "tcbs"), "unit": "VND", "sectors": rows}


_svc: Optional[MarketService] = None


def get_market_service() -> MarketService:
    global _svc
    if _svc is None:
        _svc = MarketService()
    return _svc
