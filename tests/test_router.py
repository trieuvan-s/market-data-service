"""Router: intent hợp lệ, intent lạ báo lỗi, realtime chưa cấu hình -> raise."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from market_data.router import DataRouter, describe  # noqa: E402
from market_data.realtime import RealtimeNotConfigured  # noqa: E402


def test_unknown_intent_raises():
    with pytest.raises(ValueError):
        DataRouter().get("wat", "FPT")


def test_describe_shape():
    d = describe()
    assert "eod" in d and "fa" in d
    assert d["eod"]["auth"] is False
    assert d["fa"]["provider"] == "tcbs-mcp"


def test_realtime_intent_not_configured(monkeypatch):
    for k in list(os.environ):
        if k.startswith("MDS_"):
            monkeypatch.delenv(k, raising=False)
    # đảm bảo provider realtime chưa cấu hình -> RealtimeNotConfigured
    import importlib
    import market_data.config as cfg
    importlib.reload(cfg)
    import market_data.realtime as rt
    importlib.reload(rt)
    import market_data.router as router
    importlib.reload(router)
    with pytest.raises(rt.RealtimeNotConfigured):
        router.DataRouter().get("intraday", "VN30F2M", days=1)
