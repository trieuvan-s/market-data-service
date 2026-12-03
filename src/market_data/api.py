"""FastAPI application — HTTP interface for AmiBroker feed and technical-agent."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import time

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from . import indicators as ind
from .config import settings
from .envelope import stamp
from .exporters.amibroker import FORMAT_DEF, bars_to_rows
from .fa_service import get_fa_service
from .health_service import get_health_service
from .market_service import BadScope, get_market_service
from .models import OHLCVResponse
from .providers.fa.tcbs_mcp import NotAuthenticated, TCBSToolError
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
    except TCBSToolError as e:
        # TCBS dùng 400 cho mã/tham số nó không nhận -> công ước MDS: 404 = không có dữ liệu (đừng retry).
        if e.status == 400:
            raise HTTPException(status_code=404, detail=(
                "TCBS không có dữ liệu cho yêu cầu này (thường là mã không tồn tại/không niêm yết ở "
                f"nguồn, hoặc tham số nguồn không nhận): {e}"))
        raise HTTPException(status_code=502, detail=f"nguồn TCBS trả lỗi: {e}")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        # Bridge MCP của TCBS gói lỗi kết nối trong ExceptionGroup (vd Cloudflare chặn) — trả 503
        # có nghĩa thay vì 502 "unhandled errors in a TaskGroup". Nhận diện qua thuộc tính
        # `.exceptions` thay vì `except ExceptionGroup`: ExceptionGroup chỉ là builtin từ
        # Python 3.11, trên 3.10 (vẫn hỗ trợ) nó NameError ngay khi except được xét, còn
        # anyio ở đó dùng backport `exceptiongroup` — cách này đúng cho cả hai.
        group = getattr(e, "exceptions", None)
        if group:
            leaf = group[0]
            raise HTTPException(status_code=503, detail=(
                "nguồn TCBS không kết nối được (đang bị chặn/nâng cấp) và endpoint này không có "
                f"nguồn dự phòng: {type(leaf).__name__}: {str(leaf)[:160]}"))
        if type(e).__name__ == "FinfoError" and "không có" in str(e):
            raise HTTPException(status_code=404, detail=str(e))       # công ước: 404 = không có dữ liệu
        if type(e).__name__ == "EntitlementError":
            # vnstock 5 cấp Khách không có BCTC/ratio: thiếu quyền, không phải lỗi nguồn -> 503, không retry
            raise HTTPException(status_code=503, detail=(
                "vnstock cần đăng nhập khoá cấp Cộng đồng (chạy `vnstock register` trong terminal) mới có "
                f"chức năng này (BCTC/ratio/vĩ mô VN); BCTC không cần khoá có ở ?source=vndirect. Chi tiết: {str(e)[:200]}"))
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
                       refresh: bool = Query(False, description="1 = kiểm tra lại ngay"),
                       require: str = Query("", description="CSV nhóm consumer cần (vd eod_vn,fa_vn); rỗng = mặc định")):
    """READINESS — đủ nguồn để phục vụ chưa? Dùng cho load balancer / orchestrator.
    Trả **503** khi một nhóm nguồn bắt buộc không còn nguồn nào sống. `?require=eod_vn,fa_vn`: consumer tự khai
    nhóm mình cần — `ready` khi ấy chỉ xét các nhóm đó (`ready_all` vẫn là trạng thái mặc định)."""
    h = get_health_service()
    if refresh or h.state.checked_at is None:
        await h.check(only_required=True)
    snap = h.snapshot(verbose=False)
    if require.strip():
        groups = [g.strip() for g in require.split(",") if g.strip()]
        try:
            ok, missing = h.ready_for(groups)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        snap["ready_all"] = snap["ready"]
        snap["ready"] = ok
        snap["require"] = {"groups": groups, "not_ready": missing or None}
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
async def fa_overview(symbol: str, source: str = "", schema: str = "v1"):
    return await _fa(get_fa_service().overview(symbol, source, schema))


@app.get("/v1/fa/ratios/{symbol}")
async def fa_ratios(symbol: str, period: str = "year", from_year: int = 0, source: str = "",
                    schema: str = "v1"):
    return await _fa(get_fa_service().ratios(symbol, period, from_year or None, source, schema))


@app.get("/v1/fa/income/{symbol}")
async def fa_income(symbol: str, period: str = "year", from_year: int = 0, source: str = "",
                    schema: str = "v1"):
    return await _fa(get_fa_service().income(symbol, period, from_year or None, source, schema))


@app.get("/v1/fa/balance/{symbol}")
async def fa_balance(symbol: str, period: str = "year", from_year: int = 0, source: str = "",
                     schema: str = "v1"):
    return await _fa(get_fa_service().balance(symbol, period, from_year or None, source, schema))


@app.get("/v1/fa/cashflow/{symbol}")
async def fa_cashflow(symbol: str, period: str = "year", from_year: int = 0, source: str = "",
                      schema: str = "v1"):
    return await _fa(get_fa_service().cashflow(symbol, period, from_year or None, source, schema))


@app.get("/v1/fa/screen")
async def fa_screen(sector: str = Query(..., description="mã ICB (vd 8300 = Ngân hàng; xem /v1/sector/list)"),
                    metrics: str = Query("roe,pe,pb,net_margin,debt_to_equity",
                                         description="CSV: roe,roa,gross_margin,net_margin,debt_to_equity(debt_equity),"
                                                     "liabilities_to_equity,pe,pb,ps,bvps,dividend_yield,eps,revenue,"
                                                     "net_income_parent,total_operating_income,total_assets,total_equity"),
                    period: str = "year", from_year: int = 0,
                    sort: str = Query("", description="metric để sắp xếp (null luôn cuối)"),
                    order: str = "desc", limit: int = Query(0, ge=0)):
    """FA cả ngành trong MỘT lần gọi (VNDirect, không cần khoá). Kèm stats (n/min/median/max) để so cùng ngành."""
    return await _fa(get_fa_service().screen(sector, metrics, period, from_year or None, sort, order, limit))


@app.get("/v1/reference/{symbol}/industry")
async def reference_industry(symbol: str, peers_level: int = Query(2, ge=1, le=4,
                                                                    description="cấp ICB dùng để lấy mã cùng ngành")):
    """Mã ICB L1-L4 + tên ngành + danh sách mã cùng ngành (chỉ cổ phiếu đang niêm yết) + sàn niêm yết."""
    return await _fa(get_fa_service().industry(symbol, peers_level))


@app.get("/v1/fa/dividends/{symbol}")
async def fa_dividends(symbol: str, years: int = Query(10, ge=1, le=30),
                       source: str = Query("", description="để trống = VNDirect; tcbs = nguồn thứ 2 để đối chiếu"),
                       size: int = Query(50, ge=1, le=1000)):
    """Cổ tức tiền mặt / cổ phiếu / thưởng theo sự kiện + tổng theo năm (VNDirect). DPS gốc, chưa điều chỉnh.

    `?source=tcbs` trả lịch sử chi trả của TCBS (chỉ % trên mệnh giá) để đối chiếu — shape KHÁC.
    """
    svc = get_fa_service()
    if source == "tcbs":
        return await _fa(svc.dividends_tcbs(symbol, size))
    if source and source != "vndirect":
        raise HTTPException(status_code=400, detail="source chỉ nhận rỗng | vndirect | tcbs")
    return await _fa(svc.dividends(symbol, years))


@app.get("/v1/vn/macro")
async def vn_macro_catalog():
    """Danh mục chỉ tiêu vĩ mô Việt Nam (vnstock gen5). Cần tài khoản vnstock: cấp Khách trả 503."""
    from .providers.fa import vnstock_provider as vns
    return {"_source": "vnstock", "indicators": vns.macro_catalog(),
            "note": "Cần khoá vnstock cấp Cộng đồng trở lên (Own chạy `vnstock register`); cấp Khách -> 503."}


@app.get("/v1/vn/macro/{indicator}")
async def vn_macro(indicator: str):
    """Vĩ mô Việt Nam theo tháng/ngày (lãi suất, CPI, tín dụng, tỷ giá...) — passthrough vnstock gen5, cột theo nguồn."""
    return await _fa(get_fa_service().vn_macro(indicator))


MAX_BATCH = 30


async def _batch(kind: str, symbols: str, period: str, from_year: int, source: str, schema: str):
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))
    if not 1 <= len(syms) <= MAX_BATCH:
        raise HTTPException(status_code=400, detail=f"symbols phải có 1..{MAX_BATCH} mã (CSV)")
    sem = asyncio.Semaphore(4)                       # không dồn dập nguồn ngoài

    async def one(sym: str):
        async with sem:
            try:
                return sym, await _fa(getattr(get_fa_service(), kind)(sym, period, from_year or None, source, schema)), None
            except HTTPException as e:
                return sym, None, {"status": e.status_code, "detail": e.detail}
    res = await asyncio.gather(*[one(s) for s in syms])
    data = {s: d for s, d, e in res if e is None}
    errors = {s: e for s, d, e in res if e is not None}
    return {"requested": len(syms), "count": len(data), "schema": schema, "data": data, "errors": errors or None}


@app.get("/v1/fa/ratios")
async def fa_ratios_batch(symbols: str = Query(..., description=f"CSV tối đa {MAX_BATCH} mã"),
                          period: str = "year", from_year: int = 0, source: str = "", schema: str = "v1"):
    return await _batch("ratios", symbols, period, from_year, source, schema)


@app.get("/v1/fa/income")
async def fa_income_batch(symbols: str = Query(..., description=f"CSV tối đa {MAX_BATCH} mã"),
                          period: str = "year", from_year: int = 0, source: str = "", schema: str = "v1"):
    return await _batch("income", symbols, period, from_year, source, schema)


@app.get("/v1/fa/balance")
async def fa_balance_batch(symbols: str = Query(..., description=f"CSV tối đa {MAX_BATCH} mã"),
                           period: str = "year", from_year: int = 0, source: str = "", schema: str = "v1"):
    return await _batch("balance", symbols, period, from_year, source, schema)


@app.get("/v1/fa/cashflow")
async def fa_cashflow_batch(symbols: str = Query(..., description=f"CSV tối đa {MAX_BATCH} mã"),
                            period: str = "year", from_year: int = 0, source: str = "", schema: str = "v1"):
    return await _batch("cashflow", symbols, period, from_year, source, schema)


@app.get("/v1/fa/rating/{symbol}")
async def fa_rating(symbol: str, ftype: str = "TICKER"):
    return await _fa(get_fa_service().rating(symbol, ftype))


# ---- P1-D + P2 mở rộng (2026-11-13): nguồn TCBS, không có dự phòng -> TCBS lỗi là 503 ----
@app.get("/v1/fa/specialized/{symbol}")
async def fa_specialized(symbol: str, period: str = "year", from_year: int = 0):
    """Chỉ tiêu CHUYÊN NGÀNH theo loại hình. Ngân hàng: NIM, NPL, bao phủ dự phòng, CIR, LDR, tăng trưởng
    tín dụng... CAR/CASA và chỉ tiêu CK/bảo hiểm: null + lý do (TCBS không cấp)."""
    return await _fa(get_fa_service().specialized(symbol, period, from_year or None))


@app.get("/v1/fa/governance/{symbol}")
async def fa_governance(symbol: str):
    """Ban lãnh đạo (kèm % sở hữu), cổ đông lớn, công ty con, đơn vị kiểm toán, số cổ phiếu đã phát hành."""
    return await _fa(get_fa_service().governance(symbol))


@app.get("/v1/fa/insider-dealing/{symbol}")
async def fa_insider(symbol: str, size: int = Query(50, ge=1, le=1000)):
    """Giao dịch nội bộ / người liên quan (ngày công bố, khối lượng, giá, thay đổi tỷ lệ sở hữu)."""
    return await _fa(get_fa_service().insider_dealing(symbol, size))


@app.get("/v1/fa/events/detail/{item_id}")
async def fa_event_detail(item_id: int):
    """Nội dung đầy đủ của một sự kiện (HTML thô từ nguồn)."""
    return await _fa(get_fa_service().detail("event", item_id))


@app.get("/v1/fa/events/{symbol}")
async def fa_events(symbol: str, size: int = Query(30, ge=1, le=1000)):
    """Sự kiện doanh nghiệp: cổ tức, phát hành, niêm yết bổ sung, BCTC... kèm ngày chốt quyền/GDKHQ."""
    return await _fa(get_fa_service().events(symbol, size))


@app.get("/v1/news/detail/{item_id}")
async def news_detail(item_id: int):
    """Nội dung đầy đủ của một tin (HTML thô từ nguồn)."""
    return await _fa(get_fa_service().detail("news", item_id))


@app.get("/v1/news/{symbol}")
async def news_list(symbol: str, size: int = Query(30, ge=1, le=1000)):
    """Tin công bố thông tin theo mã (TCBS tổng hợp từ HOSE/HNX/UPCOM), kèm giá và RSI lúc công bố."""
    return await _fa(get_fa_service().news(symbol, size))


@app.get("/v1/fa/projection/{symbol}")
async def fa_projection(symbol: str):
    """SỐ DỰ PHÓNG của TCBS cho các năm tới (`is_forecast: true`, `asof: null`) — phải trích dẫn là dự phóng."""
    return await _fa(get_fa_service().projection(symbol))


@app.get("/v1/fa/recommendations/{symbol}")
async def fa_recommendations(symbol: str, size: int = Query(20, ge=1, le=1000),
                             time_range: str = Query("A", description="1M|3M|6M|1Y|A")):
    """Khuyến nghị của các CTCK do TCBS tổng hợp (giá mục tiêu, luận điểm). Là ý kiến của NGUỒN."""
    return await _fa(get_fa_service().recommendations(symbol, size, time_range))


@app.get("/v1/fa/peers/{symbol}")
async def fa_peers(symbol: str):
    """Mã cùng ngành theo TCBS + mã nhà đầu tư thường xem cùng, kèm vốn hoá, PE, PB, ROE, beta, tương quan."""
    return await _fa(get_fa_service().peers(symbol))


@app.get("/v1/fa/price-range/{symbol}")
async def fa_price_range(symbol: str):
    """Đỉnh/đáy 12 tháng và khoảng cách tới giá hiện tại (giá tính bằng ĐỒNG)."""
    return await _fa(get_fa_service().price_range(symbol))


@app.get("/v1/fa/company/{symbol}")
async def fa_company(symbol: str):
    """Mô tả doanh nghiệp của TCBS: lịch sử, triển vọng, rủi ro, chiến lược (HTML thô)."""
    return await _fa(get_fa_service().company(symbol))


@app.get("/v1/fa/asset-structure/{symbol}")
async def fa_asset_structure(symbol: str, period: str = "year"):
    """Cơ cấu tài sản / nguồn vốn theo kỳ (tỷ VND). topAsset dùng mã nội bộ TCBS, không phải tên khoản mục."""
    return await _fa(get_fa_service().asset_structure(symbol, period))


@app.get("/v1/fa/cashflow-analyze/{symbol}")
async def fa_cashflow_analyze(symbol: str, period: str = "year"):
    """Phân tích dòng tiền của TCBS: vốn lưu động, biến động nợ, capex, cổ tức, EBITDA (tỷ VND)."""
    return await _fa(get_fa_service().cashflow_analyze(symbol, period))


@app.get("/v1/rs-rating/{symbol}")
async def rs_rating(symbol: str, days: int = Query(60, ge=1, le=250)):
    """RS rating 0-100 của TCBS theo ngày (3D/1M/3M/1Y/tổng) — xếp hạng sức mạnh tương đối với thị trường."""
    return await _fa(get_fa_service().rs_rating(symbol, days))


@app.get("/v1/gauge/{symbol}")
async def gauge(symbol: str, period: str = Query("D", description="1m|5m|15m|30m|1h|D|W")):
    """Tín hiệu kỹ thuật tổng hợp của TCBS (12 chỉ báo + 12 đường MA) — tín hiệu của NGUỒN, không phải MDS."""
    return await _fa(get_fa_service().gauge(symbol, period))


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


@app.get("/v1/market/flow/{symbol}")
async def market_flow_symbol(symbol: str, days: int = Query(30, ge=1, le=400)):
    """Mua/bán/ròng của khối ngoại THEO MÃ, theo ngày (khối lượng, TCBS). Tự doanh/thoả thuận: null + lý do."""
    return await _fa(get_fa_service().flow_symbol(symbol, days))


@app.get("/v1/market/investor-classify")
async def market_investor_classify(exchange: str = "HOSE", industry: str = "ALL",
                                   days: int = Query(30, ge=1, le=400)):
    """Giá trị mua/bán theo nhóm nhà đầu tư (cá nhân, tổ chức trong nước, ngoại+tự doanh) theo sàn HOẶC ngành.

    TCBS chỉ nhận một trong hai: exchange cụ thể + industry=ALL, hoặc exchange=ALL + industry là mã ICB L2.
    """
    return await _fa(get_fa_service().investor_classify(exchange, industry, days))


@app.get("/v1/sector/{code}/fa/{kind}")
async def sector_fa(code: str, kind: str, period: str = "year", from_year: int = 0):
    """BCTC/ratio GỘP toàn ngành theo mã ICB L2 (kind: income|balance|cashflow|ratios) — chuẩn so sánh ngành."""
    return await _fa(get_fa_service().industry_fa(code, kind, period, from_year or None))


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
    syms: list[str] = ([s.strip().upper() for s in symbols.split(",") if s.strip()]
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
