"""Offline, deterministic tests cho cổng giờ giao dịch (market_hours.py)."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data import market_hours as mh  # noqa: E402


def _d(y, m, d, h, mi):
    return dt.datetime(y, m, d, h, mi)


def test_trading_day_weekday_vs_weekend():
    mon = _d(2026, 9, 21, 10, 0)   # thứ 2
    sat = _d(2026, 9, 19, 10, 0)   # thứ 7
    sun = _d(2026, 9, 20, 10, 0)   # CN
    assert mh.is_trading_day(mon) is True
    assert mh.is_trading_day(sat) is False
    assert mh.is_trading_day(sun) is False


def test_market_open_morning_session():
    assert mh.is_market_open(_d(2026, 9, 21, 9, 0)) is True    # đúng lúc mở
    assert mh.is_market_open(_d(2026, 9, 21, 10, 30)) is True  # giữa phiên sáng
    assert mh.is_market_open(_d(2026, 9, 21, 11, 30)) is True  # đúng lúc đóng sáng (inclusive)
    assert mh.is_market_open(_d(2026, 9, 21, 8, 59)) is False  # trước giờ mở
    assert mh.is_market_open(_d(2026, 9, 21, 12, 0)) is False  # giờ nghỉ trưa


def test_market_open_afternoon_session():
    assert mh.is_market_open(_d(2026, 9, 21, 13, 0)) is True
    assert mh.is_market_open(_d(2026, 9, 21, 14, 45)) is True  # ATC
    assert mh.is_market_open(_d(2026, 9, 21, 15, 0)) is True   # đúng lúc đóng (inclusive)
    assert mh.is_market_open(_d(2026, 9, 21, 15, 1)) is False  # sau giờ đóng


def test_market_closed_on_weekend():
    assert mh.is_market_open(_d(2026, 9, 19, 10, 0)) is False  # thứ 7, giờ giao dịch
    assert mh.is_market_open(_d(2026, 9, 20, 10, 0)) is False  # CN


def test_seconds_until_next_open_same_day():
    now = _d(2026, 9, 21, 7, 0)  # thứ 2, trước giờ mở cửa sáng
    secs = mh.seconds_until_next_open(now)
    expected = (_d(2026, 9, 21, 9, 0) - now).total_seconds()
    assert secs == int(expected)


def test_seconds_until_next_open_skips_weekend():
    friday_evening = _d(2026, 9, 18, 16, 0)  # thứ 6 sau giờ đóng cửa
    secs = mh.seconds_until_next_open(friday_evening)
    expected_open = _d(2026, 9, 21, 9, 0)  # thứ 2 tuần sau
    expected = (expected_open - friday_evening).total_seconds()
    assert secs == int(expected)
