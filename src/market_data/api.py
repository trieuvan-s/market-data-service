"""FastAPI application — HTTP interface for AmiBroker feed and technical-agent."""
from __future__ import annotations

import asyncio
import io
import json
import logging
from typing import List

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

import time

from . import indicators as ind
from .config import settings
from .envelope import stamp
from .exporters.amibroker import FORMAT_DEF, bars_to_rows
from .models import OHLCVResponse
from .fa_service import get_fa_service
from .health_service import get_health_service
from .market_service import BadScope, get_market_service
from .providers.fa.tcbs_mcp import NotAuthenticated
from .realtime import RealtimeNotConfigured, get_realtime_provider
from .router import DataRouter
from .service import get_service

_router = DataRouter()


async def _fa(coro):
    """Bọc lỗi FA/market: chưa login TCBS -> 503, lỗi nguồn -> 502."""
    try:
        return await coro
    except NotAuthenticated as e:
        raise HTTPException(status_code=503,
                            detail=f"{e} (chạy mds-tcbs-login rồi khởi động lại)")
    except BadScope as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except ExceptionGroup as e:
        # Bridge MCP của TCBS gói lỗi kết nối trong ExceptionGroup (vd Cloudflare chặn) — trả 503
        # có nghĩa thay vì 502 "unhandled errors in a TaskGroup".
        leaf = e.exceptions[0] if e.exceptions else e
        raise HTTPException(status_code=503, detail=(
            "nguồn TCBS không kết nối được (đang bị chặn/nâng cấp) và endpoint này không có "
            f"nguồn dự phòng: {type(leaf).__name__}: {str(leaf)[:160]}"))
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "EntitlementError":
            # vnstock 5 cấp Khách không có BCTC/ratio: thiếu quyền, không phải lỗi nguồn -> 503, không retry
            raise HTTPException(status_code=503, detail=(
                "vnstock cần đăng nhập khoá cấp Cộng đồng (chạy `vnstock register` trong terminal) mới có "
                f"BCTC/ratio; BCTC không cần khoá có ở ?source=vndirect. Chi tiết: {str(e)[:200]}"))
        raise HTTPException(status_code=502, detail=f"lỗi nguồn dữ liệu: {type(e).__name__}: {e}")

app = FastAPI(title=settings.api_title, version=settings.api_version)


@app.middleware("http")
async def _envelope(request: Request, call_next):
    """P0-C: gắn source/asof/currency/unit vào MỌI response JSON 200 của GET /v1/* (xem envelope.py)."""
    resp = await call_next(request)
    if (request.method != "GET" or not request.url.path.startswith("/v1/")
            or resp.status_code != 200 or "application/json" not in resp.headers.get("content-type", "")):
        return resp
    body = b"".join([c async for c in resp.body_iterator])
    try:
        out = json.dumps(stamp(request.url.path, json.loads(body)), ensure_ascii=False,
                         separators=(",", ":")).encode()
    except Exception:  # noqa: BLE001 - envelope chỉ là lớp bổ sung, không được làm hỏng dữ liệu gốc
        logging.getLogger("mds.envelope").exception("stamp lỗi %s", request.url.path)
        out = body
    headers = {k: v for k, v in resp.headers.items() if k.lower() != "content-length"}
    return Response(out, status_code=resp.status_code, headers=headers)

from .api_world import router as world_router  # noqa: E402  (sau khi app đã tạo)

app.include_router(world_router)


@app.on_event("startup")
async def _startup() -> None:
    """Self-check nguồn phụ thuộc ngay khi khởi động + hẹn lặp định kỳ.

    KHÔNG await lần kiểm tra đầu: nếu một nguồn ngoài treo thì service vẫn phải lên
    và phục vụ được các endpoint khác; /health/ready sẽ nói chưa sẵn sàng cho tới khi
    vòng kiểm tra đầu xong.
    """
    await get_health_service().start_background()
    if settings.market_source != "tcbs":
        # Làm nóng cache đĩa 60 phiên ở nền: lần gọi đầu với days lớn (cold ~0,25s/ngày) không bị treo
        async def _prewarm() -> None:
            try:
                await get_market_service()._derived()._load(60)
            except Exception as e:  # noqa: BLE001 - chỉ là tối ưu, không được làm sập service
                logging.getLogger("mds.market").warning("prewarm market lỗi: %s", e)
        app.state.market_prewarm = asyncio.create_task(_prewarm())


@app.on_event("shutdown")
async def _shutdown() -> None:
    try:
        await get_health_service().stop_background()
    except Exception:  # noqa: BLE001
        pass
    try:
        await get_fa_service()._bridge.aclose()
    except Exception:  # noqa: BLE001
        pass


@app.get("/health")
def health() -> dict:
    """Tổng quan cấu hình + trạng thái self-check gần nhất (KHÔNG gọi nguồn ngoài)."""
    from .router import describe
    from .world_service import MARKETS
    h = get_health_service().snapshot(verbose=False)
    return {"status": "ok", "ready": h["ready"], "symbols": len(get_service().symbols()),
            "routing": describe(),
            "fa": {"provider": "tcbs-mcp", "authenticated": get_fa_service().token_present()},
            "world": {"markets": sorted(MARKETS),
                      "sources": ["yahoo", "sec-edgar", "worldbank", "imf",
                                  "us-treasury", "ecb", "coingecko"],
                      "fred_configured": bool(settings.fred_api_key)},
            "self_check": h}


@app.get("/health/live")
def health_live() -> dict:
    """LIVENESS — chỉ chứng tỏ tiến trình còn phục vụ được. Dùng cho restart policy.
    Không bao giờ trả lỗi vì nguồn ngoài chết (nếu không container sẽ bị restart oan)."""
    h = get_health_service()
    return {"status": "alive", "uptime_sec": round(time.time() - h.state.started_at, 1)}


@app.get("/health/ready")
async def health_ready(response: Response,
                       refresh: bool = Query(False, description="1 = kiểm tra lại ngay")):
    """READINESS — đủ nguồn để phục vụ chưa? Dùng cho load balancer / orchestrator.
    Trả **503** khi một nhóm nguồn bắt buộc không còn nguồn nào sống."""
    h = get_health_service()
    if refresh or h.state.checked_at is None:
        await h.check(only_required=True)
    snap = h.snapshot(verbose=False)
    if not snap["ready"]:
        response.status_code = 503
    return snap


@app.get("/health/deps")
async def health_deps(refresh: bool = Query(False, description="1 = kiểm tra lại ngay"),
                      timeout: int = Query(0, ge=0, le=120,
                                           description="giây chờ tối đa khi refresh")):
    """DEEP CHECK — từng nguồn: ok/fail/skipped, độ trễ, lý do lỗi.
    Mặc định trả kết quả self-check gần nhất; `refresh=1` để kiểm tra lại tại chỗ."""
    h = get_health_service()
    if refresh or h.state.checked_at is None:
        try:
            await asyncio.wait_for(h.check(), timeout or settings.http_timeout * 2)
        except asyncio.TimeoutError:
            raise HTTPException(status_code=504, detail="kiểm tra nguồn quá thời gian chờ")
    return h.snapshot(verbose=True)


# ---- FA endpoints (Technical agent gọi; nguồn = TCBS MCP qua bridge) ----
@app.get("/v1/fa/overview/{symbol}")
async def fa_overview(symbol: str, source: str = "tcbs"):
    return await _fa(get_fa_service().overview(symbol, source))


@app.get("/v1/fa/ratios/{symbol}")
async def fa_ratios(symbol: str, period: str = "year", from_year: int = 0, source: str = "tcbs"):
    return await _fa(get_fa_service().ratios(symbol, period, from_year or None, source))


@app.get("/v1/fa/income/{symbol}")
async def fa_income(symbol: str, period: str = "year", from_year: int = 0, source: str = "tcbs"):
    return await _fa(get_fa_service().income(symbol, period, from_year or None, source))


@app.get("/v1/fa/balance/{symbol}")
async def fa_balance(symbol: str, period: str = "year", from_year: int = 0, source: str = "tcbs"):
    return await _fa(get_fa_service().balance(symbol, period, from_year or None, source))


@app.get("/v1/fa/cashflow/{symbol}")
async def fa_cashflow(symbol: str, period: str = "year", from_year: int = 0, source: str = "tcbs"):
    return await _fa(get_fa_service().cashflow(symbol, period, from_year or None, source))


@app.get("/v1/fa/rating/{symbol}")
async def fa_rating(symbol: str, ftype: str = "TICKER"):
    return await _fa(get_fa_service().rating(symbol, ftype))


# ---- Market & Sector (MDS_MARKET_SOURCE: derived=VNDirect/SSI | tcbs; cache ngắn MDS_MARKET_CACHE_TTL) ----
def _m():
    return get_market_service()


@app.get("/v1/market/overview")
async def market_overview(exchange: str = "HOSE"):
    return await _fa(_m().market_overview(exchange))


@app.get("/v1/market/breadth")
async def market_breadth(exchange: str = "HOSE", days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().breadth(exchange, "ALL", days))


@app.get("/v1/market/foreign")
async def market_foreign(exchange: str = "HOSE", days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().foreign(exchange, "ALL", days))


@app.get("/v1/market/flow")
async def market_flow(exchange: str = "HOSE", days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().flow(exchange, "ALL", days))


@app.get("/v1/market/index")
async def market_index(exchange: str = "HOSE", days: int = Query(0, ge=0)):
    return await _fa(_m().index(exchange, "ALL", days))


@app.get("/v1/market/leaders")
async def market_leaders(exchange: str = "VN30"):
    return await _fa(_m().leaders(exchange, "ALL"))


@app.get("/v1/market/heatmap")
async def market_heatmap(exchange: str = "HOSE", limit: int = Query(0, ge=0), sort: str = "mc"):
    return await _fa(_m().heatmap(exchange, "ALL", limit, sort))


@app.get("/v1/sector/list")
async def sector_list():
    return await _fa(_m().sector_list())


@app.get("/v1/sector/overview")
async def sector_overview():
    return await _fa(_m().sector_overview())


@app.get("/v1/sector/money-flow")
async def sector_money_flow(industries: str = "ALL", days: int = Query(30, ge=0, le=400)):
    """FMI: tỷ trọng GTGD của top-5 mã hút tiền trong ngành. industries = CSV mã ICB."""
    return await _fa(_m().money_flow(industries, days))


@app.get("/v1/sector/{code}/breadth")
async def sector_breadth(code: str, days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().breadth("ALL", code, days))


@app.get("/v1/sector/{code}/foreign")
async def sector_foreign(code: str, days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().foreign("ALL", code, days))


@app.get("/v1/sector/{code}/flow")
async def sector_flow(code: str, days: int = Query(30, ge=0, le=400)):
    return await _fa(_m().flow("ALL", code, days))


@app.get("/v1/sector/{code}/index")
async def sector_index(code: str, days: int = Query(0, ge=0)):
    return await _fa(_m().index("ALL", code, days))


@app.get("/v1/sector/{code}/leaders")
async def sector_leaders(code: str):
    return await _fa(_m().leaders("ALL", code))


@app.get("/v1/sector/{code}/heatmap")
async def sector_heatmap(code: str, limit: int = Query(0, ge=0), sort: str = "mc"):
    return await _fa(_m().heatmap("ALL", code, limit, sort))


@app.get("/v1/symbols")
def symbols() -> dict:
    syms = get_service().symbols()
    return {"count": len(syms), "symbols": syms}


@app.get("/v1/ohlcv/{symbol}", response_model=OHLCVResponse)
def ohlcv(symbol: str, days: int = Query(40, ge=1, le=3650),
          resolution: str = "D") -> OHLCVResponse:
    bars, src = get_service().get_ohlcv(symbol, days=days, resolution=resolution)
    if not bars:
        raise HTTPException(status_code=404, detail=f"No data for {symbol}")
    return OHLCVResponse(symbol=symbol.upper(), resolution=resolution,
                         source=src, count=len(bars), bars=bars)


@app.get("/v1/indicators/{symbol}")
async def indicators(symbol: str, days: int = Query(400, ge=30, le=3650),
                     source: str = "computed"):
    """Chỉ báo kỹ thuật. source=computed (mặc định, đầy đủ SMA/EMA/RSI/MACD/BB/ATR/ADX/Stoch
    tự tính) hoặc source=tcbs (precomputed từ TCBS)."""
    if source == "tcbs":
        return await _fa(get_fa_service().technical(symbol))

    def _compute():
        bars, src = get_service().get_ohlcv(symbol, days=days)
        if not bars:
            return None
        return ind.snapshot(symbol.upper(), src, bars)

    snap = await run_in_threadpool(_compute)
    if snap is None:
        raise HTTPException(status_code=404, detail=f"No data for {symbol}")
    return snap


@app.get("/v1/export/amibroker", response_class=PlainTextResponse)
def export_amibroker(symbols: str = Query("", description="CSV of tickers; empty = full universe"),
                     days: int = Query(40, ge=1, le=3650)) -> PlainTextResponse:
    """Return an AmiBroker-ready ASCII CSV (Ticker,Date,O,H,L,C,V)."""
    svc = get_service()
    syms: List[str] = ([s.strip().upper() for s in symbols.split(",") if s.strip()]
                       or svc.symbols())
    data = svc.get_many(syms, days=days)
    buf = io.StringIO()
    buf.write("Ticker,Date,Open,High,Low,Close,Volume\n")
    rows = []
    for sym, (bars, _src) in data.items():
        if bars:
            rows.extend(bars_to_rows(sym, bars, settings.price_multiplier))
    rows.sort(key=lambda r: (r[0], r[1]))
    for r in rows:
        buf.write(",".join(r) + "\n")
    return PlainTextResponse(buf.getvalue(), media_type="text/csv")


@app.get("/v1/export/amibroker.format", response_class=PlainTextResponse)
def export_format() -> PlainTextResponse:
    return PlainTextResponse(FORMAT_DEF, media_type="text/plain")


@app.get("/v1/data", response_model=OHLCVResponse)
def data(symbol: str, intent: str = Query("eod", description="eod | intraday | realtime"),
         days: int = Query(40, ge=1, le=3650), resolution: str = "D") -> OHLCVResponse:
    """Một cửa theo intent: eod (công khai) hoặc intraday/realtime (cần key)."""
    try:
        bars, src = _router.get(intent, symbol, days=days, resolution=resolution)
    except RealtimeNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not bars:
        raise HTTPException(status_code=404, detail=f"No data for {symbol} (intent={intent})")
    return OHLCVResponse(symbol=symbol.upper(), resolution=resolution,
                         source=src, count=len(bars), bars=bars)


@app.get("/v1/intraday/{symbol}", response_model=OHLCVResponse)
def intraday(symbol: str, resolution: str = "1",
             days: int = Query(1, ge=1, le=30)) -> OHLCVResponse:
    """Nến trong phiên (intraday). CẦN API KEY — chưa cấu hình sẽ trả 503.

    resolution: số phút ("1","5","15","60") tuỳ nhà cung cấp.
    """
    try:
        provider = get_realtime_provider()
    except RealtimeNotConfigured as e:
        raise HTTPException(
            status_code=503,
            detail=(f"Chưa cấu hình realtime ({settings.realtime_provider}): {e}. "
                    "Đặt các biến MDS_SSI_CONSUMER_ID/SECRET (hoặc MDS_DNSE_*) rồi khởi động lại."),
        )
    to = int(time.time())
    frm = to - days * 86400
    bars = provider.get_intraday(symbol.upper(), resolution, frm, to)
    if not bars:
        raise HTTPException(status_code=404, detail=f"No intraday data for {symbol}")
    return OHLCVResponse(symbol=symbol.upper(), resolution=f"{resolution}m",
                         source=provider.name, count=len(bars), bars=bars)
