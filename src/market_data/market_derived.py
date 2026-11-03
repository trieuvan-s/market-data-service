"""Market & Sector TỰ TÍNH từ dữ liệu từng mã (VNDirect/SSI) — thay TCBS MCP bị Cloudflare chặn.

Cùng hình dạng trả về với MarketService (TCBS) để consumer không phải đổi gì, nhưng có vài
khác biệt PHẢI nói rõ:
- Độ rộng/ngoại/dòng tiền/FMI: tính trực tiếp từ số liệu từng mã -> khớp bản chất, theo NGÀY
  (không có điểm trong phiên).
- Chỉ số sàn/rổ: lấy chỉ số thật (VNINDEX, HNX, UPCOM, VN30, HNX30).
- Chỉ số NGÀNH: không có chỉ số niêm yết -> dựng theo vốn hoá (chuỗi liên hoàn, gốc 100).
- Đóng góp điểm (leaders): quy theo tỷ trọng vốn hoá TOÀN BỘ, không phải free-float như HOSE
  -> xấp xỉ, gắn cờ `approx`.
Dữ liệu ngày hôm nay có thể chưa đủ (ngoại/vốn hoá về chậm hơn giá): mục thiếu là None.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

from .providers.market.vndirect_market import INDEX_SYMBOL, VNDirectMarketSource

_PRICE_UNIT = 1000  # nguồn: nghìn đồng -> trả về đồng (khớp ghi chú heatmap TCBS)


def _chg(r: dict) -> Optional[float]:
    b, c = r.get("b"), r.get("c")
    return (c / b - 1) if b and c else None


def _sum(rows, key) -> Optional[float]:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return sum(vals) if vals else None


def _top_value_share(rows: list[dict], k: int = 5) -> Optional[float]:
    vals = sorted((r["v"] for r in rows if r.get("v")), reverse=True)
    tot = sum(vals)
    return round(sum(vals[:k]) / tot, 4) if tot else None


class DerivedMarket:
    def __init__(self, source: Optional[VNDirectMarketSource] = None) -> None:
        if source is None:
            from .config import settings
            source = VNDirectMarketSource(settings.market_cache_dir,
                                          today_ttl=settings.market_cache_ttl)
        self.src = source

    # ------------------------------------------------------------ phạm vi
    def _scope(self, ex: str, ind: str) -> set[str] | None:
        """Tập mã trong (exchange, industry); None = toàn thị trường."""
        if ind != "ALL":
            return set((self.src.industries().get(ind) or {}).get("symbols") or ())
        if ex in ("VN30", "HNX30"):
            return set(self.src.members(ex))
        return None

    @staticmethod
    def _in(code: str, r: dict, ex: str, codes: set[str] | None) -> bool:
        if codes is not None and code not in codes:
            return False
        return ex in ("ALL", "VN30", "HNX30") or r.get("fl") == ex

    def _slice(self, day: dict, ex: str, ind: str) -> dict[str, dict]:
        codes = self._scope(ex, ind)
        return {c: r for c, r in day["rows"].items() if self._in(c, r, ex, codes)}

    async def _load(self, n: int) -> list[dict]:
        def run() -> list[dict]:
            return self.src.days(self.src.trading_days(n))
        return await asyncio.to_thread(run)

    # ------------------------------------------------------------ chuỗi
    async def breadth(self, ex: str, ind: str, days: int) -> dict:
        out = []
        for d in await self._load(days or 30):
            rs = list(self._slice(d, ex, ind).values())
            a = sum(1 for r in rs if (_chg(r) or 0) > 0)
            dn = sum(1 for r in rs if (_chg(r) or 0) < 0)
            u = sum(1 for r in rs if r.get("b") and r.get("c") and _chg(r) == 0)
            n = a + dn + u
            out.append({"date": d["date"], "asof": d["date"], "advancing": a, "declining": dn,
                        "unchanged": u, "adv_ratio": round(a / n, 4) if n else None})
        return {"exchange": ex, "industry": ind, "data": out}

    async def foreign(self, ex: str, ind: str, days: int) -> dict:
        rows, cum = [], 0.0
        for d in await self._load(days or 30):
            net = _sum(self._slice(d, ex, ind).values(), "f")
            if net is None:
                continue
            cum += net
            rows.append({"date": d["date"], "net_value": net, "cumulative": cum})
        return {"exchange": ex, "industry": ind, "unit": "VND",
                "note": "net_value>0 = ngoại mua ròng; cumulative tính từ đầu cửa sổ trả về",
                "data": rows}

    async def flow(self, ex: str, ind: str, days: int) -> dict:
        rows = []
        for d in await self._load(days or 30):
            sl = list(self._slice(d, ex, ind).values())
            tot_cap = _sum(d["rows"].values(), "m")
            cap, val = _sum(sl, "m"), _sum(sl, "v")
            rows.append({"date": d["date"], "trading_value": val, "market_cap": cap,
                         "market_cap_weight": round(cap / tot_cap, 4) if cap and tot_cap else None,
                         "value_to_cap": round(val / cap, 6) if val is not None and cap else None})
        return {"exchange": ex, "industry": ind, "unit": "VND",
                "note": "value_to_cap = GTGD / vốn hoá (tỷ lệ 0-1)", "data": rows}

    async def index(self, ex: str, ind: str, days: int) -> dict:
        n = days or 60
        if ind == "ALL" and ex in INDEX_SYMBOL:
            rows = await asyncio.to_thread(self.src.index_series, ex, n)
            data = [{"time": r["date"], "index": r["index"], "volume": r["volume"]} for r in rows]
            return {"exchange": ex, "industry": ind,
                    "reference": data[-2]["index"] if len(data) > 1 else None,
                    "data": data[-n:]}
        # ngành / ALL: chuỗi liên hoàn theo vốn hoá phiên trước (gốc 100)
        level, data = 100.0, []
        for d in await self._load(n):
            sl = self._slice(d, ex, ind).values()
            num = den = vol = 0.0
            for r in sl:
                ch, m, c, b = _chg(r), r.get("m"), r.get("c"), r.get("b")
                if ch is None or not m or not c or not b:
                    continue
                prev = m * b / c  # vốn hoá phiên trước = vốn hoá nay × tham chiếu/đóng cửa
                num += prev * ch
                den += prev
                vol += r.get("q") or 0
            if den:
                level *= 1 + num / den
            data.append({"time": d["date"], "index": round(level, 2), "volume": vol})
        return {"exchange": ex, "industry": ind, "reference": 100.0, "derived": True,
                "note": "chỉ số tự dựng theo vốn hoá, gốc 100 tại đầu cửa sổ — KHÔNG phải chỉ số niêm yết",
                "data": data}

    # ------------------------------------------------------------ dẫn dắt
    async def leaders(self, ex: str, ind: str) -> dict:
        days = await self._load(1)
        if not days:
            return {"exchange": ex, "industry": ind, "period": None, "gainers": [], "losers": [],
                    "top_gain_points": None, "top_loss_points": None, "approx": True}
        d = days[-1]
        sl = self._slice(d, ex, ind)
        prev = {c: r["m"] * r["b"] / r["c"] for c, r in sl.items()
                if r.get("m") and r.get("b") and r.get("c")}
        den = sum(prev.values())
        idx_prev = None
        if ind == "ALL" and ex in INDEX_SYMBOL:
            ser = await asyncio.to_thread(self.src.index_series, ex, 2)
            idx_prev = ser[-2]["index"] if len(ser) > 1 else None
        items = []
        for c, p in prev.items():
            r = sl[c]
            ch = _chg(r)
            contrib = p / den * ch  # đóng góp vào % thay đổi của phạm vi
            items.append({"symbol": c, "price": round(r["c"] * _PRICE_UNIT), "change_pct": round(ch * 100, 2),
                          "contribution_pct": round(contrib * 100, 4),
                          "points": round(contrib * idx_prev, 2) if idx_prev else None,
                          "value": r.get("v")})
        gain = sorted((i for i in items if i["contribution_pct"] > 0),
                      key=lambda i: -i["contribution_pct"])
        loss = sorted((i for i in items if i["contribution_pct"] < 0),
                      key=lambda i: i["contribution_pct"])
        key = "points" if idx_prev else "contribution_pct"
        return {"exchange": ex, "industry": ind, "period": d["date"], "approx": True,
                "note": "đóng góp tính theo vốn hoá toàn bộ (không free-float) -> xấp xỉ",
                "top_gain_points": round(sum(i[key] for i in gain[:10]), 4),
                "top_loss_points": round(sum(i[key] for i in loss[:10]), 4),
                "gainers": gain[:10], "losers": loss[:10]}

    # ------------------------------------------------------------ heatmap
    async def heatmap(self, ex: str, inds: list[str], limit: int, sort: str) -> dict:
        keymap = {"mc": "market_cap", "val": "value", "vol": "volume", "chg": "change_pct"}
        skey = keymap.get(sort, "market_cap")
        days = await self._load(1)
        groups = []
        if days:
            d = days[-1]
            for ind in inds:
                sl = self._slice(d, ex, ind)
                stocks, num, den = [], 0.0, 0.0
                for c, r in sl.items():
                    ch = _chg(r)
                    stocks.append({"symbol": c, "price": round(r["c"] * _PRICE_UNIT) if r.get("c") else None,
                                   "change_pct": round(ch * 100, 2) if ch is not None else None,
                                   "volume": r.get("q"), "value": r.get("v"),
                                   "market_cap": r.get("m"), "foreign_net_value": r.get("f")})
                    if ch is not None and r.get("m") and r.get("c") and r.get("b"):
                        p = r["m"] * r["b"] / r["c"]
                        num, den = num + p * ch, den + p
                stocks.sort(key=lambda s: s.get(skey) or 0, reverse=True)
                groups.append({"exchange": ex, "industry": ind, "index": None,
                               "change_pct": round(num / den * 100, 2) if den else None,
                               "market_cap": _sum(sl.values(), "m"), "volume": _sum(sl.values(), "q"),
                               "value": _sum(sl.values(), "v"), "foreign_net_value": _sum(sl.values(), "f"),
                               "date": d["date"], "stocks": stocks[:limit] if limit else stocks})
        return {"unit": "VND (giá đồng, không phải nghìn)", "groups": groups}

    # ------------------------------------------------------------ ngành
    async def sector_list(self) -> dict:
        inds = await asyncio.to_thread(self.src.industries)
        return {"industries": [{"code": c, "name": v["name"]} for c, v in sorted(inds.items())]}

    async def money_flow(self, codes: list[str], days: int) -> dict:
        """FMI = tỷ trọng GTGD của 5 mã hút tiền nhất trong ngành (0-1), theo ngày."""
        loaded = await self._load(days or 30)
        res: dict[str, list[dict]] = {}
        for code in codes:
            ser = []
            for d in loaded:
                sl = list(self._slice(d, "ALL", code).values())
                ser.append({"date": d["date"], "fmi": _top_value_share(sl)})
            res[code] = ser
        return {"data": res}
