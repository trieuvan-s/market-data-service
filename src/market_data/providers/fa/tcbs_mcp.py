"""TCBS FA bridge — MCP client + OAuth (cách B), nguồn FA chính cho Technical agent.

Đóng vai MCP CLIENT tới gateway MCP của TCBS (mcp.tcbs.com.vn/mcp/tcinvest), tự lo
token + refresh (headless), phơi dữ liệu ra REST. Worker (DeepSeek/Hermes) chỉ gọi
REST, KHÔNG phải biết OAuth.

TCBS là OAuth GATEWAY: client dùng chung `tcinvest` + callback CỐ ĐỊNH
`https://mcp.tcbs.com.vn/callback` (không dùng localhost). Vì vậy bootstrap theo kiểu
OOB (out-of-band): mở URL authorize ở TRÌNH DUYỆT BẤT KỲ (không cần Claude), đăng
nhập, rồi DÁN URL callback lại — hợp cả môi trường production headless.

Refresh_token của TCBS CÓ ROTATION (mỗi lần refresh cấp token mới, cái cũ chết) →
token file phải ghi-đè mỗi lần refresh, và CHỈ MỘT instance được dùng một token file.

Đăng nhập một lần:   mds-tcbs-login
Runtime:             await bridge.list_tools() / bridge.call_tool(name, args)
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlencode, urlparse

import httpx2 as httpx  # mcp 2.x dùng httpx2 (fork), không phải httpx
import requests
from pydantic import AnyUrl

from mcp import ClientSession
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from ...config import settings

# httpx2 UA mặc định bị Cloudflare của TCBS chặn (403). Giả UA trình duyệt.
_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")


# ---------------------------------------------------------------------------
# Lưu token ra file (giữ qua restart; SDK tự ghi lại token mới khi refresh)
# ---------------------------------------------------------------------------
class FileTokenStorage(TokenStorage):
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._data = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - chưa có / hỏng -> coi như trống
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


class NotAuthenticated(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Bridge (runtime: dùng token đã lưu, tự refresh qua mcp SDK)
# ---------------------------------------------------------------------------
class TCBSBridge:
    def __init__(self, url: str = "", token_file: str = "") -> None:
        self.url = (url or settings.tcbs_mcp_url).rstrip("/") + "/"
        self.storage = FileTokenStorage(token_file or settings.tcbs_token_file)

    async def _fail_redirect(self, auth_url: str) -> None:
        raise NotAuthenticated("TCBS chưa đăng nhập. Chạy: mds-tcbs-login")

    async def _fail_callback(self) -> AuthorizationCodeResult:
        raise NotAuthenticated("TCBS chưa đăng nhập. Chạy: mds-tcbs-login")

    def _provider(self) -> OAuthClientProvider:
        # Runtime không tương tác: nếu thiếu token -> raise (không mở trình duyệt).
        meta = OAuthClientMetadata(
            client_name="market-data-service FA bridge",
            redirect_uris=[AnyUrl(settings.tcbs_callback_url)],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        )
        return OAuthClientProvider(
            server_url=self.url.rstrip("/"),
            client_metadata=meta,
            storage=self.storage,
            redirect_handler=self._fail_redirect,
            callback_handler=self._fail_callback,
        )

    async def is_authenticated(self) -> bool:
        return (await self.storage.get_tokens()) is not None

    async def _call(self, coro_name: str, *args):
        provider = self._provider()
        async with httpx.AsyncClient(auth=provider, timeout=60,
                                     headers={"User-Agent": _BROWSER_UA}) as client:
            async with streamable_http_client(self.url, http_client=client) as (read, write, *_):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    if coro_name == "list":
                        tools = await session.list_tools()
                        return [t.name for t in tools.tools]
                    result = await session.call_tool(args[0], args[1] or {})
                    return _extract(result)

    async def list_tools(self) -> list[str]:
        return await self._call("list")

    async def call_tool(self, name: str, arguments: Optional[dict] = None) -> Any:
        return await self._call("call", name, arguments)


# ---------------------------------------------------------------------------
# Bootstrap OOB (một lần) — production, không cần Claude
# ---------------------------------------------------------------------------
def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


async def _persist(storage: FileTokenStorage, raw: dict) -> None:
    client = OAuthClientInformationFull(
        client_id=settings.tcbs_client_id,
        client_secret=settings.tcbs_client_secret,
        redirect_uris=[settings.tcbs_callback_url],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="client_secret_post",
    )
    tok = OAuthToken(
        access_token=raw["access_token"],
        token_type=raw.get("token_type", "Bearer"),
        expires_in=raw.get("expires_in"),
        refresh_token=raw.get("refresh_token"),
        scope=raw.get("scope"),
    )
    await storage.set_client_info(client)
    await storage.set_tokens(tok)


def login_cli() -> int:
    """Đăng nhập TCBS một lần (OOB). Chạy được ở bất kỳ máy nào có trình duyệt."""
    bridge = TCBSBridge()
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    params = {
        "response_type": "code",
        "client_id": settings.tcbs_client_id,
        "redirect_uri": settings.tcbs_callback_url,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = settings.tcbs_authorize_url + "?" + urlencode(params)
    print("=== Đăng nhập TCBS (OOB) ===")
    print("1) Mở URL sau trong TRÌNH DUYỆT BẤT KỲ, đăng nhập TCBS:\n")
    print("   ", auth_url, "\n")
    try:
        import webbrowser
        webbrowser.open(auth_url)
    except Exception:  # noqa: BLE001
        pass
    print(f"2) Sau khi đăng nhập, trình duyệt nhảy về {settings.tcbs_callback_url}?code=...")
    pasted = input("3) Dán TOÀN BỘ URL callback đó vào đây rồi Enter:\n> ").strip()

    q = parse_qs(urlparse(pasted).query)
    code = (q.get("code") or [""])[0]
    st = (q.get("state") or [""])[0]
    if not code:
        print("[LỖI] Không tìm thấy 'code' trong URL đã dán.")
        return 1
    if st and st != state:
        print("[LỖI] state không khớp — có thể bị can thiệp. Dừng để an toàn.")
        return 1

    r = requests.post(
        settings.tcbs_token_url,
        data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": settings.tcbs_callback_url,
            "client_id": settings.tcbs_client_id,
            "client_secret": settings.tcbs_client_secret,
            "code_verifier": verifier,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json", "User-Agent": _BROWSER_UA},
        timeout=30,
    )
    if r.status_code != 200:
        print(f"[LỖI] Đổi token thất bại HTTP {r.status_code}: {r.text[:200]}")
        return 1
    asyncio.run(_persist(bridge.storage, r.json()))
    print(f"\n[OK] Đã lưu token: {bridge.storage.path}")
    try:
        tools = asyncio.run(bridge.list_tools())
        print(f"[OK] Xác nhận bridge: {len(tools)} tool TCBS khả dụng.")
    except Exception as e:  # noqa: BLE001
        print(f"[Cảnh báo] Lưu token OK nhưng list_tools lỗi: {e}")
    print("Lưu ý: refresh_token có rotation — chỉ chạy 1 instance dùng token file này.")
    return 0


if __name__ == "__main__":
    raise SystemExit(login_cli())
