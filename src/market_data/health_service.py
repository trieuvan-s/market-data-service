"""Health & readiness — kiểm tra thật từng nguồn phụ thuộc, lúc khởi động và định kỳ.

Vì sao cần: `/health` cũ chỉ trả "ok" nếu tiến trình còn sống — nó KHÔNG phát hiện
được nguồn ngoài đã chết (VNDirect đổi API, Yahoo khoá endpoint, SEC chặn UA, TCBS
hết token). Service dạng microservice cần phân biệt rõ ba câu hỏi khác nhau:

  liveness  (/health/live)  — tiến trình còn sống? -> dùng để restart container
  readiness (/health/ready) — đủ nguồn để PHỤC VỤ chưa? -> dùng để vào/ra load balancer
  deep      (/health/deps)  — từng nguồn ra sao, trễ bao nhiêu? -> để người vận hành soi

Probe được thiết kế RẺ (1 request nhỏ, timeout riêng ngắn) và chạy song song, nên gọi
định kỳ không làm nguồn ngoài chặn IP.
"""
from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Optional

from .config import settings

log = logging.getLogger("mds.health")

OK, FAIL, SKIPPED = "ok", "fail", "skipped"

# Nhóm "required" quyết định readiness: mỗi nhóm cần ÍT NHẤT 1 probe ok.
# Nhóm optional chỉ hiện trạng thái, không làm service bị coi là chưa sẵn sàng —
# thiếu FA hay thiếu vĩ mô thì các endpoint khác vẫn phục vụ bình thường.
G_EOD_VN = "eod_vn"
G_WORLD_PX = "world_price"
G_FA_VN = "fa_vn"
G_MARKET_VN = "market_vn"
# FA VN: cần ÍT NHẤT một nguồn sống (tcbs-mcp, vndirect-fa hoặc vnstock-fa). Chúng là fallback tuần
# tự, KHÔNG phải kiểm chứng chéo — nhìn từng nguồn ở /health/deps.
# Market/sector VN: nguồn tự tính từ VNDirect/SSI (hoặc TCBS nếu MDS_MARKET_SOURCE=tcbs|auto).
REQUIRED_GROUPS = (G_EOD_VN, G_WORLD_PX, G_FA_VN, G_MARKET_VN)


@dataclass
class Probe:
    name: str
    group: str
    check: Callable[[], str]   # trả mô tả ngắn khi OK; raise khi lỗi
    required: bool = False


@dataclass
class ProbeResult:
    name: str
    group: str
    required: bool
    status: str
    latency_ms: Optional[int] = None
    detail: str = ""

    def as_dict(self) -> dict:
        return {"status": self.status, "group": self.group, "required": self.required,
                "latency_ms": self.latency_ms, "detail": self.detail}


@dataclass
class HealthState:
    started_at: float = field(default_factory=time.time)
    checked_at: Optional[float] = None
    results: dict[str, ProbeResult] = field(default_factory=dict)
    checks_run: int = 0
    last_error: Optional[str] = None


# --------------------------------------------------------------- các probe
def _probe_eod(provider_name: str) -> Callable[[], str]:
    def _check() -> str:
        import requests

        from .providers import get_providers
        prov = get_providers([provider_name])
        if not prov:
            raise RuntimeError(f"provider {provider_name} không khả dụng")
        s = requests.Session()
        s.headers.update({"User-Agent": settings.user_agent})
        s.request_timeout = settings.health_probe_timeout  # type: ignore[attr-defined]
        to = int(time.time())
        bars = prov[0].fetch(s, settings.health_probe_symbol, to - 10 * 86400, to, "D")
        if not bars:
            raise RuntimeError(f"không có nến cho {settings.health_probe_symbol}")
        return f"{len(bars)} nến, mới nhất {bars[-1].date}"
    return _check


def _probe_yahoo() -> str:
    from .providers.world import yahoo
    bars, meta = yahoo.ohlcv("AAPL", days=3, resolution="1d")
    return f"AAPL {bars[-1].date} ({meta.get('currency')})"


def _probe_tcbs() -> str:
    """Hai lớp: (1) có token chưa, (2) endpoint MCP có TỚI ĐƯỢC không.

    Chỉ xem token là chưa đủ và từng cho kết quả sai lệch: 2026-10-28 TCBS bật
    Cloudflare bot-protection trước gateway, mọi request không phải trình duyệt tới
    /mcp, /authorize, /token, /register đều bị 403 — token vẫn còn trong file nên
    probe cũ báo "ok" trong khi /v1/market/* đã chết sạch. Probe này KHÔNG gọi tool
    thật (refresh-token TCBS rotate theo lượt dùng, gọi thật sẽ đốt token vô ích):
    chỉ một request rỗng để phân biệt "chặn bởi WAF" với "chưa/không có quyền".
    """
    import requests

    from .fa_service import get_fa_service
    if not get_fa_service().token_present():
        raise RuntimeError("chưa đăng nhập TCBS (chạy mds-tcbs-login) -> /v1/fa/* trả 503")
    try:
        # allow_redirects=False: 2026-10-31 endpoint MCP trả 302 về trang chủ tcbs.com.vn
        # (HTML 200 nếu đi theo redirect) -> probe cũ báo "ok" trong khi tool MCP không gọi được.
        r = requests.get(settings.tcbs_mcp_url, timeout=settings.health_probe_timeout,
                         allow_redirects=False,
                         headers={"User-Agent": settings.user_agent,
                                  "Accept": "text/event-stream, application/json"})
    except requests.RequestException as e:
        raise RuntimeError(f"không tới được gateway TCBS: {type(e).__name__}: {e}") from e
    body = r.text[:2000] if r.headers.get("content-type", "").startswith("text/html") else ""
    if "cdn-cgi/challenge-platform" in body or "__CF$cv$params" in body:
        raise RuntimeError(
            f"gateway TCBS bị Cloudflare chặn (HTTP {r.status_code}) — /v1/market/*, "
            "/v1/sector/* sẽ lỗi; /v1/fa/* tự chuyển sang vnstock nếu bật fallback")
    if 300 <= r.status_code < 400:
        raise RuntimeError(
            f"endpoint TCBS MCP chuyển hướng (HTTP {r.status_code} -> {r.headers.get('location', '?')}) "
            "— không còn là endpoint MCP; /v1/market/*, /v1/sector/* lỗi, /v1/fa/* chạy bằng vnstock")
    if r.status_code >= 500:
        raise RuntimeError(f"gateway TCBS lỗi HTTP {r.status_code}")
    # 401/405/400 là BÌNH THƯỜNG ở đây: endpoint sống, chỉ là request rỗng không hợp lệ.
    return f"có token, gateway phản hồi HTTP {r.status_code}"


def _probe_vnstock_fa() -> str:
    """Gọi THẬT một lần (FPT overview): vnstock từng báo 'available' trong khi dữ liệu đã chết.
    Ghi kèm thế hệ vnstock + quyền BCTC để /health/deps phân biệt gen4 chết với gen5 chưa đăng nhập."""
    from .providers.fa import vnstock_provider as vns
    if not vns.available():
        raise RuntimeError("vnstock chưa cài/không import được")
    rows = vns.fa("FPT", "overview")
    if not rows:
        raise RuntimeError("vnstock trả rỗng cho FPT overview")
    note = f"vnstock {vns.version()}: FPT overview {len(rows)} dòng"
    try:
        vns.fa("FPT", "income", "year")
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ != "EntitlementError":
            raise
        note += " (BCTC cần đăng nhập khoá Cộng đồng — đang dùng VNDirect cho BCTC)"
    return note


def _probe_vndirect_fa() -> str:
    from .providers.fa.vndirect_fa import get_vndirect_fa
    return get_vndirect_fa().probe(settings.health_probe_symbol)


def _probe_market_vn() -> str:
    """Nguồn market/sector tự tính: phiên ĐỦ dữ liệu (giá + ngoại + vốn hoá) gần nhất phải có.

    Phiên hôm nay vừa đóng cửa thường chưa có số ngoại/vốn hoá (về sau vài giờ) -> không được vì thế mà báo nguồn
    chết cả buổi chiều. Xét tối đa 3 phiên gần nhất: có phiên đủ là sống; phiên mới nhất còn thiếu chỉ ghi chú.
    """
    from .market_service import get_market_service
    src = get_market_service()._derived().src
    days = src.trading_days(3)
    notes = []
    for d in reversed(days):
        day = src.day(d)
        if not day:
            notes.append(f"{d}: chưa có dữ liệu")
            continue
        n = len(day["rows"])
        if day["complete"]:
            return f"{d}: {n} mã đủ giá+ngoại+vốn hoá" + (f" (phiên mới hơn đang cập nhật: {'; '.join(notes)})" if notes else "")
        notes.append(f"{d}: thiếu ngoại/vốn hoá ({n} mã giá)")
    raise RuntimeError(f"không có phiên đủ dữ liệu trong {len(days)} phiên gần nhất: {'; '.join(notes)}")


def _probe_sec() -> str:
    if not settings.sec_user_agent:
        raise RuntimeError("chưa đặt MDS_SEC_USER_AGENT -> /v1/world/sec/* trả 503")
    from .providers.world import sec
    return f"AAPL -> CIK {sec.resolve_cik('AAPL')}"


def _probe_worldbank() -> str:
    from .providers.world import macro
    r = macro.worldbank("gdp_growth", "US", 1)
    return f"last_updated {r.get('last_updated')}"


def _probe_imf() -> str:
    from .providers.world import macro
    rows = macro.imf("gdp_growth", "USA", 1)["countries"]["USA"]
    return f"USA {rows[-1]['date']}" if rows else "rỗng"


def _probe_treasury() -> str:
    from .providers.world import macro
    data = macro.treasury_rates(1)["data"]
    return f"record_date {data[0]['record_date']}" if data else "rỗng"


def _probe_ecb() -> str:
    from .providers.world import macro
    rows = macro.ecb("EXR", "D.USD.EUR.SP00.A", 1)["data"]
    return f"EUR/USD {rows[-1]['date']}" if rows else "rỗng"


def _probe_fred() -> str:
    if not settings.fred_api_key:
        raise RuntimeError("chưa đặt MDS_FRED_API_KEY -> /v1/policy/us/fred/* trả 503")
    from .providers.world import macro
    return f"DGS10 {len(macro.fred('DGS10', 2)['data'])} điểm"


def build_probes() -> list[Probe]:
    probes = [Probe(p, G_EOD_VN, _probe_eod(p), required=True)
              for p in settings.provider_order]
    probes += [
        Probe("yahoo", G_WORLD_PX, _probe_yahoo, required=True),
        Probe("tcbs-mcp", G_FA_VN, _probe_tcbs, required=True),
        Probe("vndirect-fa", G_FA_VN, _probe_vndirect_fa, required=True),
        Probe("vnstock-fa", G_FA_VN, _probe_vnstock_fa, required=True),
        Probe("vndirect-market", G_MARKET_VN, _probe_market_vn, required=True),
        Probe("sec-edgar", "fa_us", _probe_sec),
        Probe("worldbank", "macro", _probe_worldbank),
        Probe("imf", "macro", _probe_imf),
        Probe("us-treasury", "macro", _probe_treasury),
        Probe("ecb", "macro", _probe_ecb),
        Probe("fred", "macro", _probe_fred),
    ]
    return probes


class HealthService:
    def __init__(self) -> None:
        self.state = HealthState()
        self._probes = build_probes()
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------ chạy probe
    def _run_one(self, p: Probe) -> ProbeResult:
        t0 = time.perf_counter()
        try:
            detail = p.check()
            return ProbeResult(p.name, p.group, p.required, OK,
                               int((time.perf_counter() - t0) * 1000), detail)
        except Exception as e:  # noqa: BLE001 - probe KHÔNG được phép làm sập service
            # Nguồn tuỳ chọn chưa cấu hình là trạng thái bình thường, không phải sự cố:
            # đánh dấu "skipped" để người vận hành khỏi đi tìm lỗi không có thật.
            msg = str(e)
            optional_unset = "chưa đặt" in msg or "chưa đăng nhập" in msg
            status = SKIPPED if (not p.required and optional_unset) else FAIL
            return ProbeResult(p.name, p.group, p.required, status,
                               int((time.perf_counter() - t0) * 1000),
                               f"{type(e).__name__}: {e}")

    async def check(self, only_required: bool = False) -> dict[str, ProbeResult]:
        probes = [p for p in self._probes if p.required or not only_required]
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=min(8, len(probes) or 1)) as ex:
            results = await asyncio.gather(
                *(loop.run_in_executor(ex, self._run_one, p) for p in probes))
        async with self._lock:
            prev = dict(self.state.results)
            for r in results:
                old = prev.get(r.name)
                if old and old.status != r.status:  # log chuyển trạng thái để lần ra sự cố
                    (log.warning if r.status == FAIL else log.info)(
                        "nguồn %s: %s -> %s (%s)", r.name, old.status, r.status, r.detail)
                elif not old and r.status == FAIL:
                    log.warning("nguồn %s LỖI: %s", r.name, r.detail)
                self.state.results[r.name] = r
            self.state.checked_at = time.time()
            self.state.checks_run += 1
        return {r.name: r for r in results}

    # ---------------------------------------------------------- tổng hợp
    def _groups(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in self.state.results.values():
            g = out.setdefault(r.group, {"required": r.required, "ok": 0, "fail": 0,
                                         "skipped": 0, "members": []})
            g[r.status] = g.get(r.status, 0) + 1
            g["members"].append(r.name)
        return out

    def ready(self) -> tuple[bool, dict]:
        """Sẵn sàng = MỖI nhóm bắt buộc có ít nhất 1 nguồn ok (nhờ fallback đa nguồn)."""
        groups = self._groups()
        missing = [g for g in REQUIRED_GROUPS if (groups.get(g) or {}).get("ok", 0) < 1]
        return not missing, {"groups": groups, "not_ready": missing or None}

    def ready_for(self, required: list[str]) -> tuple[bool, list[str]]:
        """Sẵn sàng theo nhóm do CONSUMER tự khai (mỗi nhóm cần >=1 nguồn ok). Nhóm lạ -> ValueError."""
        groups = self._groups()
        unknown = [g for g in required if g not in groups]
        if unknown:
            raise ValueError(f"nhóm không tồn tại: {unknown}. Có: {sorted(groups)}")
        return all(groups[g].get("ok", 0) >= 1 for g in required), [g for g in required if groups[g].get("ok", 0) < 1]

    def snapshot(self, verbose: bool = True) -> dict:
        ok_ready, info = self.ready()
        age = (None if self.state.checked_at is None
               else round(time.time() - self.state.checked_at, 1))
        interval = settings.health_check_interval
        out = {
            "ready": ok_ready,
            # stale = số liệu quá cũ (lỡ 3 vòng) -> đừng tin kết quả bên dưới
            "stale": age is None or (interval > 0 and age > interval * 3),
            "uptime_sec": round(time.time() - self.state.started_at, 1),
            "checked_at": self.state.checked_at,
            "age_sec": age,
            "checks_run": self.state.checks_run,
            "interval_sec": interval,
            "not_ready": info["not_ready"],
            "last_loop_error": self.state.last_error,
            "summary": {s: sum(1 for r in self.state.results.values() if r.status == s)
                        for s in (OK, FAIL, SKIPPED)},
        }
        if verbose:
            out["sources"] = {n: r.as_dict() for n, r in sorted(self.state.results.items())}
            out["groups"] = info["groups"]
        return out

    # ------------------------------------------------- vòng lặp định kỳ
    async def start_background(self) -> None:
        """Self-check lúc khởi động + lặp mỗi MDS_HEALTH_CHECK_INTERVAL giây (0 = tắt)."""
        if settings.health_check_interval <= 0:
            log.info("self-check định kỳ đã tắt (MDS_HEALTH_CHECK_INTERVAL=0)")
            return
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="mds-health-loop")

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
                ok_ready, info = self.ready()
                if not ok_ready:
                    log.error("SERVICE CHƯA SẴN SÀNG — nhóm thiếu nguồn: %s",
                              info["not_ready"])
            except asyncio.CancelledError:
                raise  # shutdown bình thường
            except Exception as e:  # noqa: BLE001 - vòng lặp không được phép chết
                self.state.last_error = f"{type(e).__name__}: {e}"
                log.exception("self-check lỗi")
            await asyncio.sleep(settings.health_check_interval)

    async def stop_background(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass


_health: Optional[HealthService] = None


def get_health_service() -> HealthService:
    global _health
    if _health is None:
        _health = HealthService()
    return _health
