"""Health/readiness: logic tổng hợp + endpoint (offline, probe được thay bằng giả)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from market_data import health_service as hs  # noqa: E402


def _svc(probes):
    svc = hs.HealthService()
    svc._probes = probes
    return svc


def _p(name, group, required, fn):
    return hs.Probe(name=name, group=group, check=fn, required=required)


def test_ready_khi_moi_nhom_bat_buoc_co_mot_nguon_ok():
    svc = _svc([
        _p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
        _p("ssi", hs.G_EOD_VN, True, lambda: (_ for _ in ()).throw(RuntimeError("chết"))),
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
        _p("tcbs-mcp", hs.G_FA_VN, True, lambda: "ok"),
        _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok"),
    ])
    asyncio.run(svc.check())
    ok, info = svc.ready()
    # ssi chết nhưng vndirect còn sống -> nhóm giá VN vẫn phục vụ được
    assert ok is True and info["not_ready"] is None
    assert svc.state.results["ssi"].status == hs.FAIL


def test_khong_ready_khi_mot_nhom_bat_buoc_chet_het():
    boom = lambda: (_ for _ in ()).throw(RuntimeError("chết"))  # noqa: E731
    svc = _svc([
        _p("vndirect", hs.G_EOD_VN, True, boom),
        _p("ssi", hs.G_EOD_VN, True, boom),
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
        _p("tcbs-mcp", hs.G_FA_VN, True, lambda: "ok"),
        _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok"),
    ])
    asyncio.run(svc.check())
    ok, info = svc.ready()
    assert ok is False and info["not_ready"] == [hs.G_EOD_VN]


def test_nguon_tuy_chon_chua_cau_hinh_la_skipped_khong_phai_fail():
    svc = _svc([
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
        _p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
        _p("tcbs-mcp", hs.G_FA_VN, True, lambda: "ok"),
        _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok"),
        _p("sec-edgar", "fa_us", False,
           lambda: (_ for _ in ()).throw(RuntimeError("chưa đặt MDS_SEC_USER_AGENT"))),
    ])
    asyncio.run(svc.check())
    assert svc.state.results["sec-edgar"].status == hs.SKIPPED
    assert svc.ready()[0] is True  # thiếu nguồn tuỳ chọn không chặn readiness


def test_nguon_bat_buoc_loi_la_fail_du_thong_bao_giong_chua_cau_hinh():
    svc = _svc([
        _p("vndirect", hs.G_EOD_VN, True,
           lambda: (_ for _ in ()).throw(RuntimeError("chưa đặt gì cả"))),
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
    ])
    asyncio.run(svc.check())
    assert svc.state.results["vndirect"].status == hs.FAIL


def test_probe_loi_nang_khong_lam_sap_check():
    def explode():
        raise KeyboardInterrupt("lỗi lạ")  # BaseException-ish, probe vẫn phải gói lại

    svc = _svc([_p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
                _p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
                _p("ecb", "macro", False, explode)])
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(svc.check())  # KeyboardInterrupt CỐ Ý không bị nuốt


def test_snapshot_co_truong_can_thiet_va_do_tre():
    svc = _svc([_p("vndirect", hs.G_EOD_VN, True, lambda: "3 nến"),
                _p("yahoo", hs.G_WORLD_PX, True, lambda: "AAPL"),
                _p("tcbs-mcp", hs.G_FA_VN, True, lambda: "ok"),
                _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok")])
    asyncio.run(svc.check())
    snap = svc.snapshot(verbose=True)
    assert snap["ready"] is True and snap["stale"] is False
    assert snap["checks_run"] == 1 and snap["age_sec"] is not None
    assert snap["summary"]["ok"] == 4
    assert snap["sources"]["vndirect"]["latency_ms"] is not None
    assert snap["sources"]["vndirect"]["detail"] == "3 nến"


def test_snapshot_truoc_khi_kiem_tra_lan_dau_la_stale_va_chua_ready():
    svc = _svc([_p("vndirect", hs.G_EOD_VN, True, lambda: "ok")])
    snap = svc.snapshot()
    assert snap["stale"] is True and snap["ready"] is False and snap["age_sec"] is None


def test_endpoint_ready_tra_503_khi_thieu_nguon():
    from fastapi.testclient import TestClient

    from market_data import api
    boom = lambda: (_ for _ in ()).throw(RuntimeError("chết"))  # noqa: E731
    svc = _svc([_p("vndirect", hs.G_EOD_VN, True, boom),
                _p("yahoo", hs.G_WORLD_PX, True, boom)])
    hs._health = svc
    try:
        with TestClient(api.app) as c:
            r = c.get("/health/ready?refresh=1")
            assert r.status_code == 503 and r.json()["ready"] is False
            assert c.get("/health/live").status_code == 200  # liveness KHÔNG phụ thuộc nguồn
            deps = c.get("/health/deps").json()
            assert deps["sources"]["vndirect"]["status"] == hs.FAIL
    finally:
        hs._health = None


def test_endpoint_ready_tra_200_khi_du_nguon():
    from fastapi.testclient import TestClient

    from market_data import api
    svc = _svc([_p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
                _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
                _p("tcbs-mcp", hs.G_FA_VN, True, lambda: "ok"),
                _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok")])
    hs._health = svc
    try:
        with TestClient(api.app) as c:
            r = c.get("/health/ready?refresh=1")
            assert r.status_code == 200 and r.json()["ready"] is True
            assert c.get("/health").json()["ready"] is True
    finally:
        hs._health = None


def test_vong_lap_dinh_ky_chay_nhieu_lan_va_khong_chet_vi_loi():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("lỗi vòng đầu")
        return "ok"

    async def run():
        svc = _svc([_p("vndirect", hs.G_EOD_VN, True, flaky),
                    _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok")])
        hs.settings.health_check_interval, old = 0.05, hs.settings.health_check_interval
        try:
            await svc.start_background()
            await asyncio.sleep(0.25)
            await svc.stop_background()
        finally:
            hs.settings.health_check_interval = old
        return svc

    svc = asyncio.run(run())
    assert svc.state.checks_run >= 2          # vòng lặp chạy lại sau lỗi
    assert svc.state.results["vndirect"].status == hs.OK  # đã tự hồi phục


def test_tat_vong_lap_khi_interval_0():
    async def run():
        svc = _svc([_p("vndirect", hs.G_EOD_VN, True, lambda: "ok")])
        hs.settings.health_check_interval, old = 0, hs.settings.health_check_interval
        try:
            await svc.start_background()
            await asyncio.sleep(0.05)
        finally:
            hs.settings.health_check_interval = old
        return svc

    svc = asyncio.run(run())
    assert svc._task is None and svc.state.checks_run == 0


def test_build_probes_bao_phu_moi_nguon():
    names = {p.name for p in hs.build_probes()}
    assert {"yahoo", "tcbs-mcp", "sec-edgar", "worldbank", "imf",
            "us-treasury", "ecb", "fred"} <= names
    assert any(p.required and p.group == hs.G_EOD_VN for p in hs.build_probes())


@pytest.mark.skipif(os.getenv("MDS_LIVE") != "1",
                    reason="set MDS_LIVE=1 để probe nguồn thật")
def test_live_probe_cac_nguon_that():
    svc = hs.get_health_service()
    asyncio.run(svc.check())
    snap = svc.snapshot()
    assert snap["ready"] is True, snap["sources"]


def test_khong_ready_khi_tcbs_fa_chet_du_gia_con_song():
    boom = lambda: (_ for _ in ()).throw(RuntimeError("HTTP 503"))  # noqa: E731
    svc = _svc([
        _p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
        _p("tcbs-mcp", hs.G_FA_VN, True, boom),
        _p("vnstock-fa", hs.G_FA_VN, True, boom),
        _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok"),
    ])
    asyncio.run(svc.check())
    ok, info = svc.ready()
    assert ok is False and info["not_ready"] == [hs.G_FA_VN]


def test_probe_tcbs_redirect_ve_trang_chu_la_fail(monkeypatch):
    import requests

    from market_data import fa_service

    class _R:
        status_code = 302
        headers = {"location": "https://www.tcbs.com.vn/", "content-type": "text/html"}
        text = ""

    monkeypatch.setattr(fa_service.get_fa_service(), "token_present", lambda: True)
    monkeypatch.setattr(requests, "get", lambda *a, **k: _R())
    with pytest.raises(RuntimeError, match="chuyển hướng"):
        hs._probe_tcbs()


def test_fa_van_ready_khi_tcbs_chet_nhung_vnstock_song():
    boom = lambda: (_ for _ in ()).throw(RuntimeError("403"))  # noqa: E731
    svc = _svc([
        _p("vndirect", hs.G_EOD_VN, True, lambda: "ok"),
        _p("yahoo", hs.G_WORLD_PX, True, lambda: "ok"),
        _p("tcbs-mcp", hs.G_FA_VN, True, boom),
        _p("vnstock-fa", hs.G_FA_VN, True, lambda: "ok"),
        _p("vndirect-market", hs.G_MARKET_VN, True, lambda: "ok"),
    ])
    asyncio.run(svc.check())
    assert svc.ready()[0] is True
    assert svc.state.results["tcbs-mcp"].status == hs.FAIL  # vẫn hiện lỗi ở /health/deps
