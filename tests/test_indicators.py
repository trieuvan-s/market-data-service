"""Offline unit tests for indicators + AmiBroker formatting (no network)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data import indicators as ind      # noqa: E402
from market_data.models import Bar             # noqa: E402
from market_data.exporters.amibroker import bars_to_rows  # noqa: E402


def _bars(closes):
    out = []
    for i, c in enumerate(closes):
        out.append(Bar(time=i * 86400, date=f"2026-01-{i+1:02d}",
                       open=c, high=c + 1, low=c - 1, close=c, volume=1000 + i))
    return out


def test_sma():
    assert ind.sma([1, 2, 3, 4, 5], 5) == 3
    assert ind.sma([1, 2], 5) is None


def test_ema_matches_reference():
    vals = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    e = ind.ema(vals, 3)
    assert e is not None and 8.5 < e < 9.5


def test_rsi_all_gains_is_100():
    assert ind.rsi(list(range(1, 40)), 14) == 100.0


def test_rsi_range():
    closes = [44, 44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42,
              45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    r = ind.rsi(closes, 14)
    assert r is not None and 0 <= r <= 100


def test_macd_and_bollinger_shapes():
    closes = [float(i) for i in range(1, 60)]
    m, s, h = ind.macd(closes)
    assert m is not None and s is not None and abs((m - s) - h) < 1e-6
    mid, up, low = ind.bollinger(closes, 20, 2)
    assert low < mid < up


def test_atr_positive():
    bars = _bars([float(i) for i in range(1, 40)])
    a = ind.atr(bars, 14)
    assert a is not None and a > 0


def test_stochastic_range_and_uptrend():
    up = _bars([float(i) for i in range(1, 40)])
    k, d = ind.stochastic(up)
    assert k is not None and 0 <= k <= 100 and 0 <= d <= 100
    assert k > 80  # tăng đơn điệu -> %K sát 100
    assert ind.stochastic(_bars([1.0, 2.0])) == (None, None)  # thiếu dữ liệu


def test_adx_range_and_trend_strength():
    strong = _bars([float(i) for i in range(1, 60)])         # tăng mạnh, đều
    choppy = _bars([50 + (i % 2) for i in range(60)])         # dập dình
    a_strong = ind.adx(strong, 14)
    a_choppy = ind.adx(choppy, 14)
    assert a_strong is not None and 0 <= a_strong <= 100
    assert a_choppy is not None and 0 <= a_choppy <= 100
    assert a_strong > a_choppy  # trend mạnh -> ADX cao hơn dập dình
    assert ind.adx(_bars([1.0, 2.0, 3.0]), 14) is None  # thiếu dữ liệu


def test_snapshot_has_adx_stoch():
    snap = ind.snapshot("X", "vndirect", _bars([float(i) for i in range(1, 60)]))
    assert snap.adx14 is not None
    assert snap.stoch_k is not None and snap.stoch_d is not None


def test_snapshot_fields():
    snap = ind.snapshot("FPT", "vndirect", _bars([float(i) for i in range(1, 260)]))
    assert snap.symbol == "FPT"
    assert snap.rsi14 is not None
    # full MA/EMA set present with enough history
    for field in ("ma10", "ma20", "ma50", "ma100", "ma200",
                  "ema10", "ema20", "ema50", "ema100", "ema200"):
        assert getattr(snap, field) is not None, field


def test_snapshot_short_history_nulls_long_ma():
    snap = ind.snapshot("X", "vndirect", _bars([float(i) for i in range(1, 30)]))
    assert snap.ma10 is not None      # đủ 10 phiên
    assert snap.ma200 is None         # thiếu -> None, không crash
    assert snap.ema200 is None


def test_amibroker_row_format():
    bars = [Bar(time=0, date="2026-09-18", open=74.5, high=74.7,
                low=73.7, close=74.0, volume=615800)]
    rows_k = bars_to_rows("FPT", bars, 1.0)
    assert rows_k[0] == ["FPT", "20260918", "74.50", "74.70", "73.70", "74.00", "615800"]
    rows_d = bars_to_rows("FPT", bars, 1000.0)
    assert rows_d[0] == ["FPT", "20260918", "74500", "74700", "73700", "74000", "615800"]
