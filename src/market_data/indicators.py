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


def stochastic(bars: Sequence[Bar], k_period: int = 14, d_period: int = 3):
    """Stochastic %K (nhanh) và %D = SMA(%K, d). Trả (%K, %D)."""
    if len(bars) < k_period + d_period - 1:
        return None, None
    ks: List[float] = []
    for i in range(k_period - 1, len(bars)):
        window = bars[i - k_period + 1:i + 1]
        hh = max(b.high for b in window)
        ll = min(b.low for b in window)
        rng = hh - ll
        ks.append(100.0 * (bars[i].close - ll) / rng if rng else 50.0)
    if len(ks) < d_period:
        return (ks[-1] if ks else None), None
    return ks[-1], sum(ks[-d_period:]) / d_period


def _wilder(vals: Sequence[float], period: int) -> List[float]:
    """Làm mượt Wilder (dùng cho ADX): tổng đầu tiên rồi trượt."""
    if len(vals) < period:
        return []
    sm = [sum(vals[:period])]
    for i in range(period, len(vals)):
        sm.append(sm[-1] - sm[-1] / period + vals[i])
    return sm


def adx(bars: Sequence[Bar], period: int = 14) -> Optional[float]:
    """Average Directional Index (Wilder)."""
    if len(bars) < 2 * period:
        return None
    trs: List[float] = []
    plus_dm: List[float] = []
    minus_dm: List[float] = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i].high, bars[i].low, bars[i - 1].close
        ph, pl = bars[i - 1].high, bars[i - 1].low
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        plus_dm.append(up if (up > dn and up > 0) else 0.0)
        minus_dm.append(dn if (dn > up and dn > 0) else 0.0)
    str_ = _wilder(trs, period)
    sp = _wilder(plus_dm, period)
    sm = _wilder(minus_dm, period)
    if not str_:
        return None
    dxs: List[float] = []
    for i in range(len(str_)):
        tr = str_[i]
        if tr == 0:
            dxs.append(0.0)
            continue
        pdi = 100.0 * sp[i] / tr
        mdi = 100.0 * sm[i] / tr
        denom = pdi + mdi
        dxs.append(100.0 * abs(pdi - mdi) / denom if denom else 0.0)
    if len(dxs) < period:
        return sum(dxs) / len(dxs) if dxs else None
    adx_val = sum(dxs[:period]) / period
    for i in range(period, len(dxs)):
        adx_val = (adx_val * (period - 1) + dxs[i]) / period
    return adx_val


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
        adx14=_r(adx(bars, 14)),
        stoch_k=_r(_stoch_k(bars)), stoch_d=_r(_stoch_d(bars)),
        vol_avg20=_r(sum(vols[-20:]) / 20) if len(vols) >= 20 else None,
    )


def _stoch_k(bars):
    return stochastic(bars)[0]


def _stoch_d(bars):
    return stochastic(bars)[1]


def _r(x: Optional[float], nd: int = 4) -> Optional[float]:
    return round(x, nd) if x is not None else None
