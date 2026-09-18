"""Realtime scaffolding: không có key -> RealtimeNotConfigured (không gọi mạng)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import importlib

import pytest  # noqa: E402


def _reload_with_env(**env):
    for k in list(os.environ):
        if k.startswith("MDS_"):
            del os.environ[k]
    os.environ.update(env)
    import market_data.config as cfg
    importlib.reload(cfg)
    import market_data.realtime as rt
    importlib.reload(rt)
    return rt


def test_ssi_not_configured_raises():
    rt = _reload_with_env(MDS_REALTIME_PROVIDER="ssi")
    with pytest.raises(rt.RealtimeNotConfigured):
        rt.get_realtime_provider()


def test_dnse_not_configured_raises():
    rt = _reload_with_env(MDS_REALTIME_PROVIDER="dnse")
    with pytest.raises(rt.RealtimeNotConfigured):
        rt.get_realtime_provider()


def test_configured_flag_true_when_keys_present():
    rt = _reload_with_env(MDS_REALTIME_PROVIDER="ssi",
                          MDS_SSI_CONSUMER_ID="x", MDS_SSI_CONSUMER_SECRET="y")
    from market_data.config import settings
    assert settings.realtime_configured() is True


def teardown_module(module):
    for k in list(os.environ):
        if k.startswith("MDS_"):
            del os.environ[k]
