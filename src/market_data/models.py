"""Domain models shared across the service."""
from __future__ import annotations

import datetime as dt
from typing import List, Optional

from pydantic import BaseModel, Field


class Bar(BaseModel):
    """A single OHLCV bar."""
    time: int = Field(..., description="Unix timestamp (UTC, start of session)")
    date: str = Field(..., description="Trading date, YYYY-MM-DD")
    open: float
    high: float
    low: float
    close: float
    volume: int

    @classmethod
    def from_udf(cls, ts: int, o: float, h: float, l: float, c: float, v) -> "Bar":
        return cls(
            time=int(ts),
            date=dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime("%Y-%m-%d"),
            open=float(o), high=float(h), low=float(l), close=float(c),
            volume=int(float(v)) if v is not None else 0,
        )


class OHLCVResponse(BaseModel):
    symbol: str
    resolution: str
    source: str
    count: int
    bars: List[Bar]


class IndicatorSnapshot(BaseModel):
    """Latest technical indicator values — consumed by the technical-agent."""
    symbol: str
    source: str
    asof: str
    close: float
    change_pct: Optional[float] = None
    sma20: Optional[float] = None
    sma50: Optional[float] = None
    sma200: Optional[float] = None
    ema12: Optional[float] = None
    ema26: Optional[float] = None
    rsi14: Optional[float] = None
    macd: Optional[float] = None
    macd_signal: Optional[float] = None
    macd_hist: Optional[float] = None
    bb_mid: Optional[float] = None
    bb_upper: Optional[float] = None
    bb_lower: Optional[float] = None
    atr14: Optional[float] = None
    vol_avg20: Optional[float] = None
