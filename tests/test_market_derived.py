"""Market/sector tự tính từ dữ liệu từng mã (offline, nguồn giả)."""
import asyncio

import pytest

from market_data.config import settings
from market_data.market_derived import DerivedMarket
from market_data.market_service import MarketService


def _r(fl, b, c, v, f, m, q=1000):
    return {"fl": fl, "b": b, "c": c, "v": v, "q": q, "f": f, "m": m}


DAYS = [
    {"date": "2026-10-29", "complete": True, "rows": {
        "AAA": _r("HOSE", 10, 10.5, 100, 5, 1000), "BBB": _r("HOSE", 20, 19, 300, -10, 3000),
        "CCC": _r("HNX", 5, 5, 50, 0, 500), "DDD": _r("HOSE", 8, 8.8, 60, 2, 800)}},
    {"date": "2026-10-30", "complete": True, "rows": {
        # AAA +10% (vốn hoá 1100 -> prev 1000), BBB -5% (cap 2850 -> prev 3000), CCC đứng, DDD thiếu ngoại
        "AAA": _r("HOSE", 10, 11, 120, 6, 1100), "BBB": _r("HOSE", 20, 19, 280, -20, 2850),
        "CCC": _r("HNX", 5, 5, 40, 1, 500), "DDD": _r("HOSE", 8, 8, 10, None, None)}},
]


class FakeSrc:
    def trading_days(self, n):
        return [d["date"] for d in DAYS][-n:]

    def days(self, ds):
        return [d for d in DAYS if d["date"] in ds]

    def industries(self):
        return {"8300": {"name": "Ngân hàng", "symbols": {"AAA", "BBB"}},
                "8600": {"name": "Bất động sản", "symbols": {"CCC", "DDD"}}}

    def members(self, g):
        return {"AAA", "CCC"}

    def index_series(self, ex, n):
        return [{"date": "2026-10-29", "index": 1000.0, "volume": 1},
                {"date": "2026-10-30", "index": 990.0, "volume": 2}][-n:]


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setattr(settings, "market_source", "derived")
    ms = MarketService(fa=object())
    ms._d = DerivedMarket(FakeSrc())
    return ms


def run(c):
    return asyncio.run(c)


def test_breadth_dem_theo_pham_vi(svc):
    r = run(svc.breadth("HOSE", "ALL", 5))
    last = r["data"][-1]
    assert (last["advancing"], last["declining"], last["unchanged"]) == (1, 1, 1)  # AAA, BBB, DDD
    assert r["_source"].startswith("derived")
    hnx = run(svc.breadth("HNX", "ALL", 5))["data"][-1]
    assert hnx["unchanged"] == 1 and hnx["advancing"] == 0


def test_breadth_loc_theo_nganh_va_ro(svc):
    assert run(svc.breadth("ALL", "8300", 5))["data"][-1]["advancing"] == 1
    # VN30 giả = {AAA, CCC}
    v = run(svc.breadth("VN30", "ALL", 5))["data"][-1]
    assert (v["advancing"], v["unchanged"]) == (1, 1)


def test_foreign_cong_don_va_bo_ngay_thieu(svc):
    r = run(svc.foreign("ALL", "ALL", 5))
    assert [x["net_value"] for x in r["data"]] == [-3, -13]  # ngày 2 bỏ qua mã thiếu ngoại (None)
    assert r["data"][-1]["cumulative"] == -16


def test_flow_value_to_cap(svc):
    x = run(svc.flow("HOSE", "ALL", 5))["data"][-1]
    assert x["trading_value"] == 410 and x["market_cap"] == 3950
    assert x["market_cap_weight"] == pytest.approx(3950 / 4450, abs=1e-4)


def test_index_san_lay_chi_so_that_nganh_thi_tu_dung(svc):
    r = run(svc.index("HOSE", "ALL", 2))
    assert r["data"][-1]["index"] == 990.0 and r["reference"] == 1000.0
    nh = run(svc.index("ALL", "8300", 5))
    assert nh["derived"] is True
    # ngày 1: AAA +5% (prev 1000/1.05), BBB -5% (prev 3000/0.95) -> -2.683%
    # ngày 2: AAA +10% (prev 1000), BBB -5% (prev 3000) -> (100 - 150)/4000 = -1.25%
    d1 = (1000 / 1.05 * 0.05 - 3000 / 0.95 * 0.05) / (1000 / 1.05 + 3000 / 0.95)
    assert nh["data"][-1]["index"] == pytest.approx(100 * (1 + d1) * (1 - 0.0125), abs=0.01)


def test_leaders_dong_gop_va_diem(svc):
    r = run(svc.leaders("HOSE", "ALL"))
    assert r["period"] == "2026-10-30" and r["approx"] is True
    assert r["gainers"][0]["symbol"] == "AAA" and r["losers"][0]["symbol"] == "BBB"
    assert r["gainers"][0]["points"] == pytest.approx(1000 * (1000 / 4000) * 0.1, abs=0.01)  # DDD thiếu vốn hoá -> loại khỏi mẫu số


def test_fmi_va_sector_overview_ghep_dung_hinh_dang(svc):
    f = run(svc.money_flow("8300", 5))["data"]["8300"]
    assert f[-1]["fmi"] == 1.0  # chỉ 2 mã, top-5 = toàn bộ
    ov = run(svc.sector_overview())
    codes = {s["industry"]: s for s in ov["sectors"]}
    assert codes["8300"]["name"] == "Ngân hàng" and codes["8300"]["foreign_net_value"] == -14


def test_route_auto_roi_ve_derived_khi_tcbs_chet(monkeypatch):
    monkeypatch.setattr(settings, "market_source", "auto")

    class Dead:
        async def _tool(self, *a, **k):
            raise RuntimeError("403 Cloudflare")

    ms = MarketService(fa=Dead())
    ms._d = DerivedMarket(FakeSrc())
    r = run(ms.breadth("HOSE", "ALL", 5))
    assert r["_source"].startswith("derived") and r["data"]
