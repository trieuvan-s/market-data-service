"""World service: chuẩn hoá mã + parse Yahoo (offline) + smoke test thật (MDS_LIVE=1)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from market_data.providers.world import yahoo  # noqa: E402
from market_data.world_service import UnknownMarket, resolve  # noqa: E402


def test_resolve_suffix_by_market():
    assert resolve("005930", "KR") == "005930.KS"
    assert resolve("7203", "JP") == "7203.T"
    assert resolve("600519", "CN") == "600519.SS"
    assert resolve("aapl", "US") == "AAPL"


def test_resolve_index_and_fx_aliases():
    assert resolve("sp500") == "^GSPC"
    assert resolve("kospi", "KR") == "^KS11"
    assert resolve("nikkei225") == "^N225"
    assert resolve("csi300") == "000300.SS"
    assert resolve("usdjpy") == "USDJPY=X"


def test_resolve_passthrough_and_errors():
    assert resolve("^GSPC") == "^GSPC"          # mã đã đúng -> giữ nguyên
    assert resolve("005930.KQ") == "005930.KQ"  # đã có hậu tố -> không gắn thêm
    with pytest.raises(UnknownMarket):
        resolve("AAPL", "XX")
    with pytest.raises(UnknownMarket):
        resolve("")


def test_interval_mapping():
    assert yahoo.interval("D") == "1d"
    assert yahoo.interval("60") == "60m"
    assert yahoo.interval("1wk") == "1wk"
    with pytest.raises(ValueError):
        yahoo.interval("7m")


def test_range_capped_for_intraday():
    # Yahoo chỉ cho ~5 ngày với nến 1 phút -> không được xin "1y"
    assert yahoo._range_for(365, "1m") == "5d"
    assert yahoo._range_for(365, "5m") == "1mo"
    assert yahoo._range_for(365, "60m") == "1y"
    assert yahoo._range_for(365, "1d") == "1y"


def test_bars_skip_null_candles():
    res = {"timestamp": [1700000000, 1700086400, 1700172800],
           "indicators": {"quote": [{"open": [1, None, 3], "high": [2, None, 4],
                                     "low": [1, None, 3], "close": [2, None, 4],
                                     "volume": [10, None, 30]}]}}
    bars = yahoo._bars(res)
    assert len(bars) == 2 and bars[1].close == 4


@pytest.mark.skipif(os.getenv("MDS_LIVE") != "1",
                    reason="set MDS_LIVE=1 để chạy smoke test có mạng")
@pytest.mark.parametrize("symbol,market", [("AAPL", "US"), ("005930", "KR"),
                                           ("7203", "JP"), ("600519", "CN")])
def test_live_ohlcv_four_markets(symbol, market):
    from market_data.world_service import get_world_service
    res = get_world_service().ohlcv(symbol, market, days=10)
    assert res["count"] > 0 and res["bars"][-1].close > 0
    assert res["currency"] in ("USD", "KRW", "JPY", "CNY")


@pytest.mark.skipif(os.getenv("MDS_LIVE") != "1", reason="set MDS_LIVE=1")
def test_live_macro():
    from market_data.world_service import get_world_service
    w = get_world_service()
    assert w.macro("gdp_growth", "US;KR;JP;CN", 2)["countries"]
    assert w.imf("gdp_growth", "USA/KOR", 3)["countries"]["USA"]
    assert w.treasury_rates(3)["data"]


@pytest.mark.skipif(os.getenv("MDS_LIVE") != "1" or not os.getenv("MDS_SEC_USER_AGENT"),
                    reason="cần MDS_LIVE=1 và MDS_SEC_USER_AGENT (SEC đòi email liên hệ)")
def test_live_sec():
    from market_data.world_service import get_world_service
    assert get_world_service().sec_filings("AAPL", "10-K", 2)["filings"]


def test_fred_chuan_hoa_gia_tri_thieu(monkeypatch):
    """FRED trả value dạng CHUỖI và dùng "." cho ngày không có số liệu (gặp thật ở
    DGS10). Phải thành float / None, không để nguyên chuỗi."""
    from market_data.providers.world import macro

    monkeypatch.setattr(macro.settings, "fred_api_key", "x" * 32)
    # API gọi với sort_order=desc -> mock phải trả MỚI NHẤT TRƯỚC, như thật.
    monkeypatch.setattr(macro, "_json", lambda *a, **kw: {"observations": [
        {"date": "2026-10-26", "value": "5"},
        {"date": "2026-10-23", "value": "."},
        {"date": "2026-10-22", "value": "4.98"},
    ]})
    r = macro.fred("DGS10", 3)
    assert [x["value"] for x in r["data"]] == [4.98, None, 5.0]
    assert r["missing"] == 1
    assert r["latest"] == {"date": "2026-10-26", "value": 5.0}


def test_fred_chua_co_key(monkeypatch):
    from market_data.providers.world import macro

    monkeypatch.setattr(macro.settings, "fred_api_key", "")
    with pytest.raises(macro.UpstreamError, match="MDS_FRED_API_KEY"):
        macro.fred("DGS10")
