"""Export OHLCV to AmiBroker ASCII import format (CSV + .format definition)."""
from __future__ import annotations

import csv
import os
from typing import Dict, List, Optional, Tuple

from ..models import Bar

FORMAT_DEF = (
    "$FORMAT Ticker,Date_YMD,Open,High,Low,Close,Volume\n"
    "$SKIPLINES 1\n"
    "$SEPARATOR ,\n"
    "$CONT 1\n"
    "$GROUP 255\n"
    "$AUTOADD 1\n"
    "$OVERWRITE 1\n"
    "$NOQUOTES 1\n"
    "$DEBUG 1\n"
)


def _px(x: float, multiplier: float) -> str:
    y = x * multiplier
    return f"{y:.0f}" if multiplier >= 1000 else f"{y:.2f}"


def bars_to_rows(symbol: str, bars: List[Bar], multiplier: float) -> List[List[str]]:
    rows = []
    for b in bars:
        rows.append([
            symbol, b.date.replace("-", ""),
            _px(b.open, multiplier), _px(b.high, multiplier),
            _px(b.low, multiplier), _px(b.close, multiplier), str(b.volume),
        ])
    return rows


def write_csv(path: str, data: Dict[str, Tuple[Optional[List[Bar]], str]],
              multiplier: float) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    all_rows: List[List[str]] = []
    for symbol, (bars, _src) in data.items():
        if bars:
            all_rows.extend(bars_to_rows(symbol, bars, multiplier))
    all_rows.sort(key=lambda r: (r[0], r[1]))
    with open(path, "w", newline="", encoding="ascii") as f:
        w = csv.writer(f)
        w.writerow(["Ticker", "Date", "Open", "High", "Low", "Close", "Volume"])
        w.writerows(all_rows)
    return len(all_rows)


def write_format(path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="ascii") as f:
        f.write(FORMAT_DEF)
