"""OAuth discovery + DCR của TCBS (offline, không chạm mạng).

Chặn hồi quy hai sự cố thật ngày 2026-10-28:
1. Metadata ở gốc (/.well-known/oauth-authorization-server) trỏ sang bộ endpoint
   /authorize, /token, /register — tất cả đều bị Cloudflare chặn 403. Bản có tenant
   (/.well-known/oauth-authorization-server/tcinvest) mới dùng được.
2. Probe health báo tcbs-mcp "ok" chỉ vì còn token trong file, trong khi gateway đã
   bị Cloudflare chặn và /v1/market/* chết sạch.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

from market_data.providers.fa import tcbs_mcp as t  # noqa: E402

ROOT_META = {"authorization_endpoint": "https://mcp.tcbs.com.vn/authorize",
             "token_endpoint": "https://mcp.tcbs.com.vn/token",
             "registration_endpoint": "https://mcp.tcbs.com.vn/register"}
TENANT_META = {"authorization_endpoint": "https://mcp.tcbs.com.vn/tcinvest/authorize",
               "token_endpoint": "https://mcp.tcbs.com.vn/tcinvest/token",
               "registration_endpoint": "https://mcp.tcbs.com.vn/tcinvest/register"}

CF_HTML = ("<!DOCTYPE html><html><body>Xin lỗi, bạn không thể truy cập trang này"
           "<script>window.__CF$cv$params={r:'x'};a.src='/cdn-cgi/challenge-platform/"
           "scripts/jsd/main.js'</script></body></html>")


class _Resp:
    def __init__(self, status=200, payload=None, text="", ctype="application/json"):
        self.status_code, self._payload, self.text = status, payload, text
        self.headers = {"content-type": ctype}

    def json(self):
        if self._payload is None:
            raise ValueError("không phải JSON")
        return self._payload


def test_metadata_uu_tien_ban_co_tenant(monkeypatch):
    seen = []

    def fake_get(url, **kw):
        seen.append(url)
        if url.endswith("/tcinvest"):
            return _Resp(200, TENANT_META)
        return _Resp(200, ROOT_META)

    monkeypatch.setattr(t.requests, "get", fake_get)
    meta = t.discover_oauth_metadata()
    # URL tenant phải được thử TRƯỚC, và kết quả phải là bộ endpoint /tcinvest/*
    assert seen[0].endswith("/.well-known/oauth-authorization-server/tcinvest")
    assert meta["token_endpoint"] == TENANT_META["token_endpoint"]
    assert meta["registration_endpoint"].endswith("/tcinvest/register")


def test_metadata_quay_ve_ban_goc_khi_tenant_bi_chan(monkeypatch):
    def fake_get(url, **kw):
        if url.endswith("/tcinvest"):
            return _Resp(403, None, CF_HTML, "text/html")  # Cloudflare
        return _Resp(200, ROOT_META)

    monkeypatch.setattr(t.requests, "get", fake_get)
    assert t.discover_oauth_metadata()["token_endpoint"] == ROOT_META["token_endpoint"]


def test_metadata_het_cach_thi_dung_cau_hinh_san(monkeypatch):
    monkeypatch.setattr(t.requests, "get",
                        lambda url, **kw: _Resp(500, None, "boom", "text/plain"))
    meta = t.discover_oauth_metadata()
    assert meta["_fallback"] is True
    assert meta["authorization_endpoint"] == t.settings.tcbs_authorize_url
    assert meta["registration_endpoint"].endswith("/register")


def test_metadata_urls_suy_tenant_tu_mcp_url():
    urls = t._metadata_urls()
    assert urls[0].endswith("/.well-known/oauth-authorization-server/tcinvest")
    assert urls[-1].endswith("/.well-known/oauth-authorization-server")


def test_register_client_tra_loi_ro_khi_bi_chan(monkeypatch):
    monkeypatch.setattr(t.requests, "post",
                        lambda url, **kw: _Resp(403, None, CF_HTML, "text/html"))
    with pytest.raises(RuntimeError, match="403"):
        t.register_client(TENANT_META, "https://mcp.tcbs.com.vn/callback")


def test_register_client_khong_co_endpoint(monkeypatch):
    with pytest.raises(RuntimeError, match="registration_endpoint"):
        t.register_client({"registration_endpoint": None}, "https://x/callback")


def test_register_client_ok(monkeypatch):
    monkeypatch.setattr(t.requests, "post",
                        lambda url, **kw: _Resp(201, {"client_id": "mcp_abc",
                                                      "client_secret": "s3cr3t"}))
    reg = t.register_client(TENANT_META, "https://mcp.tcbs.com.vn/callback")
    assert reg["client_id"] == "mcp_abc"


def test_client_cu_tcinvest_bi_coi_la_khong_co(tmp_path):
    """Client dùng chung "tcinvest" đã bị TCBS vô hiệu -> phải đăng ký lại, không tái dùng."""
    import asyncio
    import json
    f = tmp_path / "tok.json"
    f.write_text(json.dumps({"client": {"client_id": "tcinvest", "client_secret": "dummy",
                                        "redirect_uris": ["https://x/callback"]}}),
                 encoding="utf-8")
    st = t.FileTokenStorage(str(f))
    assert asyncio.run(t._stored_client(st)) is None


def test_client_da_dang_ky_thi_tai_dung(tmp_path):
    import asyncio
    import json
    f = tmp_path / "tok.json"
    f.write_text(json.dumps({"client": {"client_id": "mcp_abc", "client_secret": "s",
                                        "redirect_uris": ["https://x/callback"]}}),
                 encoding="utf-8")
    st = t.FileTokenStorage(str(f))
    assert asyncio.run(t._stored_client(st)) == ("mcp_abc", "s")


def test_token_endpoint_uu_tien_ban_da_luu(tmp_path):
    import json
    f = tmp_path / "tok.json"
    f.write_text(json.dumps({"oauth_meta": {"token_endpoint": "https://x/tcinvest/token"}}),
                 encoding="utf-8")
    assert t._token_endpoint(t.FileTokenStorage(str(f))) == "https://x/tcinvest/token"


def test_probe_tcbs_phat_hien_cloudflare(monkeypatch):
    """Có token nhưng gateway bị WAF chặn -> PHẢI fail, không được báo ok."""
    from market_data import health_service as hs

    class _FA:
        def token_present(self):
            return True

    monkeypatch.setattr("market_data.fa_service.get_fa_service", lambda: _FA())
    monkeypatch.setattr("requests.get",
                        lambda url, **kw: _Resp(403, None, CF_HTML, "text/html"))
    with pytest.raises(RuntimeError, match="Cloudflare"):
        hs._probe_tcbs()


def test_probe_tcbs_401_la_binh_thuong(monkeypatch):
    from market_data import health_service as hs

    class _FA:
        def token_present(self):
            return True

    monkeypatch.setattr("market_data.fa_service.get_fa_service", lambda: _FA())
    monkeypatch.setattr("requests.get", lambda url, **kw: _Resp(401, {"detail": "auth"}))
    assert "401" in hs._probe_tcbs()


def test_probe_tcbs_chua_login(monkeypatch):
    from market_data import health_service as hs

    class _FA:
        def token_present(self):
            return False

    monkeypatch.setattr("market_data.fa_service.get_fa_service", lambda: _FA())
    with pytest.raises(RuntimeError, match="chưa đăng nhập"):
        hs._probe_tcbs()
