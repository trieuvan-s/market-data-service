"""FastAPI application — HTTP interface for AmiBroker feed and technical-agent."""
from __future__ import annotations

import io
from typing import List

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

import time

from . import indicators as ind
from .config import settings
from .exporters.amibroker import FORMAT_DEF, bars_to_rows
from .models import IndicatorSnapshot, OHLCVResponse
from .fa_service import get_fa_service
from .providers.fa.tcbs_mcp import NotAuthenticated
from .realtime import RealtimeNotConfigured, get_realtime_provider
from .router import DataRouter
from .service import get_service

_router = DataRouter()


async def _fa(coro):
    """Bọc lỗi FA: chưa login -> 503, lỗi TCBS -> 502."""
    try:
        return await coro
    except NotAuthenticated as e:
        raise HTTPException(status_code=503,
                            detail=f"{e} (chạy mds-tcbs-login rồi khởi động lại)")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"TCBS error: {type(e).__name__}: {e}")

app = FastAPI(title=settings.api_title, version=settings.api_version)


@app.on_event("shutdown")
async def _shutdown() -> None:
    try:
        await get_fa_service()._bridge.aclose()
    except Exception:  # noqa: BLE001
        pass


@app.get("/health")
def health() -> dict:
    from .router import describe
    return {"status": "ok", "symbols": len(get_service().symbols()),
            "routing": describe(),
            "fa": {"provider": "tcbs-mcp", "authenticated": get_fa_service().token_present()}}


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
