"""Offline test cho vòng lặp (cycle) của Ⓐ EOD live daemon — mock service, không gọi mạng."""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data.models import Bar  # noqa: E402

_DAEMON_PATH = os.path.join(os.path.dirname(__file__), "..", "surfaces", "amibroker",
                            "eod_live_daemon.py")
_spec = importlib.util.spec_from_file_location("eod_live_daemon", _DAEMON_PATH)
daemon = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daemon)  # type: ignore[union-attr]


class _FakeService:
    def __init__(self, data):
        self._data = data

    def get_many(self, symbols, days=5, resolution="D"):
        return {s: self._data.get(s, (None, "-")) for s in symbols}


def _bar(close=10.0):
    return Bar(time=0, date="2026-09-21", open=close, high=close, low=close,
              close=close, volume=1000)


def test_cycle_writes_csv_when_data_present(tmp_path, monkeypatch):
    fake = _FakeService({"FPT": ([_bar(74.0)], "vndirect"), "VNM": ([_bar(60.0)], "vndirect")})
    monkeypatch.setattr(daemon, "get_service", lambda: fake)
    csv_path = tmp_path / "out.csv"
    fmt_path = tmp_path / "out.format"
    monkeypatch.setattr(daemon, "_CSV_PATH", str(csv_path))
    monkeypatch.setattr(daemon, "_FMT_PATH", str(fmt_path))

    ok = daemon.run_cycle(["FPT", "VNM"], days=5, auto_import=False, db_path="")
    assert ok is True
    assert csv_path.exists() and fmt_path.exists()
    content = csv_path.read_text(encoding="ascii")
    assert "FPT" in content and "VNM" in content


def test_cycle_no_data_does_not_crash(tmp_path, monkeypatch):
    fake = _FakeService({})  # mọi mã đều rỗng
    monkeypatch.setattr(daemon, "get_service", lambda: fake)
    monkeypatch.setattr(daemon, "_CSV_PATH", str(tmp_path / "out.csv"))
    monkeypatch.setattr(daemon, "_FMT_PATH", str(tmp_path / "out.format"))

    ok = daemon.run_cycle(["ZZZZZ"], days=5, auto_import=False, db_path="")
    assert ok is False  # không có dữ liệu -> báo False, không raise


def test_cycle_skips_import_when_disabled(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(daemon.subprocess, "run",
                        lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(
                            AssertionError("không nên gọi cscript khi auto_import=False")))
    fake = _FakeService({"FPT": ([_bar()], "vndirect")})
    monkeypatch.setattr(daemon, "get_service", lambda: fake)
    monkeypatch.setattr(daemon, "_CSV_PATH", str(tmp_path / "out.csv"))
    monkeypatch.setattr(daemon, "_FMT_PATH", str(tmp_path / "out.format"))

    daemon.run_cycle(["FPT"], days=5, auto_import=False, db_path="")
    assert calls == []
