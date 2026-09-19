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
import contextlib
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
        # Phiên thường trú: một task worker sở hữu kết nối MCP (initialize 1 lần),
        # request gửi qua queue -> né lỗi anyio cross-task trong FastAPI đa-request.
        self._queue: Optional[asyncio.Queue] = None
        self._worker: Optional[asyncio.Task] = None
        self._ready: Optional[asyncio.Event] = None
        self._start_err: Optional[BaseException] = None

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

    async def _worker_loop(self) -> None:
        """Sở hữu kết nối MCP suốt vòng đời; xử lý request từ queue."""
        try:
            provider = self._provider()
            async with httpx.AsyncClient(auth=provider, timeout=60,
                                         headers={"User-Agent": _BROWSER_UA}) as client:
                async with streamable_http_client(self.url, http_client=client) as (read, write, *_):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        self._ready.set()  # type: ignore[union-attr]
                        while True:
                            item = await self._queue.get()  # type: ignore[union-attr]
                            if item is None:
                                break
                            name, args, fut = item
                            try:
                                if name == "__list__":
                                    tools = await session.list_tools()
                                    fut.set_result([t.name for t in tools.tools])
                                else:
                                    res = await session.call_tool(name, args or {})
                                    fut.set_result(_extract(res))
                            except Exception as e:  # noqa: BLE001 - lỗi kết nối -> kết thúc worker để tái lập
                                if not fut.done():
                                    fut.set_exception(e)
                                raise
        except Exception as e:  # noqa: BLE001
            if self._ready is not None and not self._ready.is_set():
                self._start_err = e
                self._ready.set()

    async def _ensure_worker(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        if not await self.is_authenticated():
            raise NotAuthenticated("TCBS chưa đăng nhập. Chạy: mds-tcbs-login")
        self._queue = asyncio.Queue()
        self._ready = asyncio.Event()
        self._start_err = None
        self._worker = asyncio.create_task(self._worker_loop())
        await self._ready.wait()
        if self._start_err is not None:
            err, self._start_err, self._worker = self._start_err, None, None
            raise err

    @staticmethod
    def _is_auth_error(result: Any) -> bool:
        """TCBS trả lỗi upstream 401/403 DƯỚI DẠNG kết quả tool {raw:...} (không phải HTTP status
        thật). Xác nhận thực nghiệm: token hết hạn/vừa bị rotate-hết-hạn có thể trả 401
        (HTTPStatusError '401 Unauthorized') HOẶC 403 (HTTPStatusError '403 Forbidden') tuỳ trạng
        thái — cả hai đều cần refresh, không chỉ 401."""
        if isinstance(result, dict):
            raw = result.get("raw")
            if isinstance(raw, str) and any(
                needle in raw for needle in ("401", "403", "Unauthorized", "Forbidden")
            ):
                return True
        return False

    async def _refresh_token(self) -> None:
        """Refresh access_token bằng refresh_token (TCBS có rotation -> lưu token mới)."""
        tokens = await self.storage.get_tokens()
        if not tokens or not tokens.refresh_token:
            raise NotAuthenticated("Không có refresh_token. Chạy: mds-tcbs-login")
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": _BROWSER_UA}) as c:
            r = await c.post(settings.tcbs_token_url, data={
                "grant_type": "refresh_token", "refresh_token": tokens.refresh_token,
                "client_id": settings.tcbs_client_id, "client_secret": settings.tcbs_client_secret,
            }, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if r.status_code != 200:
            raise NotAuthenticated(f"Refresh thất bại HTTP {r.status_code}. Chạy lại: mds-tcbs-login")
        j = r.json()
        await self.storage.set_tokens(OAuthToken(
            access_token=j["access_token"], token_type=j.get("token_type", "Bearer"),
            expires_in=j.get("expires_in"),
            refresh_token=j.get("refresh_token", tokens.refresh_token), scope=j.get("scope")))

    async def _submit(self, name: str, args: Optional[dict] = None) -> Any:
        for attempt in range(2):
            await self._ensure_worker()
            fut: asyncio.Future = asyncio.get_event_loop().create_future()
            await self._queue.put((name, args, fut))  # type: ignore[union-attr]
            try:
                result = await fut
            except NotAuthenticated:
                raise
            except Exception:  # noqa: BLE001 - phiên chết -> tái lập vòng sau
                self._worker = None
                if attempt == 1:
                    raise
                continue
            # Token hết hạn (upstream 401 trong kết quả) -> refresh + tái kết nối rồi thử lại 1 lần
            if self._is_auth_error(result):
                if attempt == 0:
                    with contextlib.suppress(Exception):
                        await self._refresh_token()
                    await self.aclose()
                    continue
                raise NotAuthenticated("TCBS 401/403 sau khi refresh — chạy lại mds-tcbs-login")
            return result

    async def list_tools(self) -> list[str]:
        return await self._submit("__list__")

    async def call_tool(self, name: str, arguments: Optional[dict] = None) -> Any:
        return await self._submit(name, arguments)

    async def aclose(self) -> None:
        if self._queue is not None:
            with contextlib.suppress(Exception):
                await self._queue.put(None)
        if self._worker is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._worker, timeout=5)
        self._worker = self._queue = self._ready = None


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
