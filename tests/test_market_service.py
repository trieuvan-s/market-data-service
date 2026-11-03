import asyncio

import pytest

from market_data.config import settings
from market_data.fa_service import _TTLCache
from market_data.market_service import BadScope, MarketService, scope


@pytest.fixture(autouse=True)
def _tcbs_source(monkeypatch):
    """Các test dưới đây kiểm logic chuẩn hoá của đường TCBS; đường derived có file test riêng."""
    monkeypatch.setattr(settings, "market_source", "tcbs")


class FakeFA:
    def __init__(self, payloads):
        self.payloads, self.calls = payloads, []

    async def _tool(self, name, args, key, ttl=None):
        self.calls.append((name, args, ttl))
        return self.payloads[name.replace("tcinvest-", "")]


def run(c):
    return asyncio.run(c)


def test_scope_rules():
    assert scope("hose", "all") == ("HOSE", "ALL")
    assert scope("ALL", "8300") == ("ALL", "8300")
    with pytest.raises(BadScope):
        scope("HOSE", "8300")
    with pytest.raises(BadScope):
        scope("XYZ", "ALL")
    with pytest.raises(BadScope):
        scope("ALL", "bank")


def test_foreign_sorted_deduped_cumulative_recomputed():
    fa = FakeFA({"getMarketForeignVal": {"data": [
        {"v": 30, "av": 999, "t": "03/10/26"},
        {"v": 10, "av": 999, "t": "01/10/26"},
        {"v": 5, "av": 999, "t": "02/10/26"},
        {"v": 20, "av": 999, "t": "02/10/26"},   # trùng ngày -> giữ bản cuối
    ]}})
    r = run(MarketService(fa).foreign("HOSE", "ALL", 0))
    assert [x["date"] for x in r["data"]] == ["2026-10-01", "2026-10-02", "2026-10-03"]
    assert [x["net_value"] for x in r["data"]] == [10, 20, 30]
    assert [x["cumulative"] for x in r["data"]] == [10, 30, 60]


def test_breadth_ratio_days_and_intraday_stamp():
    fa = FakeFA({"getMarketBreadth": {"b": [
        {"t": "01/10/26", "a": 1, "d": 1, "s": 2},
        {"t": "02/10/26 14:30", "a": 80, "d": 220, "s": 0}]}})
    r = run(MarketService(fa).breadth("HOSE", "ALL", 1))
    assert len(r["data"]) == 1 and r["data"][0]["date"] == "2026-10-02"
    assert r["data"][0]["adv_ratio"] == round(80 / 300, 4)


def test_short_ttl_passed_to_cache():
    fa = FakeFA({"getMarketLeader": {"topInc": 1, "topDesc": -1, "listInc": [], "listDesc": []}})
    run(MarketService(fa).leaders("VN30", "ALL"))
    assert fa.calls[0][2] == 60


def test_cache_per_entry_ttl():
    c = _TTLCache(1000)
    c.set("a", 1, ttl=-1)
    c.set("b", 2)
    assert c.get("a") is None and c.get("b") == 2
