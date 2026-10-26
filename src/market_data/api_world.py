"""Endpoint THẾ GIỚI: /v1/world/* (giá, chỉ số, FA Mỹ) và /v1/policy/* (vĩ mô, chính sách).

Tách khỏi api.py để api.py (phần VN) không phình ra; app chính chỉ include_router.
Mọi nguồn ở đây công khai, KHÔNG cần auth — agent/service khác gọi thẳng HTTP.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from starlette.concurrency import run_in_threadpool

from .providers.world import UpstreamError
from .world_service import MARKETS, UnknownMarket, get_world_service

router = APIRouter(prefix="/v1", tags=["world"])

_MARKET_Q = Query("", description=f"Thị trường: {'/'.join(MARKETS)} (rỗng = suy từ mã)")


def _w():
    return get_world_service()


async def _call(fn, *a, **kw):
    """Provider là requests (blocking) -> chạy ở threadpool; map lỗi sang HTTP."""
    try:
        return await run_in_threadpool(fn, *a, **kw)
    except (UnknownMarket, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except UpstreamError as e:
        msg = str(e)
        if "không có" in msg or "Không tìm thấy" in msg:
            raise HTTPException(status_code=404, detail=msg)
        if "Chưa cấu hình" in msg:
            raise HTTPException(status_code=503, detail=msg)
        raise HTTPException(status_code=502, detail=msg)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"world error: {type(e).__name__}: {e}")


# ------------------------------------------------------- khám phá / metadata
@router.get("/world/markets")
async def world_markets():
    """Danh mục thị trường, hậu tố mã, alias chỉ số, cặp FX — agent đọc 1 lần rồi tự gọi."""
    return _w().markets()


# ---------------------------------------------------------------- giá & TA
@router.get("/world/ohlcv/{symbol}")
async def world_ohlcv(symbol: str, market: str = _MARKET_Q,
                      days: int = Query(120, ge=1, le=3650),
                      resolution: str = Query("1d", description="1d/1wk/1mo hoặc 1m/5m/60m")):
    return await _call(_w().ohlcv, symbol, market, days, resolution)


@router.get("/world/quote/{symbol}")
async def world_quote(symbol: str, market: str = _MARKET_Q):
    return await _call(_w().quote, symbol, market)


@router.get("/world/quotes")
async def world_quotes(symbols: str = Query(..., description="CSV mã, vd AAPL,MSFT,7203.T"),
                       market: str = _MARKET_Q):
    return await _call(_w().quotes, symbols, market)


@router.get("/world/indicators/{symbol}")
async def world_indicators(symbol: str, market: str = _MARKET_Q,
                           days: int = Query(400, ge=30, le=3650),
                           resolution: str = "1d"):
    """TA tự tính (SMA/EMA/RSI/MACD/BB/ATR/ADX/Stoch) — cùng bộ với cổ phiếu VN."""
    return await _call(_w().indicators, symbol, market, days, resolution)


@router.get("/world/indices")
async def world_indices(market: str = _MARKET_Q):
    return await _call(_w().indices, market)


@router.get("/world/fx")
async def world_fx(pairs: str = Query("usdkrw,usdjpy,usdcny,usdvnd")):
    return await _call(_w().fx, pairs)


@router.get("/world/crypto")
async def world_crypto(ids: str = "bitcoin,ethereum", vs: str = "usd"):
    return await _call(_w().crypto, ids, vs)


@router.get("/world/snapshot")
async def world_snapshot(market: str = _MARKET_Q):
    """Một cửa đầu phiên: chỉ số 4 thị trường + tỷ giá + lãi suất KB Mỹ."""
    return await _call(_w().snapshot, market)


# ------------------------------------------------- FA Mỹ (SEC EDGAR / XBRL)
@router.get("/world/sec/lookup")
async def sec_lookup(query: str = Query(..., description="Ticker hoặc tên công ty"),
                     limit: int = Query(10, ge=1, le=100)):
    return await _call(_w().sec_lookup, query, limit)


@router.get("/world/sec/filings/{ident}")
async def sec_filings(ident: str, forms: str = Query("", description="CSV, vd 10-K,10-Q,8-K"),
                      limit: int = Query(20, ge=1, le=200)):
    """Hồ sơ công bố gần nhất của công ty Mỹ (ident = ticker hoặc CIK)."""
    return await _call(_w().sec_filings, ident, forms, limit)


@router.get("/world/sec/concept/{ident}/{tag}")
async def sec_concept(ident: str, tag: str, taxonomy: str = "us-gaap",
                      unit: str = "", limit: int = Query(20, ge=1, le=500)):
    """Chỉ tiêu XBRL theo thời gian: tag = Revenues / Assets / NetIncomeLoss / ..."""
    return await _call(_w().sec_concept, ident, tag, taxonomy, unit, limit)


@router.get("/world/sec/frames/{tag}/{period}")
async def sec_frames(tag: str, period: str, taxonomy: str = "us-gaap",
                     unit: str = "USD", limit: int = Query(0, ge=0, le=5000)):
    """So sánh một chỉ tiêu giữa MỌI công ty trong 1 kỳ. period = CY2024Q4I hoặc CY2024."""
    return await _call(_w().sec_frames, tag, period, taxonomy, unit, limit)


# -------------------------------------------------- chính sách & vĩ mô
@router.get("/policy/catalog")
async def policy_catalog():
    """Danh mục tên chỉ tiêu ngắn -> mã World Bank / IMF."""
    return _w().macro_catalog()


@router.get("/policy/macro")
async def policy_macro(indicator: str = Query("gdp_growth", description="xem /v1/policy/catalog"),
                       countries: str = Query("US;KR;JP;CN", description="ISO2 cách nhau ';'"),
                       mrv: int = Query(5, ge=1, le=60, description="số kỳ gần nhất")):
    """World Bank: GDP, lạm phát, lãi suất, nợ công, vốn hoá/GDP... theo quốc gia."""
    return await _call(_w().macro, indicator, countries, mrv)


@router.get("/policy/imf")
async def policy_imf(indicator: str = Query("gdp_growth"),
                     countries: str = Query("USA/KOR/JPN/CHN"),
                     periods: int = Query(8, ge=1, le=60)):
    """IMF WEO (có cả DỰ BÁO các năm tới) — khác World Bank chỉ có số thực hiện."""
    return await _call(_w().imf, indicator, countries, periods)


@router.get("/policy/us/treasury-rates")
async def policy_treasury_rates(limit: int = Query(20, ge=1, le=500)):
    """Lãi suất bình quân trái phiếu Kho bạc Mỹ theo loại kỳ hạn (FiscalData)."""
    return await _call(_w().treasury_rates, limit)


@router.get("/policy/us/debt")
async def policy_treasury_debt(limit: int = Query(20, ge=1, le=500)):
    """Nợ công Mỹ theo ngày (debt to the penny)."""
    return await _call(_w().treasury_debt, limit)


@router.get("/policy/us/fred/{series_id}")
async def policy_fred(series_id: str, limit: int = Query(30, ge=1, le=2000)):
    """Chuỗi FRED (DGS10, FEDFUNDS, CPIAUCSL...). Cần MDS_FRED_API_KEY, chưa có -> 503."""
    return await _call(_w().fred, series_id, limit)


@router.get("/policy/ecb")
async def policy_ecb(flow: str = Query("EXR", description="EXR (tỷ giá), FM (lãi suất)..."),
                     key: str = Query("D.USD.EUR.SP00.A", description="series key SDMX"),
                     last_n: int = Query(10, ge=1, le=2000)):
    return await _call(_w().ecb, flow, key, last_n)
