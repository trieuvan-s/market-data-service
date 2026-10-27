"""Yahoo Finance chart v8 — giá OHLCV + snapshot cho thị trường thế giới.

Vì sao chỉ dùng endpoint `chart`: đã test thật 2026-10-27 — `v7/finance/quote` trả
401 Unauthorized và `v1/finance/search` trả rỗng (Yahoo khoá hai endpoint đó cho
client không cookie). `chart` vẫn mở và đã trả đúng cho AAPL, 005930.KS (Hàn),
7203.T (Nhật), 600519.SS (Trung), ^GSPC/^KS11/^N225/000001.SS và USDJPY=X.
Snapshot (`quote()`) vì thế được suy ra từ `chart.meta` + nến cuối, không gọi /quote.
"""
from __future__ import annotations

from typing import Any, List, Optional

import requests

from ...models import Bar
from . import UpstreamError, session

BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"

# interval Yahoo hỗ trợ; "D/W/M" là cách gọi của service này -> map sang Yahoo.
_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h",
              "1d", "5d", "1wk", "1mo", "3mo"}
_ALIASES = {"D": "1d", "1D": "1d", "W": "1wk", "M": "1mo",
            "1": "1m", "5": "5m", "15": "15m", "30": "30m", "60": "60m"}


def interval(resolution: str) -> str:
    r = (resolution or "1d").strip()
    r = _ALIASES.get(r.upper(), r.lower())
    if r not in _INTERVALS:
        raise ValueError(f"interval không hợp lệ: {resolution} (dùng {sorted(_INTERVALS)})")
    return r


def _range_for(days: int, itv: str) -> str:
    """Giới hạn range theo interval — đã thử thật 2026-10-27 trên AAPL:
    1m chỉ ăn tới range=5d; 5m/15m/30m tới 1mo; 60m/1h thì 2y vẫn trả đủ nến.
    Xin quá hạn mức Yahoo trả rỗng, nên cắt ngay ở đây."""
    if itv == "1m":
        days = min(days, 5)
    elif itv in ("1h", "60m", "90m"):
        days = min(days, 730)
    elif itv.endswith("m"):
        days = min(days, 31)
    for limit, rng in ((1, "1d"), (5, "5d"), (31, "1mo"), (93, "3mo"), (186, "6mo"),
                       (366, "1y"), (731, "2y"), (1830, "5y"), (3660, "10y")):
        if days <= limit:
            return rng
    return "max"


def _fetch(sess: requests.Session, symbol: str, rng: str, itv: str) -> dict:
    url = f"{BASE}{requests.utils.quote(symbol, safe='^=.-')}"
    r = sess.get(url, params={"range": rng, "interval": itv, "includePrePost": "false"},
                 timeout=sess.request_timeout)  # type: ignore[attr-defined]
    if r.status_code == 404:
        raise UpstreamError(f"Yahoo không có mã {symbol}")
    if r.status_code != 200:
        raise UpstreamError(f"Yahoo HTTP {r.status_code} cho {symbol}")
    try:
        payload = r.json()
    except ValueError as e:
        raise UpstreamError(f"Yahoo trả dữ liệu không phải JSON cho {symbol}") from e
    chart = (payload or {}).get("chart") or {}
    if chart.get("error"):
        raise UpstreamError(f"Yahoo: {chart['error'].get('description') or chart['error']}")
    result = chart.get("result") or []
    if not result:
        raise UpstreamError(f"Yahoo không có dữ liệu cho {symbol}")
    return result[0]


def _bars(result: dict) -> List[Bar]:
    ts = result.get("timestamp") or []
    q = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    o, h, l, c, v = (q.get(k) or [] for k in ("open", "high", "low", "close", "volume"))
    out: List[Bar] = []
    for i, t in enumerate(ts):
        try:
            # Nến đang hình thành có thể null ở mọi cột -> bỏ qua, không bịa số.
            if c[i] is None or o[i] is None or h[i] is None or l[i] is None:
                continue
            out.append(Bar.from_udf(t, o[i], h[i], l[i], c[i],
                                    v[i] if i < len(v) and v[i] is not None else 0))
        except (IndexError, TypeError, ValueError):
            continue
    return out


def ohlcv(symbol: str, days: int = 120, resolution: str = "1d",
          sess: Optional[requests.Session] = None) -> tuple[List[Bar], dict]:
    """Trả (bars, meta). meta là `chart.meta` của Yahoo (currency, exchange, tz...)."""
    itv = interval(resolution)
    s = sess or session()
    res = _fetch(s, symbol.strip(), _range_for(days, itv), itv)
    bars = _bars(res)
    if not bars:
        raise UpstreamError(f"Yahoo không có nến cho {symbol} (interval={itv})")
    return bars[-days:] if itv in ("1d", "5d") else bars, res.get("meta") or {}


def quote(symbol: str, sess: Optional[requests.Session] = None) -> dict[str, Any]:
    """Snapshot suy ra từ chart.meta + nến ngày gần nhất (không gọi /v7/quote đã khoá)."""
    bars, meta = ohlcv(symbol, days=5, resolution="1d", sess=sess)
    last = bars[-1]
    # previous_close lấy từ NẾN TRƯỚC, không lấy meta.chartPreviousClose: giá trị meta đó
    # là close trước mốc `range` nên đổi theo range đã xin (thử thật: cùng mã trả 218000
    # với range 5d rồi 211500 với range khác) -> change_pct sẽ không nhất quán.
    prev = (bars[-2].close if len(bars) > 1 else None) or meta.get("chartPreviousClose")
    price = meta.get("regularMarketPrice") or last.close
    change_pct = round((price - prev) / prev * 100, 4) if prev else None

    def _m(key: str, fallback):
        """Ngoài phiên Yahoo trả 0 ở regularMarketDayHigh/Low/Volume -> lấy từ nến cuối."""
        v = meta.get(key)
        return fallback if v in (None, 0) else v
    return {
        "symbol": meta.get("symbol", symbol.upper()),
        "name": meta.get("longName") or meta.get("shortName"),
        "type": meta.get("instrumentType"),
        "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
        "currency": meta.get("currency"),
        "timezone": meta.get("exchangeTimezoneName"),
        "price": price,
        "previous_close": prev,
        "change_pct": change_pct,
        "day_high": _m("regularMarketDayHigh", last.high),
        "day_low": _m("regularMarketDayLow", last.low),
        "volume": _m("regularMarketVolume", last.volume),
        # Ngoài phiên Yahoo trả 0 ở các field 52 tuần -> trả null, vì 0 bị hiểu là
        # "đáy 52 tuần = 0" thì sai hoàn toàn khi agent so sánh giá với đáy.
        "fifty_two_week_high": _m("fiftyTwoWeekHigh", None),
        "fifty_two_week_low": _m("fiftyTwoWeekLow", None),
        "market_state": meta.get("marketState"),
        "asof": last.date,
        "asof_time": meta.get("regularMarketTime"),
        "source": "yahoo",
    }
