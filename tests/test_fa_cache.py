"""Offline test cho TTL cache của FA service."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data.fa_service import _TTLCache  # noqa: E402


def test_cache_hit_and_expiry():
    c = _TTLCache(ttl=1)
    assert c.get("k") is None
    c.set("k", {"v": 1})
    assert c.get("k") == {"v": 1}
    time.sleep(1.1)
    assert c.get("k") is None  # hết hạn


def test_cache_independent_keys():
    c = _TTLCache(ttl=100)
    c.set("a", 1)
    c.set("b", 2)
    assert c.get("a") == 1 and c.get("b") == 2
