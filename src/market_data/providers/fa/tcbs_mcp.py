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
import os
import re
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


class TCBSToolError(RuntimeError):
    """TCBS trả lỗi upstream DƯỚI DẠNG kết quả tool (`{"raw": "Error calling tool ... HTTP error 400 ..."}`)
    chứ không phải HTTP status thật. Phải nổi lên thành lỗi, KHÔNG được phục vụ như dữ liệu 200.

    `status` = mã HTTP đọc được trong thông báo (0 nếu không đọc được). TCBS dùng 400 cho mã không có.
    """

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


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

    # Khớp CÓ NEO để traceId/mã lỗi tình cờ chứa "401" không bị hiểu thành hết hạn token.
    _AUTH_RE = re.compile(r"HTTP error (?:401|403)\b|\b(?:Unauthorized|Forbidden)\b")
    _ERR_RE = re.compile(r"Error calling tool|HTTP error \d{3}")
    _STATUS_RE = re.compile(r"HTTP error (\d{3})")

    @classmethod
    def _raw_error(cls, result: Any) -> Optional[str]:
        """Thông báo lỗi upstream nếu kết quả tool thực chất là lỗi (TCBS gói lỗi vào {raw:...})."""
        if isinstance(result, dict):
            raw = result.get("raw")
            if isinstance(raw, str) and cls._ERR_RE.search(raw):
                return raw
        return None

    @classmethod
    def _is_auth_error(cls, result: Any) -> bool:
        """Token hết hạn/bị rotate có thể trả 401 HOẶC 403 tuỳ trạng thái — cả hai đều cần refresh."""
        raw = cls._raw_error(result)
        return bool(raw and cls._AUTH_RE.search(raw))

    async def _refresh_token(self) -> None:
        """Refresh access_token bằng refresh_token (TCBS có rotation -> lưu token mới)."""
        tokens = await self.storage.get_tokens()
        if not tokens or not tokens.refresh_token:
            raise NotAuthenticated("Không có refresh_token. Chạy: mds-tcbs-login")
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": _BROWSER_UA}) as c:
            cid, sec = _client_creds(self.storage)
            r = await c.post(_token_endpoint(self.storage), data={
                "grant_type": "refresh_token", "refresh_token": tokens.refresh_token,
                "client_id": cid, "client_secret": sec,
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
            # Lỗi upstream khác (vd 400 cho mã không có): nổi lên thành lỗi, đừng phục vụ như dữ liệu.
            raw = self._raw_error(result)
            if raw:
                m = self._STATUS_RE.search(raw)
                raise TCBSToolError(raw[:300], int(m.group(1)) if m else 0)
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
# ---------------------------------------------------------------------------
# OAuth discovery + dynamic client registration (DCR)
#
# TCBS đã BỎ client dùng chung "tcinvest": gateway trả {"code":"203036",
# "message":"Invalid client"} (kiểm chứng 2026-10-28). Server giờ công bố metadata
# chuẩn RFC 8414 tại /.well-known/oauth-authorization-server, trong đó có
# registration_endpoint -> mỗi cài đặt phải TỰ ĐĂNG KÝ client của mình (RFC 7591)
# rồi dùng client_id/secret riêng đó. client_id/secret vì vậy là dữ liệu CHẠY RA,
# lưu cùng token file, không còn là hằng số trong config.
# ---------------------------------------------------------------------------
_WELL_KNOWN = "/.well-known/oauth-authorization-server"


def _metadata_urls() -> list[str]:
    """Các URL metadata cần thử, THEO ĐÚNG THỨ TỰ ƯU TIÊN.

    MDS_TCBS_MCP_URL = https://mcp.tcbs.com.vn/mcp/tcinvest/ -> tenant là "tcinvest".
    RFC 8414 quy định chèn path vào SAU phần .well-known, và với TCBS đây không chỉ là
    chuyện đúng chuẩn mà là khác biệt sống/chết (đo thật 2026-10-28):

      /.well-known/oauth-authorization-server/tcinvest  -> 200, endpoint /tcinvest/*
      /.well-known/oauth-authorization-server           -> 200 nhưng endpoint gốc
                                                           /authorize, /token, /register
                                                           ĐỀU bị Cloudflare chặn 403
      /tcinvest/.well-known/oauth-authorization-server  -> 403 (Cloudflare)

    Nói cách khác metadata ở gốc trỏ sang bộ endpoint mà client không phải trình duyệt
    không gọi được. Phải ưu tiên bản có tenant.
    """
    u = urlparse(settings.tcbs_mcp_url)
    base = f"{u.scheme}://{u.netloc}"
    # path "/mcp/tcinvest/" -> tenant "tcinvest" (bỏ tiền tố "mcp")
    parts = [p for p in u.path.split("/") if p and p != "mcp"]
    urls = [f"{base}{_WELL_KNOWN}/{'/'.join(parts)}"] if parts else []
    urls.append(base + _WELL_KNOWN)
    return urls


def discover_oauth_metadata(base: str = "") -> dict:
    """Đọc metadata OAuth của server. Lỗi -> quay về các URL cấu hình sẵn (bản cũ)."""
    urls = [base.rstrip("/") + _WELL_KNOWN] if base else _metadata_urls()
    for url in urls:
        try:
            r = requests.get(url, timeout=20, headers={"Accept": "application/json",
                                                       "User-Agent": _BROWSER_UA})
            if r.status_code == 200:
                meta = r.json()
                if meta.get("authorization_endpoint") and meta.get("token_endpoint"):
                    meta["_metadata_url"] = url
                    return meta
        except (requests.RequestException, ValueError):
            continue
    return {"authorization_endpoint": settings.tcbs_authorize_url,
            "token_endpoint": settings.tcbs_token_url,
            "registration_endpoint": settings.tcbs_authorize_url.rsplit("/", 1)[0]
            + "/register",
            "_fallback": True}


def register_client(meta: dict, callback: str) -> dict:
    """Đăng ký client động (RFC 7591). Trả dict có client_id (+ client_secret nếu có)."""
    endpoint = meta.get("registration_endpoint")
    if not endpoint:
        raise RuntimeError("Server không công bố registration_endpoint — không thể đăng ký "
                           "client động. Đặt MDS_TCBS_CLIENT_ID/SECRET thủ công nếu TCBS "
                           "cấp riêng cho bạn.")
    r = requests.post(endpoint, json={
        "client_name": "market-data-service",
        "redirect_uris": [callback],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
    }, timeout=30, headers={"Accept": "application/json", "User-Agent": _BROWSER_UA})
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Đăng ký client thất bại HTTP {r.status_code}: {r.text[:200]}")
    data = r.json()
    if not data.get("client_id"):
        raise RuntimeError(f"Server không trả client_id: {str(data)[:200]}")
    return data


async def _stored_client(storage: "FileTokenStorage") -> Optional[tuple[str, str]]:
    """client_id/secret đã đăng ký trước đó (nếu có)."""
    info = await storage.get_client_info()
    if info and info.client_id and info.client_id != "tcinvest":
        return info.client_id, (info.client_secret or "")
    return None


def _client_creds(storage: "FileTokenStorage") -> tuple[str, str]:
    """Dùng cho luồng chạy nền (refresh): ưu tiên client đã đăng ký, rồi tới config."""
    info = storage._data.get("client") or {}
    cid = info.get("client_id") or settings.tcbs_client_id
    sec = info.get("client_secret") or settings.tcbs_client_secret
    return cid, sec


def _token_endpoint(storage: "FileTokenStorage") -> str:
    """token_endpoint đã lưu lúc login; chưa có thì theo config."""
    return (storage._data.get("oauth_meta") or {}).get("token_endpoint")         or settings.tcbs_token_url


def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


async def _persist(storage: FileTokenStorage, raw: dict,
                   client_id: str = "", client_secret: str = "",
                   callback: str = "", meta: Optional[dict] = None) -> None:
    if meta:  # nhớ endpoint đã discovery để lần refresh sau dùng đúng chỗ
        storage._data["oauth_meta"] = {k: meta.get(k) for k in
                                       ("authorization_endpoint", "token_endpoint",
                                        "registration_endpoint", "issuer")}
    client = OAuthClientInformationFull(
        client_id=client_id or settings.tcbs_client_id,
        client_secret=client_secret or settings.tcbs_client_secret,
        redirect_uris=[callback or settings.tcbs_callback_url],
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



async def _persist_client(storage: FileTokenStorage, client_id: str, client_secret: str,
                          callback: str, meta: dict) -> None:
    """Lưu client vừa đăng ký NGAY, trước khi người dùng đi đăng nhập — nếu không,
    chạy lại lệnh sẽ đăng ký thêm client mới, để lại rác trên hệ thống TCBS."""
    storage._data["oauth_meta"] = {k: meta.get(k) for k in
                                   ("authorization_endpoint", "token_endpoint",
                                    "registration_endpoint", "issuer")}
    await storage.set_client_info(OAuthClientInformationFull(
        client_id=client_id, client_secret=client_secret or None,
        redirect_uris=[callback], grant_types=["authorization_code", "refresh_token"],
        response_types=["code"], token_endpoint_auth_method="client_secret_post"))


def login_cli() -> int:
    """Đăng nhập TCBS một lần (OOB). Chạy được ở bất kỳ máy nào có trình duyệt.

    Luồng chuẩn: đọc metadata OAuth của server -> đăng ký client động nếu chưa có ->
    authorize (PKCE) -> đổi code lấy token. Không còn dựa vào client dùng chung.
    """
    bridge = TCBSBridge()
    meta = discover_oauth_metadata()
    callback = settings.tcbs_callback_url
    if meta.get("_fallback"):
        print("[Cảnh báo] Không đọc được metadata OAuth của server, dùng URL cấu hình sẵn.")

    # client_id: ưu tiên cái đã đăng ký trước đó (trong token file), rồi tới biến môi
    # trường nếu TCBS cấp riêng, cuối cùng mới tự đăng ký động.
    saved = asyncio.run(_stored_client(bridge.storage))
    if saved:
        client_id, client_secret = saved
        print(f"[OK] Dùng client đã đăng ký trước đó: {client_id[:8]}…")
    elif os.getenv("MDS_TCBS_CLIENT_ID"):
        client_id, client_secret = settings.tcbs_client_id, settings.tcbs_client_secret
        print(f"[OK] Dùng client từ biến môi trường: {client_id}")
    else:
        print(f"[..] Đăng ký client động tại {meta.get('registration_endpoint')}")
        try:
            reg = register_client(meta, callback)
        except (RuntimeError, requests.RequestException) as e:
            print(f"[LỖI] {e}")
            return 1
        client_id, client_secret = reg["client_id"], reg.get("client_secret", "")
        # Lưu NGAY: đăng ký lại mỗi lần chạy là tạo rác client trên hệ thống TCBS.
        asyncio.run(_persist_client(bridge.storage, client_id, client_secret,
                                    callback, meta))
        print(f"[OK] Đã đăng ký client mới: {client_id[:8]}… (đã lưu vào "
              f"{bridge.storage.path})")

    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": callback,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = meta["authorization_endpoint"] + "?" + urlencode(params)
    # URL authorize dài ~240 ký tự nên bị TERMINAL NGẮT DÒNG; copy tay từ terminal rất dễ
    # mất/tráo ký tự (đã xảy ra thật: redirect_uri bị cắt còn "https://mcp.tcbs" -> TCBS
    # trả invalid_request). Vì vậy: tự mở trình duyệt, đồng thời ghi ra file .url bấm được
    # và file .txt một dòng — để người dùng KHÔNG phải copy từ màn hình terminal.
    # Ghi vào logs/ (đã gitignore), KHÔNG ghi vào gốc repo để khỏi lẫn vào commit.
    url_file = Path(settings.export_dir).parent / "logs" / "tcbs_login_url.txt"
    link_file = url_file.with_suffix(".url")
    try:
        url_file.parent.mkdir(parents=True, exist_ok=True)
        url_file.write_text(auth_url + "\n", encoding="utf-8")
        link_file.write_text(f"[InternetShortcut]\nURL={auth_url}\n", encoding="utf-8")
    except OSError:
        url_file = link_file = None  # type: ignore[assignment]

    opened = False
    try:
        import webbrowser
        opened = webbrowser.open(auth_url)
    except Exception:  # noqa: BLE001
        opened = False

    print("=== Đăng nhập TCBS (OOB) ===")
    print("1)", "Trình duyệt đã được mở sẵn ở trang đăng nhập TCBS."
          if opened else "Mở trang đăng nhập TCBS bằng MỘT trong các cách dưới.")
    if link_file:
        print(f"   · Bấm đúp file: {link_file}")
        print(f"   · Hoặc mở file rồi copy nguyên dòng: {url_file}")
    print("   · ĐỪNG copy URL từ màn hình terminal — nó bị ngắt dòng, dán vào sẽ sai.\n")
    print(f"2) Sau khi đăng nhập, trình duyệt nhảy về {settings.tcbs_callback_url}?code=...")
    print("   Copy URL đó TỪ THANH ĐỊA CHỈ trình duyệt (chỗ này copy mới chính xác).")
    pasted = input("3) Dán TOÀN BỘ URL callback đó vào đây rồi Enter:\n> ").strip()
    pasted = pasted.strip('"').strip("'")

    q = parse_qs(urlparse(pasted).query)
    code = (q.get("code") or [""])[0]
    st = (q.get("state") or [""])[0]
    if not code:
        print("[LỖI] Không tìm thấy 'code' trong URL đã dán.")
        if "error" in q or "invalid_request" in pasted:
            # Ca đã gặp thật: URL authorize bị copy sai từ terminal -> redirect_uri cụt
            # ("https://mcp.tcbs") -> TCBS trả invalid_request ngay ở trang authorize.
            print("      Trang TCBS báo lỗi ngay từ bước authorize. Gần như chắc chắn URL")
            print("      authorize đã bị copy thiếu/sai. Chạy lại lệnh này rồi MỞ BẰNG FILE")
            print("      .url ở trên, đừng copy URL từ màn hình terminal.")
        elif pasted and "?" not in pasted:
            print("      URL dán vào không có phần '?...' — copy thiếu. Copy lại TOÀN BỘ")
            print("      thanh địa chỉ sau khi trình duyệt nhảy về trang callback.")
        return 1
    if st and st != state:
        print("[LỖI] state không khớp — có thể bị can thiệp. Dừng để an toàn.")
        return 1

    r = requests.post(
        meta["token_endpoint"],
        data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": callback,
            "client_id": client_id,
            "client_secret": client_secret,
            "code_verifier": verifier,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json", "User-Agent": _BROWSER_UA},
        timeout=30,
    )
    if r.status_code != 200:
        print(f"[LỖI] Đổi token thất bại HTTP {r.status_code}: {r.text[:200]}")
        return 1
    asyncio.run(_persist(bridge.storage, r.json(), client_id, client_secret,
                         callback, meta))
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
