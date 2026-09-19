"""TCBS FA bridge — MCP client + OAuth (cách B).

Đóng vai MCP CLIENT tới server MCP của TCBS (mcp.tcbs.com.vn/mcp/tcinvest), tự lo
OAuth (DCR + authorization_code + PKCE + refresh) qua `mcp` SDK, giữ token ra file
để dùng lại sau restart. Worker (DeepSeek/Hermes) sau này chỉ gọi REST của service,
KHÔNG phải biết OAuth.

M3a = client + login. Endpoint /v1/fa/* sẽ thêm ở M3b sau khi xác nhận login chạy.

Đăng nhập một lần:   mds-tcbs-login       (mở trình duyệt, đăng nhập TCBS, tự lưu token)
Kiểm tra:            await bridge.is_authenticated()  /  bridge.list_tools()
"""
from __future__ import annotations

import asyncio
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

import httpx2 as httpx  # mcp 2.x dùng httpx2 (fork), không phải httpx
from pydantic import AnyUrl

from mcp import ClientSession
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from ...config import settings


# ---------------------------------------------------------------------------
# Lưu token ra file (giữ qua restart)
# ---------------------------------------------------------------------------
class FileTokenStorage(TokenStorage):
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._data = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - file chưa có / hỏng -> coi như trống
            return {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data), encoding="utf-8")

    async def get_tokens(self) -> Optional[OAuthToken]:
        t = self._data.get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._data["tokens"] = tokens.model_dump(mode="json")
        self._save()

    async def get_client_info(self) -> Optional[OAuthClientInformationFull]:
        c = self._data.get("client")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._data["client"] = client_info.model_dump(mode="json")
        self._save()


# ---------------------------------------------------------------------------
# Server localhost bắt callback OAuth (một lần lúc đăng nhập)
# ---------------------------------------------------------------------------
def _serve_callback(port: int) -> dict:
    captured: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            if "code" in q or "error" in q:
                captured.update(q)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("Đăng nhập TCBS xong. Bạn có thể đóng tab này.".encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *a):  # tắt log
            pass

    srv = HTTPServer(("127.0.0.1", port), Handler)
    try:
        while "code" not in captured and "error" not in captured:
            srv.handle_request()
    finally:
        srv.server_close()
    return captured


def _extract(result: Any) -> Any:
    """CallToolResult -> dict/list JSON (TCBS trả JSON dạng text)."""
    sc = getattr(result, "structuredContent", None)
    if sc:
        return sc
    parts = []
    for c in getattr(result, "content", []) or []:
        text = getattr(c, "text", None)
        if text is not None:
            parts.append(text)
    txt = "".join(parts)
    try:
        return json.loads(txt)
    except Exception:  # noqa: BLE001
        return {"raw": txt}


# ---------------------------------------------------------------------------
# Bridge
# ---------------------------------------------------------------------------
class NotAuthenticated(RuntimeError):
    pass


class TCBSBridge:
    def __init__(self, url: str = "", token_file: str = "", port: int = 0) -> None:
        self.url = (url or settings.tcbs_mcp_url).rstrip("/") + "/"
        self.storage = FileTokenStorage(token_file or settings.tcbs_token_file)
        self.port = port or settings.tcbs_redirect_port

    # ----- OAuth provider -----
    async def _redirect_handler(self, auth_url: str) -> None:
        print("\n>>> Mở trình duyệt và đăng nhập TCBS tại URL sau:")
        print("   ", auth_url, "\n")
        try:
            import webbrowser
            webbrowser.open(auth_url)
        except Exception:  # noqa: BLE001
            pass

    async def _callback_handler(self) -> AuthorizationCodeResult:
        q = await asyncio.get_event_loop().run_in_executor(None, _serve_callback, self.port)
        if "error" in q:
            raise RuntimeError(f"OAuth error: {q.get('error')}")
        return AuthorizationCodeResult(
            code=q["code"][0],
            state=q.get("state", [None])[0],
            iss=q.get("iss", [None])[0],
        )

    async def _fail_redirect(self, auth_url: str) -> None:
        raise NotAuthenticated("TCBS chưa đăng nhập. Chạy: mds-tcbs-login")

    async def _fail_callback(self) -> AuthorizationCodeResult:
        raise NotAuthenticated("TCBS chưa đăng nhập. Chạy: mds-tcbs-login")

    def _provider(self, interactive: bool) -> OAuthClientProvider:
        redirect = f"http://localhost:{self.port}/callback"
        meta = OAuthClientMetadata(
            client_name="market-data-service FA bridge",
            redirect_uris=[AnyUrl(redirect)],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        )
        return OAuthClientProvider(
            server_url=self.url.rstrip("/"),
            client_metadata=meta,
            storage=self.storage,
            redirect_handler=self._redirect_handler if interactive else self._fail_redirect,
            callback_handler=self._callback_handler if interactive else self._fail_callback,
        )

    # ----- public -----
    async def is_authenticated(self) -> bool:
        return (await self.storage.get_tokens()) is not None

    async def _session(self, interactive: bool):
        """Context helper: mở client + session đã initialize."""
        provider = self._provider(interactive)
        client = httpx.AsyncClient(auth=provider, timeout=60)
        transport = streamable_http_client(self.url, http_client=client)
        return client, transport

    async def login(self) -> list[str]:
        """Chạy luồng OAuth (mở trình duyệt), xác nhận bằng list_tools()."""
        provider = self._provider(interactive=True)
        async with httpx.AsyncClient(auth=provider, timeout=120) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write, *_):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return [t.name for t in tools.tools]

    async def list_tools(self) -> list[str]:
        provider = self._provider(interactive=False)
        async with httpx.AsyncClient(auth=provider, timeout=60) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write, *_):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    return [t.name for t in tools.tools]

    async def call_tool(self, name: str, arguments: Optional[dict] = None) -> Any:
        provider = self._provider(interactive=False)
        async with httpx.AsyncClient(auth=provider, timeout=60) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write, *_):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments or {})
                    return _extract(result)


# ---------------------------------------------------------------------------
# CLI đăng nhập một lần:  mds-tcbs-login
# ---------------------------------------------------------------------------
def login_cli() -> int:
    bridge = TCBSBridge()
    print(f"TCBS MCP : {bridge.url}")
    print(f"Token    : {bridge.storage.path}")
    print(f"Callback : http://localhost:{bridge.port}/callback")
    try:
        tools = asyncio.run(bridge.login())
    except Exception as e:  # noqa: BLE001
        print(f"\n[LỖI] Đăng nhập thất bại: {type(e).__name__}: {e}")
        return 1
    print(f"\n[OK] Đăng nhập TCBS thành công — {len(tools)} tool khả dụng.")
    print("Ví dụ:", ", ".join(tools[:6]), "...")
    print("Token đã lưu, các lần sau bridge tự dùng lại (auto-refresh).")
    return 0


if __name__ == "__main__":
    raise SystemExit(login_cli())
