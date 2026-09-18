"""UDF parser tests (offline) + optional live smoke test."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from market_data.providers.base import parse_udf  # noqa: E402


def test_parse_udf_ok():
    payload = {"s": "ok", "t": [1700000000, 1700086400],
               "o": [10, 11], "h": [12, 13], "l": [9, 10],
               "c": [11, 12], "v": [1000, 2000]}
    bars = parse_udf(payload)
    assert bars is not None and len(bars) == 2
    assert bars[0].open == 10 and bars[1].volume == 2000


def test_parse_udf_empty():
    assert parse_udf({"s": "no_data", "t": []}) is None
    assert parse_udf({}) is None
    assert parse_udf(None) is None


def test_parse_udf_ragged_arrays():
    # missing volume entries -> defaults to 0, no crash
    bars = parse_udf({"t": [1, 2], "o": [1, 2], "h": [1, 2],
                      "l": [1, 2], "c": [1, 2], "v": []})
    assert bars is not None and bars[0].volume == 0


@pytest.mark.skipif(os.getenv("MDS_LIVE") != "1",
                    reason="set MDS_LIVE=1 to run network smoke test")
def test_live_fpt():
    from market_data.service import get_service
    bars, src = get_service().get_ohlcv("FPT", days=10)
    assert bars and src in ("vndirect", "ssi")
    assert bars[-1].close > 0
