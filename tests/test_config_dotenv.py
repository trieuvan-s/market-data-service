"""Offline test cho auto-load config từ file (settings.env/.env) — cần cho bản .exe."""
import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def test_dotenv_loads_from_cwd(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "MDS_EOD_POLL_INTERVAL=99\n# comment\nMDS_FA_CACHE_TTL=12345\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    for k in ("MDS_EOD_POLL_INTERVAL", "MDS_FA_CACHE_TTL"):
        monkeypatch.delenv(k, raising=False)

    import market_data.config as cfg
    importlib.reload(cfg)  # chạy lại _load_dotenv_files() với CWD mới

    assert cfg.settings.eod_poll_interval == 99
    assert cfg.settings.fa_cache_ttl == 12345


def test_real_env_var_takes_priority_over_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("MDS_EOD_POLL_INTERVAL=99\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MDS_EOD_POLL_INTERVAL", "7")  # OS env có trước, phải thắng file

    import market_data.config as cfg
    importlib.reload(cfg)

    assert cfg.settings.eod_poll_interval == 7


def test_missing_dotenv_file_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # không có .env/settings.env nào ở đây
    # dọn biến do các test trước set trực tiếp qua os.environ.setdefault (monkeypatch
    # không tự revert side-effect này khi hàm nạp file được gọi lại)
    monkeypatch.delenv("MDS_EOD_POLL_INTERVAL", raising=False)
    import market_data.config as cfg
    importlib.reload(cfg)
    assert cfg.settings.eod_poll_interval == 60  # về giá trị mặc định, không lỗi


def test_read_env_text_utf16_from_powershell(tmp_path):
    """PowerShell 5.1 `echo "X=Y" >> .env` ghi UTF-16LE có BOM — trước đây làm vỡ
    khởi động service (UnicodeDecodeError lúc import config)."""
    from market_data.config import _read_env_text
    p = tmp_path / "settings.env"
    p.write_text("MDS_SEC_USER_AGENT=mds/1.0 (a@b.com)\n", encoding="utf-16")
    text = _read_env_text(p)
    assert text is not None and "MDS_SEC_USER_AGENT=mds/1.0 (a@b.com)" in text


def test_read_env_text_utf16le_no_bom(tmp_path):
    from market_data.config import _read_env_text
    p = tmp_path / "settings.env"
    p.write_bytes("MDS_FRED_API_KEY=abc\n".encode("utf-16-le"))
    assert "MDS_FRED_API_KEY=abc" in (_read_env_text(p) or "")


def test_read_env_text_plain_utf8_and_bom(tmp_path):
    from market_data.config import _read_env_text
    p = tmp_path / "a.env"
    p.write_text("MDS_PROVIDERS=vndirect\n", encoding="utf-8-sig")
    assert "MDS_PROVIDERS=vndirect" in (_read_env_text(p) or "")
    q = tmp_path / "b.env"
    q.write_text("MDS_PROVIDERS=ssi\n", encoding="utf-8")
    assert "MDS_PROVIDERS=ssi" in (_read_env_text(q) or "")
