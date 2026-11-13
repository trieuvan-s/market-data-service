"""P0-C: envelope source/asof/currency/unit — offline, dùng payload đúng shape thật đã khảo sát."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data.envelope import stamp  # noqa: E402

META = ("source", "asof", "currency", "unit")


def test_ohlcv_vn_nghin_dong_va_asof_la_ngay_nen_cuoi():
    d = stamp("/v1/ohlcv/FPT", {"symbol": "FPT", "resolution": "D", "source": "vndirect", "count": 2,
                                "bars": [{"time": 1, "date": "2026-11-05", "close": 52.9},
                                         {"time": 2, "date": "2026-11-06", "close": 50.8}]})
    assert d["source"] == "vndirect" and d["_source"] == "vndirect"
    assert d["asof"] == "2026-11-06" and d["currency"] == "VND" and d["price_unit_vnd"] == 1000
    assert "nghìn" in d["unit"] and "asof_note" not in d and d["bars"][1]["close"] == 50.8


def test_ohlcv_nguon_la_khong_khang_dinh_don_vi():
    d = stamp("/v1/ohlcv/FPT", {"symbol": "FPT", "source": "nguon-la", "bars": [{"date": "2026-11-06"}]})
    assert d["currency"] is None and d["unit"] is None and "price_unit_vnd" not in d
    assert d["asof"] == "2026-11-06"


def test_market_overview_asof_la_moc_cu_nhat_cac_khoi():
    d = stamp("/v1/market/overview", {
        "_source": "derived:vndirect+ssi", "exchange": "HOSE",
        "breadth": {"latest": {"date": "2026-11-06", "asof": "2026-11-06"}, "last5": [{"date": "2026-11-05"}]},
        "foreign": {"latest": {"date": "2026-11-05"}, "net_5d": 1.0},
        "leaders": {"period": "2026-11-06", "gainers": []}})
    assert d["asof"] == "2026-11-05"                      # khối chậm nhất, không báo mới hơn thực tế
    assert d["source"] == "derived:vndirect+ssi" and d["currency"] == "VND" and d["price_unit_vnd"] == 1


def test_market_va_sector_theo_ho_endpoint():
    assert stamp("/v1/market/leaders", {"_source": "x", "period": "2026-11-06", "gainers": []})["asof"] == "2026-11-06"
    br = stamp("/v1/sector/8300/breadth", {"_source": "x", "data": [{"date": "2026-11-04"}, {"date": "2026-11-05"}]})
    assert br["asof"] == "2026-11-05" and br["currency"] is None and "số mã" in br["unit"]
    idx = stamp("/v1/market/index", {"_source": "x", "data": [{"time": "2026-11-05", "index": 1740.7}]})
    assert idx["asof"] == "2026-11-05" and "điểm" in idx["unit"]
    so = stamp("/v1/sector/overview", {"_source": "x", "sectors": [{"fmi_date": "2026-11-06"}]})
    assert so["asof"] == "2026-11-06" and so["currency"] == "VND"
    hm = stamp("/v1/sector/8300/heatmap", {"_source": "x", "unit": "VND (giá đồng, không phải nghìn)",
                                           "groups": [{"date": "2026-11-06"}]})
    assert hm["unit"].startswith("VND (giá đồng") and hm["price_unit_vnd"] == 1   # unit sẵn có không bị đè


def test_fa_giu_nguyen_truong_san_co():
    d = stamp("/v1/fa/income/FPT", {"_source": "vndirect", "currency": "VND", "unit": "VND",
                                     "asof": "2025-12-31", "periods": []})
    assert (d["source"], d["asof"], d["currency"], d["unit"]) == ("vndirect", "2025-12-31", "VND", "VND")


def test_fa_overview_vnstock_khong_co_ngay_thi_null_kem_ly_do():
    d = stamp("/v1/fa/overview/FPT", {"_source": "vnstock", "symbol": "FPT",
                                       "data": [{"current_price": 50800.0, "market_cap": 1.0}]})
    assert d["asof"] is None and "không suy đoán" in d["asof_note"]
    assert d["currency"] == "VND" and d["price_unit_vnd"] == 1


def test_fa_overview_nguon_la_khong_khang_dinh_don_vi():
    d = stamp("/v1/fa/overview/FPT", {"_source": "tcbs", "data": {}})
    assert d["currency"] is None and d["unit"] is None


def test_catalog_khong_gan_ngay_va_co_nguon_noi_bo():
    d = stamp("/v1/symbols", {"count": 1, "symbols": ["FPT"], "bars_date": "2026-01-01"})
    assert d["source"] == "mds:symbols" and d["asof"] is None and "danh mục" in d["asof_note"]
    c = stamp("/v1/world/markets", {"count": 1, "markets": {}, "note": ""})
    assert c["source"] == "mds:catalog"


def test_world_quote_va_gop_nhieu_tien_te():
    q = stamp("/v1/world/quote/AAPL", {"symbol": "AAPL", "currency": "USD", "asof": "2026-11-06", "source": "yahoo"})
    assert (q["currency"], q["asof"], q["source"]) == ("USD", "2026-11-06", "yahoo") and "currency" in q["unit"]
    f = stamp("/v1/world/fx", {"count": 2, "data": {
        "KRW=X": {"currency": "KRW", "asof": "2026-11-06", "source": "yahoo"},
        "USDVND=X": {"currency": "VND", "asof": "2026-11-05", "source": "yahoo"}}, "errors": None})
    assert f["currency"] is None and f["asof"] == "2026-11-05" and f["source"] == "yahoo"


def test_snapshot_gom_nguon_cac_khoi():
    d = stamp("/v1/world/snapshot", {
        "indices": {"markets": {"US": {"indices": {"sp500": {"asof": "2026-11-06"}}}}, "source": "yahoo"},
        "fx": {"data": {"A": {"asof": "2026-11-06", "source": "yahoo"}}},
        "us_treasury_rates": {"data": [{"record_date": "2026-10-31"}], "source": "us-treasury-fiscaldata"}})
    assert d["source"] == "yahoo+us-treasury-fiscaldata" and d["asof"] == "2026-10-31"


def test_crypto_va_sec_lay_tien_te_tu_payload():
    c = stamp("/v1/world/crypto", {"data": {"bitcoin": {"usd": 1}}, "source": "coingecko",
                                    "currency": "USD", "asof": "2026-11-08", "asof_time": "2026-11-08T01:00:00Z"})
    assert c["currency"] == "USD" and c["asof"] == "2026-11-08" and c["asof_time"].endswith("Z")
    s = stamp("/v1/world/sec/concept/AAPL/Revenues", {"unit": "USD", "source": "sec-edgar",
                                                      "data": [{"end": "2016-09-24"}, {"end": "2026-06-27"}]})
    assert s["currency"] == "USD" and s["unit"] == "USD" and s["asof"] == "2026-06-27"
    f = stamp("/v1/world/sec/filings/AAPL", {"source": "sec-edgar", "filings": [{"filingDate": "2026-11-03"}]})
    assert f["asof"] == "2026-11-03" and f["currency"] is None


def test_policy_theo_ky_va_fred():
    m = stamp("/v1/policy/macro", {"indicator": "X", "source": "worldbank", "last_updated": "2026-10-08",
                                    "countries": {"CN": {"data": [{"date": "2025"}, {"date": "2024"}]},
                                                  "US": {"data": [{"date": "2024"}]}}})
    assert m["asof"] == "2024"                            # last_updated là ngày xuất bản, KHÔNG phải mốc dữ liệu
    fr = stamp("/v1/policy/us/fred/DGS10", {"source": "fred", "latest": {"date": "2026-11-05", "value": 4.84},
                                             "data": [{"date": "2026-11-04"}]})
    assert fr["asof"] == "2026-11-05"
    imf = stamp("/v1/policy/imf", {"indicator": "NGDP_RPCH", "source": "imf-datamapper",
                                    "countries": {"USA": [{"date": "2024", "value": 3}, {"date": "2031", "value": 1.8}]}})
    assert imf["asof"] is None and "dự phóng" in imf["asof_note"]      # 2031 là dự phóng, không phải mốc dữ liệu
    t = stamp("/v1/policy/us/debt", {"source": "us-treasury-fiscaldata", "data": [{"record_date": "2026-11-05"}]})
    assert (t["asof"], t["currency"]) == ("2026-11-05", "USD")


def test_nhan_ky_khong_phai_ngay_bi_loai_va_moi_response_deu_co_4_khoa():
    d = stamp("/v1/whatever", {"period": "quarter", "data": []})
    assert all(k in d for k in META) and d["asof"] is None
    assert stamp("/v1/x", ["khong-phai-dict"]) == ["khong-phai-dict"]


def test_khong_sua_payload_goc():
    src = {"source": "vndirect", "bars": [{"date": "2026-11-06"}]}
    stamp("/v1/ohlcv/FPT", src)
    assert set(src) == {"source", "bars"}


def test_middleware_chi_dong_vao_get_v1_json(monkeypatch):
    """Qua TestClient thật: /v1/symbols có envelope, /health không bị đụng, lỗi 404 giữ nguyên."""
    from fastapi.testclient import TestClient

    from market_data import api
    c = TestClient(api.app)
    r = c.get("/v1/symbols")
    assert r.status_code == 200 and all(k in r.json() for k in META) and r.json()["source"] == "mds:symbols"
    assert "asof" not in c.get("/health/live").json()
    e = c.get("/v1/ohlcv/ZZZ?days=0")
    assert e.status_code == 422 and "asof" not in e.json()


def test_indicators_tcbs_la_dong_con_ban_tu_tinh_la_nghin_dong():
    t = stamp("/v1/indicators/FPT", {"source": "tcbs", "asof": "2026-11-12", "close": 49550})
    assert t["price_unit_vnd"] == 1 and t["currency"] == "VND" and "KHÔNG phải nghìn" in t["unit"]
    m = stamp("/v1/indicators/FPT", {"source": "vndirect", "close": 49.55, "date": "2026-11-12"})
    assert m["price_unit_vnd"] == 1000
    assert stamp("/v1/indicators/FPT", {"source": "la", "close": 1})["currency"] is None


def test_bctc_tcbs_asof_suy_tu_nam_quy_co_ghi_chu_khong_doan_khi_thieu():
    y = stamp("/v1/fa/ratios/FPT", {"_source": "tcbs", "result": [{"year": 2024, "quarter": 5}, {"year": 2025, "quarter": 5}]})
    assert y["source"] == "tcbs" and y["asof"] == "2025-12-31" and "dương lịch" in y["asof_note"]
    q = stamp("/v1/fa/income/VCB", {"_source": "tcbs", "result": [{"year": 2026, "quarter": 3}, {"year": 2026, "quarter": 2}]})
    assert q["asof"] == "2026-09-30"
    n = stamp("/v1/fa/income/XXX", {"_source": "tcbs", "result": []})
    assert n["asof"] is None and "không suy đoán" in n["asof_note"]
    keep = stamp("/v1/fa/income/FPT", {"_source": "vndirect", "asof": "2025-12-31", "periods": []})
    assert keep["asof"] == "2025-12-31" and "asof_note" not in keep


def test_batch_gom_nguon_tu__source_cua_cac_khoi_con():
    d = stamp("/v1/fa/ratios", {"requested": 2, "count": 2, "data": {
        "FPT": {"_source": "vndirect", "asof": "2025-12-31"}, "VCB": {"_source": "vndirect", "asof": "2025-09-30"}},
        "errors": None})
    assert d["source"] == "vndirect" and d["asof"] == "2025-09-30" and d["currency"] is None
