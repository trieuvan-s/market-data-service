"""P1-D + P2 mở rộng (2026-11-13): endpoint lấy từ các tool TCBS trước đây chưa dùng.

PAYLOADS dưới đây là **mẫu thật** chụp qua connector TCBS ngày 2026-11-13 (rút gọn số dòng), trừ 3 mẫu
có ghi chú "khung" (chỉ kiểm passthrough). Dùng mẫu thật vì MÔ TẢ TOOL CỦA TCBS CÓ CHỖ SAI: NIM thật là
`netInterestMargin` còn mô tả ghi `interestMargin`, NPL thật là `nonPerformingLoans` chứ không phải
`badDebtPercentage` — test theo mô tả sẽ xanh mà chạy thật ra null.
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data import api  # noqa: E402
from market_data.fa_service import get_fa_service  # noqa: E402
from market_data.providers.fa import tcbs_shape as sh  # noqa: E402

META = ("source", "asof", "currency", "unit")

PAYLOADS = {
    "tcinvest-getTickerOverview": {
        "exchange": "HOSE", "shortName": "FPT Corp", "industryIdLevel2": "9500",
        "industryIdLevel4": "9537", "industry": "Công nghệ Thông tin", "establishedYear": "2002",
        "noEmployees": 44388, "noShareholders": 58429, "foreignPercent": 0.263,
        "website": "https://www.fpt.com.vn", "outstandingShare": 1885.7, "issueShare": 1885.7,
        "companyType": "CT", "ticker": "FPT"},
    "tcinvest-getStockRatio": {"capitalize": 93438, "priceToEarning": 9.1, "earningPerShare": 5456,
                               "bookValuePerShare": 22736, "ticker": "FPT"},
    "tcinvest-getTechnicalIndicator": {"listTechnicalIndicator": [
        {"ticker": "FPT", "closePrice": 49550, "sma5": 50630, "sma20": 53793, "upper": 59709,
         "lower": 47876, "rsi": 27.64, "adx": 46.01, "dateReport": "2026-11-12"}]},
    "tcinvest-getFinancialRatioForBank": {"result": [
        {"ticker": "VCB", "quarter": 5, "year": 2025, "priceToEarning": 13.5, "roe": 0.167,
         "nonInterestOnToi": 0.189, "costToIncome": 0.348, "preProvisionOnToi": 0.521,
         "postTaxOnToi": 0.486, "loanOnEarnAsset": 0.701, "loanOnAsset": 0.685, "loanOnDeposit": 1.001,
         "depositOnEarnAsset": 0.701, "badDebtOnAsset": 0.004, "liquidityOnLiability": 0.339,
         "netInterestMargin": 0.026, "nonPerformingLoans": 0.006,
         "provisionOnNonPerformingLoans": 2.583, "writeoffDebt": 0.006, "loanGrowth": 0.155}]},
    "tcinvest-getFinancialRatioForNonBank": {"result": [
        {"ticker": "FPT", "quarter": 5, "year": 2025, "priceToEarning": 17.3, "priceToBook": 4.4,
         "roe": 0.283, "roa": 0.117, "earningPerShare": 5456}]},
    "tcinvest-getKeyOfficers": {"listKeyOfficer": [
        {"no": 1, "ticker": "FPT", "name": "Trương Gia Bình", "position": "Chủ tịch Hội đồng Quản trị",
         "ownPercent": 0.0689},
        {"no": 2, "ticker": "FPT", "name": "Bùi Quang Ngọc", "position": "Phó Chủ tịch Hội đồng Quản trị",
         "ownPercent": 0.0148}]},
    "tcinvest-getLargeShareHolders": {"listShareHolder": [
        {"no": 1, "ticker": "FPT", "name": "Trương Gia Bình", "ownPercent": 0.0689},
        {"no": 2, "ticker": "SCIC", "name": "Tổng Công ty Đầu Tư Và Kinh Doanh Vốn Nhà Nước",
         "ownPercent": 0.0567},
        {"no": 3, "ticker": "FPT", "name": "Khác", "ownPercent": 0.2436}]},
    "tcinvest-getSubCompany": {"listSubCompany": [
        {"no": 1, "ticker": "FPT", "companyName": "Công ty TNHH Đầu Tư FPT", "ownPercent": 1},
        {"no": 2, "ticker": "FPT", "companyName": "Công ty TNHH FPT Digital", "ownPercent": 1}]},
    "tcinvest-getListAuditFirm": {"listAuditFirm": [
        {"no": 1, "ticker": "FPT", "auditFirmName": "Công ty TNHH PwC Việt Nam", "yearReport": 2026}]},
    "tcinvest-getInsiderDealing": {"listInsiderDealing": [
        {"no": 1, "ticker": "FPT", "anDate": "29/06/26", "dealingMethod": 0, "dealingAction": "0",
         "quantity": 19767, "price": 64001, "ratio": -0.226}]},
    "tcinvest-getTickerEventNews": {"listEventNews": [
        {"rsi": 16.4, "rs": 11, "id": 2621238, "ticker": "FPT", "price": 53900, "priceChangeRatio": 0.069,
         "eventName": "FPT - Niêm yết bổ sung 171.401.226 cổ phiếu", "eventCode": "AIS",
         "notifyDate": "2026-11-04 00:00:00", "exerDate": "2026-10-29 00:00:00",
         "regFinalDate": "1753-01-01 00:00:00", "exRigthDate": "1753-01-01 00:00:00",
         "eventDesc": "<br />niêm yết bổ sung"}]},
    "tcinvest-getTickerActivityNews": {"listActivityNews": [
        {"rsi": 16.4, "rs": 11, "ticker": "FPT", "price": 53900, "priceChangeRatio": 0.069,
         "id": 12219262, "title": "FPT: Thông báo về việc giao dịch chứng khoán thay đổi đăng ký niêm yết",
         "source": "HOSE", "publishDate": "2026-11-04 17:16:00"}]},
    "tcinvest-getEventNewsDetail": {
        "id": 2621238, "ticker": "FPT", "eventName": "FPT - Niêm yết bổ sung", "eventCode": "AIS",
        "notifyDate": "2026-11-04 00:00:00", "regFinalDate": "1753-01-01 00:00:00",
        "eventDesc": "<p>chi tiết</p>", "price": 53900, "priceChangeRatio": 0.069},
    "tcinvest-getActivityNewsDetail": {
        "id": 12219262, "ticker": "FPT", "title": "FPT: Thông báo", "source": "HOSE",
        "publishDate": "2026-11-04 17:16:00", "content": "<p>nội dung</p>", "url": None, "price": 53900},
    "tcinvest-getVolumeAndForeign": {"listVolumeForeignInfoDto": [
        {"ticker": "FPT", "foreignBuy": 643213, "foreignSell": -2358479, "netForeignVol": -1715266,
         "accNetFVol": -23107426, "totalVolume": 7294419, "rsRank": 8, "dateReport": "10/11/2026"},
        {"ticker": "FPT", "foreignBuy": 1419143, "foreignSell": -10427447, "netForeignVol": -9008304,
         "accNetFVol": -33068589, "totalVolume": 17416702, "rsRank": 6, "dateReport": "12/11/2026"}]},
    "tcinvest-getInvestorClassify": {"ex": "HOSE", "ind": "ALL", "c": [
        {"shb": 449916810000, "shs": 470251287000, "shbp": 0.382, "shsp": 0.403,
         "wob": 402557204000, "wos": 423991625000, "wobp": 0.342, "wosp": 0.364,
         "skb": 325732585000, "sks": 271784720000, "skbp": 0.276, "sksp": 0.233,
         "t": "13/11/26 10:46", "nsb": 0}]},
    "tcinvest-getBalanceSheetIndustryForBank": {"result": [
        {"ticker": "8300", "quarter": 5, "year": 2025, "cash": 91783, "customerLoan": 14312136,
         "badLoan": 268110, "provision": -220620, "totalAsset": 21402610, "totalEquity": 1791857},
        {"ticker": "8300", "quarter": 5, "year": 2024, "cash": 78195, "customerLoan": 11972116,
         "totalAsset": 17418517, "totalEquity": 1508167}]},
    "tcinvest-getIncomeStatementIndustryForBank": {"result": [
        {"ticker": "8300", "quarter": 5, "year": 2025, "netInterestIncome": 580000,
         "totalOperationIncome": 760000, "postTaxProfit": 290000}]},
    "tcinvest-getFinancialRatioIndustryForNonBank": {"result": [
        {"ticker": "9500", "quarter": 5, "year": 2025, "roe": 0.21, "priceToEarning": 12.4}]},
    "tcinvest-getProjectionRatio": {"result": [
        {"ticker": "FPT", "quarter": None, "year": 2027, "priceToEarning": 7.2, "roe": 0.243,
         "earningPerShare": 6883, "bookValuePerShare": 30595},
        {"ticker": "FPT", "quarter": None, "year": 2026, "priceToEarning": 7.9, "roe": 0.264,
         "earningPerShare": 6262, "bookValuePerShare": 26077}]},
    # khung (chưa chụp mẫu thật): chỉ kiểm đường đi + passthrough
    "tcinvest-getFinancialdata": {"result": [
        {"ticker": "FPT", "year": 2027, "revenue": 78000, "shareHolderIncome": 13000}]},
    "tcinvest-getHistoryRecommendation": {"data": [
        {"d": "2026-08-18", "ticker": "FPT", "type": 3, "value": None, "reason": "quan sát thêm"},
        {"d": "2026-05-20", "ticker": "FPT", "type": 1, "value": 68.2, "reason": "mở vị thế thăm dò"}]},
    "tcinvest-getStockSameIndustry": {"value": [
        {"correlation": 0.691, "beta": 0.734, "pe": 10.433, "companyName": "Công ty Cổ phần Tập đoàn CMC",
         "industryName": "Công nghệ Thông tin", "exchangeName": "HOSE", "stockRating": 2.406,
         "marketCap": 4099, "pb": 1.2, "roe": 0.122, "ticker": "CMG"}]},
    "tcinvest-getStockRecommend": {"value": [
        {"ticker": "DGC", "companyName": "Hoá chất Đức Giang", "exchangeName": "HOSE", "marketCap": 30000,
         "pe": 11.1, "pb": 1.9, "roe": 0.18, "beta": 1.1, "correlation": 0.2, "stockRating": 3.4}]},
    "tcinvest-getRsRating": {"data": [
        {"tradingDate": "2026-11-11T00:00:00.000+07:00", "v3D": 51, "v1M": 8, "v3M": 5, "v1Y": 7, "vTC": 18},
        {"tradingDate": "2026-11-12T00:00:00.000+07:00", "v3D": 9, "v1M": 6, "v3M": 5, "v1Y": 6, "vTC": 6}]},
    "tcinvest-getPriceVolatility": {"ticker": "FPT", "highestPrice": 95143.7, "lowestPrice": 49550,
                                    "highestPricePercent": -0.479, "lowestPricePercent": 0},
    "tcinvest-getAssetProPortion": {"result": [
        {"ticker": "FPT", "quarter": 5, "year": 2025, "shortAsset": 58137, "longAsset": 30005,
         "shortAssetPct": 0.6596, "debt": 44394, "equity": 43748, "workingCapital": 16613,
         "topAsset": [{"name": "BSB108", "value": 29631}]}]},
    "tcinvest-getCashFlowAnalyze": {"result": [
        {"ticker": "FPT", "quarter": 3, "year": 2026, "capex": -2025, "dividend": 1716, "ebitda": -10675,
         "initCash": 10522, "endCash": 7377, "endDebt": 9219}]},
    "tcinvest-getDividendPaymentHistories": {"listDividendPaymentHis": [
        {"exerciseDate": "28/05/26", "cashYear": 2025, "cashDividendPercentage": 0.1,
         "issueMethod": "cash", "no": 1, "ticker": "FPT"}]},
    # khung
    "tcinvest-getGaugeChart": {"ticker": "FPT", "summary": {"buy": 3, "sell": -18, "neutral": 3,
                                                            "signal": "Strong Sell"}},
    "tcinvest-getCompanyOverview": {"companyName": "Công ty Cổ phần FPT", "ticker": "FPT",
                                    "companyProfile": "<p>tập đoàn công nghệ</p>", "historyDev": "<p>1988</p>"},
}


# overview quyết định loại hình -> định tuyến ForBank/ForNonBank: cần mẫu riêng cho một ngân hàng
VCB_OV = {"exchange": "HOSE", "shortName": "Vietcombank", "industryIdLevel2": "8300",
          "industryIdLevel4": "8355", "industry": "Ngân hàng", "outstandingShare": 8352.1,
          "issueShare": 8352.1, "companyType": "NH", "ticker": "VCB"}


@pytest.fixture
def client(monkeypatch):
    """Chặn ở `_tool`: không chạm bridge TCBS, không chạm cache -> test offline, tất định."""
    svc = get_fa_service()

    async def tool(name, args, cache_key, ttl=None):
        if name == "tcinvest-getTickerOverview" and (args or {}).get("ticker") == "VCB":
            return VCB_OV
        if name not in PAYLOADS:
            raise AssertionError(f"endpoint gọi tool chưa có mẫu: {name}")
        return PAYLOADS[name]

    monkeypatch.setattr(svc, "_tool", tool)
    return TestClient(api.app)


# ------------------------------------------------------------------ P1-D chỉ tiêu chuyên ngành
def test_specialized_ngan_hang_doc_dung_ten_field_that_cua_tcbs(client):
    d = client.get("/v1/fa/specialized/VCB").json()
    assert d["company_form"] == "BANK" and d["source"] == "tcbs" and d["asof"] == "2025-12-31"
    p = d["periods"][0]
    assert (p["nim"], p["npl"], p["provision_coverage"]) == (0.026, 0.006, 2.583)   # mô tả tool ghi tên khác
    assert (p["cir"], p["ldr"], p["credit_growth"]) == (0.348, 1.001, 0.155)
    assert p["period"] == "2025" and p["fiscal_date"] == "2025-12-31"
    assert "KHÔNG phải %" in d["unit"]


def test_specialized_car_casa_va_chi_tieu_nguon_khong_tra_deu_null_co_ly_do(client):
    mf = client.get("/v1/fa/specialized/VCB").json()["meta"]["missing_fields"]
    assert "CAR" in mf["car"] and "CASA" in mf["casa"]
    # equity_to_assets/cost_of_financing có trong bảng khoá nhưng TCBS không trả -> phải nói rõ
    assert "equity_to_assets" in mf and "cost_of_financing" in mf
    d = client.get("/v1/fa/specialized/VCB").json()
    assert d["periods"][0]["equity_to_assets"] is None     # null, KHÔNG phải 0


def test_specialized_phi_tai_chinh_rong_kem_ly_do_chu_khong_bia_so(client):
    d = client.get("/v1/fa/specialized/FPT").json()        # overview mẫu có companyType=CT
    assert d["company_form"] == "NON_FINANCE" and d["periods"] == [] and d["metrics"] == []
    assert "/v1/fa/ratios" in d["meta"]["unavailable_reason"]


def test_specialized_period_sai_la_400(client):
    assert client.get("/v1/fa/specialized/VCB?period=month").status_code == 400


def test_specialized_loai_hinh_ck_bh_liet_ke_chi_tieu_thieu():
    ck = sh.specialized("SSI", "CK", "year", None)
    bh = sh.specialized("BVH", "BH", "year", None)
    assert ck["company_form"] == "SECURITIES" and "margin_balance" in ck["meta"]["missing_fields"]
    assert bh["company_form"] == "INSURANCE" and "combined_ratio" in bh["meta"]["missing_fields"]


# ------------------------------------------------------------------ P2-2/P2-3 quản trị
def test_governance_gom_4_khoi_va_von_dieu_le_null_co_ly_do(client):
    d = client.get("/v1/fa/governance/FPT").json()
    assert d["officers"][0]["name"] == "Trương Gia Bình" and d["officers"][0]["own_percent"] == 0.0689
    assert len(d["major_shareholders"]) == 3 and d["subsidiaries"][0]["own_percent"] == 1.0
    assert d["audit_firms"][0] == {"year": 2026, "name": "Công ty TNHH PwC Việt Nam"}
    assert d["issued_shares"] == 1885.7 * 1e6 and d["exchange"] == "HOSE"
    assert d["charter_capital"] is None and "mệnh giá" in d["meta"]["missing_fields"]["charter_capital"]
    assert d["asof"] is None and "không cấp ngày cập nhật" in d["asof_note"]
    assert "Khác" in d["meta"]["note"]


def test_governance_mot_khoi_loi_thi_khoi_do_null_phan_con_lai_van_tra():
    d = sh.governance("FPT", PAYLOADS["tcinvest-getTickerOverview"],
                      PAYLOADS["tcinvest-getKeyOfficers"], RuntimeError("502"), None, None)
    assert d["officers"] and d["major_shareholders"] is None
    assert "RuntimeError" in d["meta"]["missing_fields"]["major_shareholders"]
    assert d["meta"]["missing_fields"]["subsidiaries"] == "TCBS không trả dòng nào cho mã này"


def test_insider_dealing_ngay_2_so_hieu_la_20xx_va_khong_doan_chieu_mua_ban(client):
    d = client.get("/v1/fa/insider-dealing/FPT").json()
    assert d["deals"][0]["announce_date"] == "2026-06-29" and d["asof"] == "2026-06-29"
    assert d["deals"][0]["quantity"] == 19767.0 and d["deals"][0]["ratio"] == -0.226
    assert "đừng đoán mua/bán" in d["meta"]["missing_fields"]["side"]


# ------------------------------------------------------------------ P2-4/P2-8 sự kiện & tin
def test_events_moc_gia_1753_thanh_null_va_asof_la_ngay_cong_bo(client):
    d = client.get("/v1/fa/events/FPT").json()
    e = d["events"][0]
    assert e["notify_date"] == "2026-11-04" and e["exercise_date"] == "2026-10-29"
    assert e["record_date"] is None and e["ex_rights_date"] is None          # nguồn đánh 1753-01-01
    assert e["event_code"] == "AIS" and d["asof"] == "2026-11-04"


def test_news_va_chi_tiet_giu_html_tho_co_canh_bao(client):
    d = client.get("/v1/news/FPT").json()
    assert d["news"][0]["publish_date"] == "2026-11-04" and d["news"][0]["source"] == "HOSE"
    assert d["news"][0]["published_at"] == "2026-11-04 17:16:00" and d["asof"] == "2026-11-04"
    det = client.get("/v1/news/detail/12219262").json()
    assert det["kind"] == "news" and det["content_html"] == "<p>nội dung</p>"
    assert "HTML thô" in det["meta"]["note"]
    ev = client.get("/v1/fa/events/detail/2621238").json()
    assert ev["kind"] == "event" and ev["record_date"] is None and ev["asof"] == "2026-11-04"


# ------------------------------------------------------------------ P2-5 dòng tiền theo mã
def test_flow_symbol_giu_dau_cua_nguon_va_noi_ro_thieu_tu_doanh(client):
    d = client.get("/v1/market/flow/FPT").json()
    r = d["days"][0]
    assert r["date"] == "2026-11-12" and d["asof"] == "2026-11-12"           # mới nhất trước
    assert r["foreign_sell_vol"] == -10427447.0 and r["net_foreign_vol"] == -9008304.0
    assert abs(r["foreign_buy_vol"] + r["foreign_sell_vol"] - r["net_foreign_vol"]) < 1
    assert "proprietary_vol" in d["meta"]["missing_fields"] and "block_vol" in d["meta"]["missing_fields"]


def test_flow_symbol_days_cat_bot(client):
    assert client.get("/v1/market/flow/FPT?days=1").json()["count"] == 1


def test_investor_classify_ba_nhom_va_canh_bao_trong_phien(client):
    d = client.get("/v1/market/investor-classify?exchange=HOSE").json()
    r = d["days"][0]
    assert r["date"] == "2026-11-13" and r["timestamp"] == "13/11/26 10:46"
    assert r["individual"]["buy"] == 449916810000.0 and r["foreign_proprietary"]["buy_pct"] == 0.276
    assert d["scope"] == {"exchange": "HOSE", "industry": "ALL"} and d["currency"] == "VND"
    assert "TRONG PHIÊN" in d["meta"]["note"] and "tự doanh" in d["meta"]["note"].lower()


def test_investor_classify_hai_tham_so_cu_the_cung_luc_la_400(client):
    assert client.get("/v1/market/investor-classify?exchange=HOSE&industry=8300").status_code == 400


# ------------------------------------------------------------------ chuẩn ngành
def test_sector_fa_ngan_hang_dung_tool_for_bank_va_don_vi_ty_vnd(client):
    d = client.get("/v1/sector/8300/fa/balance").json()
    assert d["company_form"] == "BANK" and d["sector"] == {"code": "8300", "level": 2}
    assert d["asof"] == "2025-12-31" and d["periods"][0]["customerLoan"] == 14312136
    assert d["money_unit_vnd"] == 1_000_000_000 and "tỷ VND" in d["unit"]
    assert "GỘP" in d["meta"]["note"]


def test_sector_fa_phi_ngan_hang_va_tham_so_sai(client):
    d = client.get("/v1/sector/9500/fa/ratios").json()
    assert d["company_form"] == "NON_FINANCE" and d["periods"][0]["roe"] == 0.21
    assert "money_unit_vnd" not in d                          # ratio không phải khoản mục tiền
    assert client.get("/v1/sector/abc/fa/ratios").status_code == 400
    assert client.get("/v1/sector/8300/fa/khongco").status_code == 400


# ------------------------------------------------------------------ dự phóng & khuyến nghị
def test_projection_khong_gan_ngay_va_co_co_is_forecast(client):
    d = client.get("/v1/fa/projection/FPT").json()
    assert d["is_forecast"] is True and d["asof"] is None
    assert "DỰ PHÓNG" in d["asof_note"] and d["money_unit_vnd"] == 1_000_000_000
    assert d["ratios"][0]["period"] == "2027" and d["financials"][0]["revenue"] == 78000


def test_recommendations_la_y_kien_cua_nguon(client):
    d = client.get("/v1/fa/recommendations/FPT").json()
    r = d["recommendations"]
    assert r[0]["date"] == "2026-08-18" and r[0]["recommend"] == "pending_buy" and r[0]["target_price"] is None
    assert r[1]["recommend"] == "buy" and r[1]["target_price"] == 68.2
    assert "Ý KIẾN CỦA NGUỒN" in d["meta"]["note"] and d["asof"] == "2026-08-18"


def test_peers_hai_khoi_va_ghi_ro_also_viewed_khong_phai_khuyen_nghi(client):
    d = client.get("/v1/fa/peers/FPT").json()
    assert d["same_industry"][0]["symbol"] == "CMG" and d["same_industry"][0]["market_cap"] == 4099
    assert d["also_viewed"][0]["symbol"] == "DGC"
    assert "KHÔNG phải khuyến nghị" in d["meta"]["note"] and d["asof"] is None


# ------------------------------------------------------------------ kỹ thuật / giá / passthrough
def test_rs_rating_moi_nhat_truoc(client):
    d = client.get("/v1/rs-rating/FPT").json()
    assert d["days"][0] == {"date": "2026-11-12", "rs_3d": 9.0, "rs_1m": 6.0, "rs_3m": 5.0,
                            "rs_1y": 6.0, "rs_total": 6.0}
    assert d["asof"] == "2026-11-12" and "0-100" in d["unit"]


def test_price_range_la_dong_khong_phai_nghin(client):
    d = client.get("/v1/fa/price-range/FPT").json()
    assert d["high_52w"] == 95143.7 and d["low_52w"] == 49550.0 and d["pct_to_high"] == -0.479
    assert d["asof"] is None and "KHÔNG phải nghìn" in d["unit"]
    assert "high_date" in d["meta"]["missing_fields"]


def test_asset_structure_va_cashflow_analyze_suy_asof_tu_ky(client):
    a = client.get("/v1/fa/asset-structure/FPT").json()
    assert a["asof"] == "2025-12-31" and a["money_unit_vnd"] == 1_000_000_000
    assert a["result"][0]["workingCapital"] == 16613 and "MÃ NỘI BỘ" in a["meta"]["note"]
    c = client.get("/v1/fa/cashflow-analyze/FPT").json()
    assert c["asof"] == "2026-09-30" and c["result"][0]["capex"] == -2025      # quý 3/2026
    assert c["meta"]["shape"].startswith("passthrough")


def test_gauge_va_company_passthrough_co_nhan_nguon(client):
    g = client.get("/v1/gauge/FPT").json()
    assert g["summary"]["signal"] == "Strong Sell" and g["source"] == "tcbs"
    assert "không phải MDS tự tính" in g["meta"]["note"]
    assert client.get("/v1/gauge/FPT?period=99m").status_code == 400
    co = client.get("/v1/fa/company/FPT").json()
    assert co["companyProfile"] == "<p>tập đoàn công nghệ</p>" and co["asof"] is None


def test_dividends_nguon_tcbs_la_phan_tram_menh_gia(client):
    d = client.get("/v1/fa/dividends/FPT?source=tcbs").json()
    assert d["events"][0]["exercise_date"] == "2026-05-28" and d["events"][0]["cash_dividend_pct"] == 0.1
    assert "MỆNH GIÁ" in d["unit"] and "dps_vnd" in d["meta"]["missing_fields"]
    assert client.get("/v1/fa/dividends/FPT?source=khongco").status_code == 400


def test_bctc_tcbs_canh_bao_ty_vnd(client):
    d = client.get("/v1/fa/ratios/FPT").json()
    assert d["source"] == "tcbs" and d["money_unit_vnd"] == 1_000_000_000
    assert "tỷ VND" in d["unit"] and d["asof"] == "2025-12-31"


# ------------------------------------------------------------------ bao phủ: mọi endpoint mới
NEW_PATHS = [
    "/v1/fa/specialized/VCB", "/v1/fa/governance/FPT", "/v1/fa/insider-dealing/FPT",
    "/v1/fa/events/FPT", "/v1/fa/events/detail/1", "/v1/news/FPT", "/v1/news/detail/1",
    "/v1/fa/projection/FPT", "/v1/fa/recommendations/FPT", "/v1/fa/peers/FPT",
    "/v1/fa/price-range/FPT", "/v1/fa/company/FPT", "/v1/fa/asset-structure/FPT",
    "/v1/fa/cashflow-analyze/FPT", "/v1/rs-rating/FPT", "/v1/gauge/FPT",
    "/v1/market/flow/FPT", "/v1/market/investor-classify?exchange=HOSE",
    "/v1/sector/8300/fa/income", "/v1/fa/dividends/FPT?source=tcbs",
]


@pytest.mark.parametrize("path", NEW_PATHS)
def test_moi_endpoint_moi_co_envelope_va_nhan_nguon_tcbs(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text[:200]
    d = r.json()
    assert all(k in d for k in META), path
    assert d["source"] == "tcbs" and d["_source"] == "tcbs"
    assert d["asof"] is not None or "asof_note" in d          # không có ngày thì phải nói lý do


# ------------------- lỗi upstream TCBS không được phục vụ như dữ liệu 200 (phát hiện 2026-11-13) -----
ERR_400 = {"raw": "Error calling tool 'getTickerOverview': HTTP error 400: Bad Request - "
                  "{'status': 400, 'code': '887999', 'traceId': 'efea355dbe61b5ae'}"}


def test_nhan_ra_loi_boc_trong_ket_qua_tool_va_khong_nham_voi_het_han_token():
    from market_data.providers.fa.tcbs_mcp import TCBSBridge as B
    assert B._raw_error(ERR_400) and not B._is_auth_error(ERR_400)        # 400 ≠ hết hạn token
    assert B._is_auth_error({"raw": "Error calling tool 'x': HTTP error 401: Unauthorized"})
    assert B._is_auth_error({"raw": "Error calling tool 'x': HTTP error 403: Forbidden"})
    # traceId tình cờ chứa 401 KHÔNG được kéo theo một vòng refresh vô ích
    assert not B._is_auth_error({"raw": "Error calling tool 'x': HTTP error 400 - {'traceId': 'a401b'}"})
    assert B._raw_error({"data": 1}) is None and B._raw_error("chuỗi") is None


def test_ma_khong_co_o_tcbs_tra_404_chu_khong_phai_200_kem_raw(monkeypatch):
    from market_data.providers.fa.tcbs_mcp import TCBSToolError
    svc = get_fa_service()

    async def tool(name, args, cache_key, ttl=None):
        raise TCBSToolError(ERR_400["raw"], 400)

    monkeypatch.setattr(svc, "_tool", tool)
    monkeypatch.setattr(svc, "_vnstock", lambda *a: (_ for _ in ()).throw(RuntimeError("vnstock đã tắt")))
    c = TestClient(api.app)
    for path in ("/v1/fa/specialized/XXX", "/v1/fa/governance/XXX", "/v1/rs-rating/XXX",
                 "/v1/fa/events/XXX", "/v1/fa/overview/XXX"):
        r = c.get(path)
        assert r.status_code == 404, (path, r.status_code, r.text[:160])
        assert "không tồn tại" in r.json()["detail"]


def test_loi_tcbs_khac_400_la_502(monkeypatch):
    from market_data.providers.fa.tcbs_mcp import TCBSToolError
    svc = get_fa_service()

    async def tool(name, args, cache_key, ttl=None):
        raise TCBSToolError("Error calling tool 'x': HTTP error 500: Internal Server Error", 500)

    monkeypatch.setattr(svc, "_tool", tool)
    r = TestClient(api.app).get("/v1/fa/specialized/VCB")
    assert r.status_code == 502 and "nguồn TCBS trả lỗi" in r.json()["detail"]


def test_danh_sach_rong_noi_ro_la_rong_chu_khong_im_lang(monkeypatch):
    """TCBS trả rỗng cho mã lạ (không lỗi) -> 200 nhưng phải nói rõ chưa kết luận được vì sao rỗng."""
    svc = get_fa_service()

    async def empty(name, args, cache_key, ttl=None):
        return {}

    monkeypatch.setattr(svc, "_tool", empty)
    c = TestClient(api.app)
    for path, key in [("/v1/news/ZZZ", "news"), ("/v1/rs-rating/ZZZ", "days"),
                      ("/v1/fa/events/ZZZ", "events"), ("/v1/market/flow/ZZZ", "days"),
                      ("/v1/fa/insider-dealing/ZZZ", "deals"),
                      ("/v1/fa/recommendations/ZZZ", "recommendations"),
                      ("/v1/fa/dividends/ZZZ?source=tcbs", "events")]:
        d = c.get(path).json()
        assert d["count"] == 0, path
        assert "danh sách rỗng" in d["meta"]["missing_fields"][key], path
        assert d["asof"] is None and "asof_note" in d, path


def test_iso_day_cac_dang_ngay_cua_tcbs():
    assert sh.iso_day("12/11/2026") == "2026-11-12" and sh.iso_day("28/05/26") == "2026-05-28"
    assert sh.iso_day("13/11/26 10:46") == "2026-11-13"
    assert sh.iso_day("2026-11-04 17:16:00") == "2026-11-04"
    assert sh.iso_day("2026-11-12T00:00:00.000+07:00") == "2026-11-12"
    assert sh.iso_day("1753-01-01 00:00:00") is None         # mốc giả "không áp dụng"
    assert sh.iso_day(None) is None and sh.iso_day("quý 3") is None and sh.iso_day(2026) is None
