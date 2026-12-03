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


def test_ngan_hang_cung_bo_khoa_nhung_khong_ap_dung_la_null_co_ly_do(tmp_path, monkeypatch):
    rows = [_row(102, 23000, "2025-12-31", 35.0), _row(102, 23001, "2025-12-31", 4500.0),
            _row(102, 421701, "2025-12-31", 90.0)]
    d = _fa(tmp_path, rows, monkeypatch).statement("VCB", "income", "year")
    assert d["company_form"] == "BANK"
    nf = _fa(tmp_path, [_row(2, 23000, "2025-12-31", 1.0)], monkeypatch).statement("FPT", "income", "year")
    assert set(d["key_codes"]) == set(nf["key_codes"])                        # shape bất biến theo loại hình
    kf = d["periods"][0]["key_figures"]
    assert kf["eps_basic"] == 4500.0 and kf["total_operating_income"] == 90.0
    assert kf["revenue"] is None and "BANK" in d["meta"]["missing_fields"]["revenue"]   # null + lý do, không phải 0
    assert d["key_codes"]["revenue"] is None and d["key_codes"]["total_operating_income"] == 421701
    assert "net_interest_income" in d["meta"]["missing_fields"]               # có mã nhưng kỳ này không có số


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
        return FAService.__new__(FAService)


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


def test_api_loi_gom_nhom_cua_bridge_mcp_la_503_khong_phai_502():
    """Lỗi kết nối TCBS bị anyio gói thành nhóm (`.exceptions`) -> 503 có nghĩa.

    Nhận diện qua thuộc tính `.exceptions`, KHÔNG dùng `except ExceptionGroup`:
    ExceptionGroup chỉ là builtin từ Python 3.11, còn repo hỗ trợ 3.10+.
    """
    from fastapi import HTTPException

    from market_data.api import _fa

    class _Nhom(Exception):                      # giả ExceptionGroup, chạy được trên cả 3.10
        exceptions = (ConnectionError("Cloudflare chặn 403"),)

    async def boom():
        raise _Nhom("unhandled errors in a TaskGroup")
    with pytest.raises(HTTPException) as ei:
        asyncio.run(_fa(boom()))
    assert ei.value.status_code == 503
    assert "không kết nối được" in ei.value.detail and "ConnectionError" in ei.value.detail


# ------------------------------------------------------------------ schema=v2 (P0-B): shape bất biến
def test_v2_bctc_chi_tu_vndirect_khong_goi_tcbs_va_khong_fallback_hinh_khac(monkeypatch):
    svc = _Svc.make()
    called = []
    monkeypatch.setattr(svc, "_vndirect", lambda s, k, p, y: called.append(k) or {"_source": "vndirect", "periods": []})
    monkeypatch.setattr(svc, "_vnstock", lambda *a: pytest.fail("v2 không được rơi sang vnstock (khác shape)"))
    svc._bridge = None            # chạm TCBS sẽ AttributeError
    r = asyncio.run(svc.income("fpt", "quarter", None, "", "v2"))
    assert r["schema"] == "v2" and r["_source"] == "vndirect" and called == ["income"]


def test_v2_vndirect_loi_thi_nem_loi_chu_khong_doi_shape(monkeypatch):
    svc = _Svc.make()

    def boom(*a):
        raise vf.FinfoError("HTTP 500")
    monkeypatch.setattr(svc, "_vndirect", boom)
    monkeypatch.setattr(svc, "_vnstock", lambda *a: pytest.fail("không fallback ngầm"))
    with pytest.raises(vf.FinfoError):
        asyncio.run(svc.ratios("FPT", "year", None, "", "v2"))


def test_v2_nguon_khong_co_adapter_la_400_va_schema_sai_la_400():
    from market_data.market_service import BadScope
    svc = _Svc.make()
    with pytest.raises(BadScope, match="vndirect"):
        asyncio.run(svc.balance("FPT", "year", None, "tcbs", "v2"))
    with pytest.raises(BadScope, match="tcbs"):
        asyncio.run(svc.overview("FPT", "vnstock", "v2"))
    with pytest.raises(BadScope, match="schema không hợp lệ"):
        asyncio.run(svc.cashflow("FPT", "year", None, "", "v9"))


OV = {"exchange": "HOSE", "shortName": "FPT Corp", "industryIdLevel2": "9500", "industryIdLevel4": "9537",
      "industry": "Công nghệ Thông tin", "outstandingShare": 1885.7, "companyType": "CT", "ticker": "FPT"}


def test_v2_overview_tcbs_chuan_hoa_don_vi_va_thieu_la_null_co_ly_do():
    from market_data.fa_service import normalize_overview_v2
    d = normalize_overview_v2("FPT", OV, {"capitalize": 93438}, {"close": 49550, "asof": "2026-11-12"})
    assert d["schema"] == "v2" and d["_source"] == "tcbs" and d["currency"] == "VND"
    assert d["price_unit_vnd"] == 1                       # đồng, KHÔNG phải nghìn như /v1/ohlcv
    assert d["market_cap"] == 93438 * 1e9 and d["outstanding_shares"] == 1885.7 * 1e6    # tỷ đồng / triệu cp -> đơn vị gốc
    assert d["current_price"] == 49550 and d["exchange"] == "HOSE" and d["icb_l2"] == "9500"
    assert d["name"] is None and "name" in d["meta"]["missing_fields"] and "short_name" not in d["meta"]["missing_fields"]
    assert "reference" in d["meta"]["missing_fields"]["icb_l1"]
    # ratio/technical lỗi -> null + lý do, không phải 0, và vẫn trả được phần còn lại
    part = normalize_overview_v2("FPT", OV, RuntimeError("x"), RuntimeError("y"))
    assert part["current_price"] is None and part["market_cap"] is None and part["exchange"] == "HOSE"
    assert {"current_price", "market_cap"} <= set(part["meta"]["missing_fields"])


def test_v2_overview_goi_tcbs_va_khong_dung_vnstock(monkeypatch):
    svc = _Svc.make()
    monkeypatch.setattr(svc, "_vnstock", lambda *a: pytest.fail("vnstock 5 đã tắt, không được gọi"))

    async def tool(name, args, key, ttl=None):
        return {"tcinvest-getTickerOverview": OV, "tcinvest-getStockRatio": {"capitalize": 93438},
                "tcinvest-getTechnicalIndicator": {"listTechnicalIndicator": [
                    {"closePrice": 49550, "dateReport": "2026-11-12"}]}}[name]
    monkeypatch.setattr(svc, "_tool", tool)
    d = asyncio.run(svc.overview("fpt", "", "v2"))
    assert d["symbol"] == "FPT" and d["current_price"] == 49550 and d["asof"] == "2026-11-12"


def test_iso_day_tcbs():
    from market_data.fa_service import _iso_day
    assert _iso_day("12/11/2026") == "2026-11-12" and _iso_day("2026-11-12T00:00:00.000+07:00") == "2026-11-12"
    assert _iso_day("quý 3") is None and _iso_day(None) is None


def test_tcbs_v1_gan_nhan_source_khong_nham_voi_fallback(monkeypatch):
    svc = _Svc.make()

    async def ok():
        return {"result": [{"year": 2025}]}
    r = asyncio.run(svc._tcbs_or_fallback(ok(), "FPT", "ratio", "year"))
    assert r["_source"] == "tcbs" and "_fallback_from" not in r


# ------------------------------------------------------------------ P1-B: phân ngành + screen theo lô
def _cls_rows():
    return [{"code": "8300", "level": 2, "name": "Ngân hàng", "name_en": "Banks", "symbols": ["ACB", "VCB", "XXX"]},
            {"code": "8000", "level": 1, "name": "Tài chính", "name_en": "Fin", "symbols": ["ACB", "VCB", "XXX"]}]


def test_industry_tra_ngay_va_peers(tmp_path, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    f._cls = (10 ** 12, _cls_rows())                                   # cache còn hạn
    monkeypatch.setattr(vf, "_get", lambda p, q: {"data": [{"companyName": "NH ACB", "shortName": "ACB",
                                                            "floor": "HOSE", "status": "listed", "listedDate": "2006-11-21"}]})
    d = f.industry("acb")
    assert d["icb"]["l2"] == {"code": "8300", "name": "Ngân hàng"} and d["exchange"] == "HOSE"
    assert d["peers"]["symbols"] == ["VCB", "XXX"] and d["peers"]["count"] == 2     # không gồm chính nó
    assert set(d["meta"]["missing_fields"]) == {"l3", "l4"}                          # thiếu cấp -> nói rõ
    with pytest.raises(ValueError):
        f.industry("ACB", peers_level=4)
    with pytest.raises(vf.FinfoError, match="không có phân ngành"):
        f.industry("ZZZ")


def test_screen_mot_lan_goi_ca_nganh_va_null_co_ly_do(tmp_path, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    f._models = MODELS
    f._cls = (10 ** 12, _cls_rows())
    inc = [_row(102, 23000, "2025-12-31", 30.0), _row(102, 23001, "2025-12-31", 3000.0)]
    bal = [_row(101, 12700, "2025-12-31", 400.0), _row(101, 14000, "2025-12-31", 200.0)]
    for r in inc + bal:
        r["code"] = "ACB"
    vcb = [dict(r, code="VCB", numericValue=r["numericValue"] * 2) for r in inc + bal]
    calls = []

    def fake_bulk(path, syms, qfmt, sort, size=10000):
        calls.append((path, list(syms)))
        if path == "ratios":
            return [{"code": "ACB", "ratioCode": "PRICE_TO_EARNINGS", "reportDate": "2026-11-09", "value": 8.0},
                    {"code": "ACB", "ratioCode": "PRICE_TO_EARNINGS", "reportDate": "2026-11-03", "value": 99.0}]
        return inc + bal + vcb
    monkeypatch.setattr(vf, "_bulk", fake_bulk)
    d = f.screen("8300", ["roe", "pe", "debt_equity", "eps"], "year")
    assert [c[0] for c in calls] == ["financial_statements", "ratios"] and calls[0][1] == ["ACB", "VCB", "XXX"]
    rows = {r["symbol"]: r for r in d["rows"]}
    assert d["count"] == 2 and d["meta"]["no_data_symbols"] == ["XXX"]                 # XXX không có BCTC -> nêu tên, không bịa
    assert rows["ACB"]["roe"] == round(30 / 200, 6) and rows["ACB"]["eps"] == 3000.0
    assert rows["ACB"]["pe"] == 8.0 and rows["ACB"]["valuation_asof"] == "2026-11-09"   # lấy số phiên mới nhất, bỏ số cũ
    assert rows["VCB"]["pe"] is None                                                    # không có định giá -> null, không 0
    assert d["stats"]["roe"]["n"] == 2 and d["stats"]["pe"]["n"] == 1
    assert "debt_to_equity" in d["meta"]["missing_fields"] and d["metrics"] == ["roe", "pe", "debt_to_equity", "eps"]
    with pytest.raises(ValueError, match="metric không hợp lệ"):
        f.screen("8300", ["alpha"], "year")
    with pytest.raises(ValueError, match="không có trong bảng phân ngành"):
        f.screen("9999", ["roe"], "year")


def test_bulk_chia_doi_khi_vuot_mot_trang(monkeypatch):
    seen = []

    def fake_get(path, params, timeout=40):
        codes = params["q"].split("code:")[1].split("~")[0].split(",")
        seen.append(codes)
        rows = [{"code": c, "i": i} for c in codes for i in range(3)]
        if len(codes) > 2:                                  # trang chỉ chứa 6 dòng nhưng tổng nhiều hơn
            return {"data": rows[:6], "totalElements": len(rows)}
        return {"data": rows, "totalElements": len(rows)}
    monkeypatch.setattr(vf, "_get", fake_get)
    out = vf._bulk("financial_statements", ["A", "B", "C", "D", "E"], "code:{codes}~x:1", "s")
    assert sorted({r["code"] for r in out}) == ["A", "B", "C", "D", "E"] and len(out) == 15   # đủ, không trùng
    assert seen[0] == ["A", "B", "C", "D", "E"] and ["A", "B"] in seen


def test_paged_dung_theo_total_elements(monkeypatch):
    pages = {1: {"data": [1, 2], "totalElements": 3}, 2: {"data": [3]}, 3: {"data": []}}
    monkeypatch.setattr(vf, "_get", lambda path, p, timeout=40: pages[p["page"]])
    assert vf._paged("x", "q", "s", size=2) == [1, 2, 3]


def test_api_finfo_khong_co_la_404():
    from fastapi import HTTPException

    from market_data.api import _fa

    async def boom():
        raise vf.FinfoError("VNDirect finfo không có income year cho XXX từ 2014")
    with pytest.raises(HTTPException) as ei:
        asyncio.run(_fa(boom()))
    assert ei.value.status_code == 404


# ------------------------------------------------------------------ P1-C cổ tức
def _ev(t, ex, note, **kw):
    return {"code": "FPT", "type": t, "effectiveDate": ex, "note": note, "disclosureDate": kw.pop("disc", ex), **kw}


def test_dividends_phan_loai_tien_mat_co_phieu_va_null_co_ly_do(tmp_path, monkeypatch):
    f = vf.VNDirectFA(str(tmp_path))
    today = vf.dt.date.today()
    up = (today + vf.dt.timedelta(days=30)).isoformat()
    old = (today.replace(year=today.year - 20)).isoformat()
    rows = [
        _ev("DIVIDEND", "2025-12-01", "Trả cổ tức đợt 1/2025 (1000 đ/cp)", dividend=1000.0, actualDate="2025-12-12"),
        _ev("DIVIDEND", "2025-06-12", "Trả cổ tức đợt 2/2024 (1.500 đ/cp)", dividend=None, actualDate="2025-06-20"),
        _ev("DIVIDEND", "2024-06-01", "Trả cổ tức năm 2023 bằng tiền, tỷ lệ 10%", dividend=None),
        _ev("DIVIDEND", "2023-06-01", "Trả cổ tức năm 2022", dividend=None),                    # không đọc được mức
        _ev("STOCKDIV", "2023-07-05", "Trả cổ tức năm 2022,tỷ lệ 100:15"),
        _ev("KINDDIV", "2025-07-21", "Tỷ lệ 100:10"),                                            # thưởng, không có năm
        _ev("DIVIDEND", up, "Trả cổ tức đợt 1/2026 (1000 đ/cp)", dividend=1000.0),
        _ev("DIVIDEND", old, "Trả cổ tức năm 2000 (500 đ/cp)", dividend=500.0),                  # ngoài khoảng years
        _ev("LISTED", "2025-01-01", "GD bổ sung"),                                               # loại sự kiện khác -> bỏ
    ]
    monkeypatch.setattr(vf, "_paged", lambda *a, **k: rows)
    d = f.dividends("fpt", 10)
    by = {(e["ex_date"], e["type"]): e for e in d["events"]}
    assert d["count"] == 7 and d["events"][0]["ex_date"] == up and d["events"][0]["upcoming"] is True
    assert by[("2025-12-01", "cash")]["cash_dps"] == 1000.0 and by[("2025-12-01", "cash")]["dps_basis"] == "reported"
    assert by[("2025-12-01", "cash")]["payment_date"] == "2025-12-12" and by[("2025-12-01", "cash")]["record_date"] is None
    assert by[("2025-06-12", "cash")]["cash_dps"] == 1500.0 and by[("2025-06-12", "cash")]["dps_basis"] == "parsed_note"
    assert by[("2024-06-01", "cash")]["cash_dps"] == 1000.0 and by[("2024-06-01", "cash")]["dps_basis"].startswith("percent_of_par")
    nul = by[("2023-06-01", "cash")]
    assert nul["cash_dps"] is None and "unavailable_reason" in nul                              # null + lý do, không phải 0
    assert by[("2023-07-05", "stock")]["stock_ratio"] == 0.15 and by[("2025-07-21", "bonus")]["stock_ratio"] == 0.1
    ann = {a["fiscal_year"]: a for a in d["annual"]}
    assert ann[2025]["cash_dps_total"] == 1000.0 and ann[2024]["cash_dps_total"] == 1500.0
    assert ann[2022]["has_null"] is True and ann[2022]["stock_events"] == 1 and 2026 not in ann   # upcoming không vào annual
    assert d["meta"]["unassigned_events"] == 1 and "record_date" in d["meta"]["missing_fields"]


# ------------------------------------------------------------------ P1-E vĩ mô VN (passthrough vnstock)
def test_vn_macro_passthrough_nan_thanh_null_va_chi_tieu_la_bi_tu_choi(monkeypatch):
    import sys
    import types

    pd = pytest.importorskip("pandas")   # pandas chỉ có khi cài extra fa-vnstock; core không cần

    from market_data.providers.fa import vnstock_provider as vns

    df = pd.DataFrame({"rate": [4.5, float("nan")]}, index=pd.Index(["2026-10-01", "2026-11-01"], name="date"))

    class _Cur:
        def policy_rate(self):
            return df
    fake = types.SimpleNamespace(Macro=lambda: types.SimpleNamespace(currency=lambda: _Cur(), economy=lambda: None))
    monkeypatch.setitem(sys.modules, "vnstock", fake)
    r = vns.macro("policy_rate")
    assert r["columns"] == ["date", "rate"] and r["count"] == 2
    assert r["data"][0] == {"date": "2026-10-01", "rate": 4.5} and r["data"][1]["rate"] is None   # NaN -> null
    with pytest.raises(ValueError, match="indicator không hợp lệ"):
        vns.macro("bitcoin")
    assert vns.macro_catalog()["cpi"] == "economy" and vns.macro_catalog()["policy_rate"] == "currency"


# ------------------------------------------------------------------ P2-6 ready?require=, P2-7 batch
def test_ready_for_nhom_tu_khai():
    from market_data.health_service import HealthService
    h = HealthService.__new__(HealthService)
    h._groups = lambda: {"eod_vn": {"ok": 1}, "fa_vn": {"ok": 0, "fail": 2}, "market_vn": {"ok": 1}}
    assert h.ready_for(["eod_vn", "market_vn"]) == (True, [])
    assert h.ready_for(["eod_vn", "fa_vn"]) == (False, ["fa_vn"])
    with pytest.raises(ValueError, match="nhóm không tồn tại"):
        h.ready_for(["nope"])


def test_health_ready_require_qua_http(monkeypatch):
    from fastapi.testclient import TestClient

    from market_data import api
    from market_data.health_service import HealthService
    monkeypatch.setattr(HealthService, "_groups", lambda self: {"eod_vn": {"ok": 1}, "fa_vn": {"ok": 0}})
    c = TestClient(api.app)
    ok = c.get("/health/ready?require=eod_vn")
    assert ok.status_code == 200 and ok.json()["ready"] is True and ok.json()["require"]["groups"] == ["eod_vn"]
    bad = c.get("/health/ready?require=eod_vn,fa_vn")
    assert bad.status_code == 503 and bad.json()["require"]["not_ready"] == ["fa_vn"]
    assert c.get("/health/ready?require=zzz").status_code == 400


def test_batch_mot_ma_loi_khong_lam_hong_ca_lo(monkeypatch):
    from fastapi import HTTPException

    from market_data import api

    class _Fake:
        async def ratios(self, sym, period, from_year, source, schema):
            if sym == "BAD":
                raise vf.FinfoError("VNDirect finfo không có income year cho BAD")
            return {"_source": "vndirect", "symbol": sym, "asof": "2025-12-31"}
    monkeypatch.setattr(api, "get_fa_service", lambda: _Fake())
    r = asyncio.run(api._batch("ratios", "fpt, vcb,BAD,fpt", "year", 0, "", "v1"))
    assert r["requested"] == 3 and r["count"] == 2 and set(r["data"]) == {"FPT", "VCB"}      # trùng mã được gộp
    assert r["errors"]["BAD"]["status"] == 404
    with pytest.raises(HTTPException) as ei:
        asyncio.run(api._batch("ratios", ",".join(f"S{i}" for i in range(31)), "year", 0, "", "v1"))
    assert ei.value.status_code == 400


def test_probe_market_phien_hom_nay_chua_du_thi_dung_phien_truoc(monkeypatch):
    from market_data import health_service as hs

    class _Src:
        def trading_days(self, n):
            return ["2026-11-06", "2026-11-09", "2026-11-10"]

        def day(self, d):
            return {"2026-11-10": {"rows": [1] * 1517, "complete": False},
                    "2026-11-09": {"rows": [1] * 1500, "complete": True},
                    "2026-11-06": {"rows": [1] * 1500, "complete": True}}[d]
    fake = type("S", (), {"_derived": lambda self: type("D", (), {"src": _Src()})()})()
    import market_data.market_service as ms
    monkeypatch.setattr(ms, "get_market_service", lambda: fake)
    out = hs._probe_market_vn()
    assert out.startswith("2026-11-09") and "2026-11-10" in out                # sống, kèm ghi chú phiên mới đang cập nhật

    class _Bad(_Src):
        def day(self, d):
            return {"rows": [1], "complete": False}
    fake2 = type("S", (), {"_derived": lambda self: type("D", (), {"src": _Bad()})()})()
    monkeypatch.setattr(ms, "get_market_service", lambda: fake2)
    with pytest.raises(RuntimeError, match="không có phiên đủ dữ liệu"):
        hs._probe_market_vn()
