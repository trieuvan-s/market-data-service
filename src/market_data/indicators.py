"""Pure-Python technical indicators (no numpy/pandas dependency).

Feeds the technical-agent. All functions take a list of closes (or bars) and
return either a full series or the latest scalar.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from .models import Bar, IndicatorSnapshot


def sma(values: Sequence[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def ema_series(values: Sequence[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def ema(values: Sequence[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    return ema_series(values, period)[-1]


def rsi(closes: Sequence[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        gains += max(diff, 0.0)
        losses += max(-diff, 0.0)
    avg_gain, avg_loss = gains / period, losses / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(diff, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-diff, 0.0)) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9):
    if len(closes) < slow + signal:
        return None, None, None
    ema_fast = ema_series(closes, fast)
    ema_slow = ema_series(closes, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema_series(macd_line, signal)
    m, s = macd_line[-1], signal_line[-1]
    return m, s, m - s


def bollinger(closes: Sequence[float], period: int = 20, mult: float = 2.0):
    if len(closes) < period:
        return None, None, None
    window = closes[-period:]
    mid = sum(window) / period
    var = sum((x - mid) ** 2 for x in window) / period
    sd = var ** 0.5
    return mid, mid + mult * sd, mid - mult * sd


def atr(bars: Sequence[Bar], period: int = 14) -> Optional[float]:
    if len(bars) < period + 1:
        return None
    trs: List[float] = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i].high, bars[i].low, bars[i - 1].close
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr_val = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr_val = (atr_val * (period - 1) + tr) / period
    return atr_val


def snapshot(symbol: str, source: str, bars: Sequence[Bar]) -> IndicatorSnapshot:
    """Compute the latest indicator values from a bar series."""
    closes = [b.close for b in bars]
    vols = [b.volume for b in bars]
    m, sig, hist = macd(closes)
    mid, up, low = bollinger(closes)
    change = None
    if len(closes) >= 2 and closes[-2]:
        change = round((closes[-1] - closes[-2]) / closes[-2] * 100, 2)
    return IndicatorSnapshot(
        symbol=symbol,
        source=source,
        asof=bars[-1].date if bars else "",
        close=closes[-1] if closes else 0.0,
        change_pct=change,
        ma10=_r(sma(closes, 10)), ma20=_r(sma(closes, 20)), ma50=_r(sma(closes, 50)),
        ma100=_r(sma(closes, 100)), ma200=_r(sma(closes, 200)),
        ema10=_r(ema(closes, 10)), ema20=_r(ema(closes, 20)), ema50=_r(ema(closes, 50)),
        ema100=_r(ema(closes, 100)), ema200=_r(ema(closes, 200)),
        rsi14=_r(rsi(closes, 14)),
        macd=_r(m), macd_signal=_r(sig), macd_hist=_r(hist),
        bb_mid=_r(mid), bb_upper=_r(up), bb_lower=_r(low),
        atr14=_r(atr(bars, 14)),
        vol_avg20=_r(sum(vols[-20:]) / 20) if len(vols) >= 20 else None,
    )


def _r(x: Optional[float], nd: int = 4) -> Optional[float]:
    return round(x, nd) if x is not None else None
