"""Offline test cho nguồn FA VNDirect finfo + chuỗi fallback TCBS -> VNDirect -> vnstock."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data.providers.fa import vndirect_fa as vf  # noqa: E402

MODELS = {
    "1": {"name": "BALANCESHEET", "form": "NON_FINANCE", "desc": "", "items": {
        "12700": {"vi": "TỔNG CỘNG TÀI SẢN", "en": "TOTAL ASSETS", "level": 0, "order": 1}}},
    "2": {"name": "INCOME", "form": "NON_FINANCE", "desc": "", "items": {
        "23000": {"vi": "LNST công ty mẹ", "en": "NI parent", "level": 1, "order": 1}}},
    "102": {"name": "INCOME", "form": "BANK", "desc": "", "items": {}},
    "101": {"name": "BALANCESHEET", "form": "BANK", "desc": "", "items": {}},
}


def _fa(tmp_path, rows, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    f._models = MODELS
    monkeypatch.setattr(vf, "_paged", lambda path, q, sort, **k: rows)
    return f


def _row(mt, item, date, val):
    return {"modelType": float(mt), "itemCode": float(item), "fiscalDate": date, "numericValue": val}


def test_statement_nam_khoa_chuan_va_thieu_tuong_minh(tmp_path, monkeypatch):
    rows = [_row(2, 23000, "2025-12-31", 100.0), _row(2, 21001, "2025-12-31", 1000.0),
            _row(2, 23000, "2024-12-31", 80.0), _row(2, 21001, "2024-12-31", 900.0),
            _row(1, 12700, "2025-12-31", 5.0)]            # dòng của báo cáo khác phải bị loại
    d = _fa(tmp_path, rows, monkeypatch).statement("fpt", "income", "year", 2024)
    assert d["symbol"] == "FPT" and d["_source"] == "vndirect" and d["currency"] == "VND"
    assert d["asof"] == "2025-12-31" and d["company_form"] == "NON_FINANCE" and d["model_type"] == 2
    assert [p["period"] for p in d["periods"]] == ["2025", "2024"]            # mới nhất trước
    kf = d["periods"][0]["key_figures"]
    assert kf["net_income_parent"] == 100.0 and kf["revenue"] == 1000.0
    assert kf["gross_profit"] is None                                          # không có -> null, không phải 0
    assert "gross_profit" in d["meta"]["missing_fields"] and "revenue" not in d["meta"]["missing_fields"]
    assert d["items"]["23000"]["en"] == "NI parent" and "12700" not in d["items"]


def test_statement_quy_nhan_nhan_Q(tmp_path, monkeypatch):
    rows = [_row(2, 23000, "2026-09-30", 7.0), _row(2, 23000, "2026-06-30", 6.0)]
    d = _fa(tmp_path, rows, monkeypatch).statement("FPT", "income", "quarter")
    assert [p["period"] for p in d["periods"]] == ["2026-Q3", "2026-Q2"]
    assert d["basis"] == "standalone" and d["period"] == "quarter"


def test_statement_khong_co_du_lieu_thi_loi(tmp_path, monkeypatch):
    with pytest.raises(vf.FinfoError):
        _fa(tmp_path, [], monkeypatch).statement("XXX", "income", "year")


def test_ngan_hang_chi_khoa_chung(tmp_path, monkeypatch):
    rows = [_row(102, 23000, "2025-12-31", 35.0)]
    d = _fa(tmp_path, rows, monkeypatch).statement("VCB", "income", "year")
    assert d["company_form"] == "BANK"
    assert set(d["key_codes"]) == {"net_income_parent", "net_income", "pretax_profit"}   # không có revenue/gross_profit


def test_ratios_roe_nam_va_ttm_quy(tmp_path, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    f._models = MODELS
    inc = {"2026-03-31": 10, "2026-06-30": 20, "2026-09-30": 30, "2025-12-31": 40, "2025-09-30": 99}
    bal = {"2026-09-30": (1000, 100), "2026-06-30": (900, 100), "2026-03-31": (800, 100),
           "2025-12-31": (700, 100), "2025-09-30": (600, 100)}

    def fake_statement(sym, kind, period="year", from_year=None):
        data = inc if kind == "income" else bal
        ps = []
        for fd in sorted(data, reverse=True):
            if kind == "income":
                kf = {"net_income_parent": data[fd], "revenue": 200.0, "gross_profit": 50.0}
            else:
                eq, mi = data[fd]
                kf = {"total_assets": eq * 2, "total_equity": eq, "minority_interest": mi,
                      "short_term_debt": 10.0, "long_term_debt": 30.0, "total_liabilities": eq}
            ps.append({"period": fd, "fiscal_date": fd, "key_figures": kf, "values": {}})
        return {"periods": ps, "period": period, "asof": ps[0]["fiscal_date"], "company_form": "NON_FINANCE"}

    monkeypatch.setattr(f, "statement", fake_statement)
    monkeypatch.setattr(f, "valuation", lambda s: {"asof": "2026-11-06", "pe": 9.0})
    r = f.ratios("FPT", "quarter")
    last = r["periods"][0]                       # 2026-09-30: TTM = 4 quý gần nhất (40+10+20+30), bỏ 2025-09-30
    assert last["fiscal_date"] == "2026-09-30"
    assert last["roe"] == round((40 + 10 + 20 + 30) / (1000 - 100), 6)       # TTM / VCSH mẹ cuối kỳ
    assert last["net_margin"] == round(30 / 200, 6) and last["gross_margin"] == round(50 / 200, 6)
    assert last["debt_to_equity"] == round(40 / 1000, 6)
    assert r["periods"][-1]["roe"] is None       # kỳ đầu chưa đủ 4 quý -> null, không phải 0
    assert r["valuation"]["pe"] == 9.0


def test_ratios_loi_dinh_gia_khong_lam_hong_bctc(tmp_path, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    f._models = MODELS
    monkeypatch.setattr(f, "statement", lambda *a, **k: {
        "periods": [{"period": "2025", "fiscal_date": "2025-12-31",
                     "key_figures": {"net_income_parent": 1.0, "total_equity": 2.0, "total_assets": 4.0}}],
        "period": "year", "asof": "2025-12-31", "company_form": "BANK"})

    def boom(_):
        raise RuntimeError("mạng lỗi")
    monkeypatch.setattr(f, "valuation", boom)
    r = f.ratios("VCB", "year")
    assert r["valuation"] is None and r["periods"][0]["roe"] == 0.5
    assert "net_margin" in r["meta"]["missing_fields"]


# ------------------------------------------------------------------ chuỗi fallback của FAService
class _Svc:
    """FAService không khởi tạo bridge TCBS thật."""
    @staticmethod
    def make():
        from market_data.fa_service import FAService
        svc = FAService.__new__(FAService)
        return svc


async def _tcbs_loi():
    raise RuntimeError("302")


def test_fallback_tcbs_loi_dung_vndirect(monkeypatch):
    svc = _Svc.make()
    monkeypatch.setattr(svc, "_vndirect", lambda *a: {"_source": "vndirect", "periods": []})
    monkeypatch.setattr(svc, "_vnstock", lambda *a: pytest.fail("không được gọi vnstock khi vndirect sống"))
    r = asyncio.run(svc._tcbs_or_fallback(_tcbs_loi(), "fpt", "income", "year", None))
    assert r["_source"] == "vndirect" and r["_fallback_from"] == "tcbs:RuntimeError"


def test_fallback_vndirect_loi_dung_vnstock(monkeypatch):
    svc = _Svc.make()

    def vd_loi(*a):
        raise vf.FinfoError("HTTP 500")
    monkeypatch.setattr(svc, "_vndirect", vd_loi)
    monkeypatch.setattr(svc, "_vnstock", lambda *a: {"_source": "vnstock", "data": []})
    r = asyncio.run(svc._tcbs_or_fallback(_tcbs_loi(), "FPT", "income", "year", None))
    assert r["_source"] == "vnstock"
    assert r["_fallback_from"] == "tcbs:RuntimeError -> vndirect:FinfoError"


def test_fallback_het_nguon_nem_loi_cuoi(monkeypatch):
    svc = _Svc.make()

    def vd_loi(*a):
        raise vf.FinfoError("HTTP 500")

    class EntitlementError(Exception):
        pass

    def vns_loi(*a):
        raise EntitlementError("TIER_ROUTE")
    monkeypatch.setattr(svc, "_vndirect", vd_loi)
    monkeypatch.setattr(svc, "_vnstock", vns_loi)
    with pytest.raises(EntitlementError):
        asyncio.run(svc._tcbs_or_fallback(_tcbs_loi(), "FPT", "income", "year", None))


def test_api_entitlement_error_la_503():
    from fastapi import HTTPException

    from market_data.api import _fa

    class EntitlementError(Exception):
        pass

    async def boom():
        raise EntitlementError("Chức năng không thuộc quyền của cấp Khách")
    with pytest.raises(HTTPException) as ei:
        asyncio.run(_fa(boom()))
    assert ei.value.status_code == 503 and "Cộng đồng" in ei.value.detail
