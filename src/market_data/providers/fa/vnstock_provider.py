"""vnstock provider (nguồn phụ) — price + FA, dùng API mới `vnstock.api`.

QUAN TRỌNG: set guard chặn vnai TRƯỚC khi import vnstock, để vnai KHÔNG ghi đè
~/.claude/CLAUDE.md / AGENTS.md và tắt telemetry. Vì vậy module này tự set env ở
đầu file, trước khi import.

Chạy được trên vnstock gen4 (4.x, hết hạn 10/11/2026) và gen5 (5.x): cả hai giữ namespace
`vnstock.api.*`. Gen5 cấp Khách chỉ có giá + overview; BCTC/ratio cần `vnstock register`
(EntitlementError) -> FA VN dùng VNDirect finfo (vndirect_fa.py) làm nguồn BCTC chính khi TCBS ngưng.
"""
from __future__ import annotations

import os

# --- GUARD: phải đặt TRƯỚC khi import vnstock ---
os.environ.setdefault("VNSTOCK_DISABLE_GLOBAL_AGENT", "1")
os.environ.setdefault("VNSTOCK_DISABLE_AGENT_SETUP", "1")
os.environ.setdefault("VNSTOCK_TELEMETRY", "off")

import datetime as dt  # noqa: E402
import warnings  # noqa: E402
from typing import Any, List, Optional  # noqa: E402

from ...models import Bar  # noqa: E402

warnings.filterwarnings("ignore")

_SOURCE = os.getenv("MDS_VNSTOCK_SOURCE", "VCI")


def available() -> bool:
    try:
        import vnstock.api  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def version() -> str:
    """Bản vnstock đã cài (gen4 không có vnstock.__version__ nên đọc từ metadata gói)."""
    try:
        from importlib.metadata import version as _v
        return _v("vnstock")
    except Exception:  # noqa: BLE001
        return "?"


def _to_bars(df) -> List[Bar]:
    bars: List[Bar] = []
    for _, row in df.iterrows():
        t = row["time"]
        ts = int(t.timestamp()) if hasattr(t, "timestamp") else int(
            dt.datetime.fromisoformat(str(t)).timestamp())
        bars.append(Bar(
            time=ts,
            date=str(t)[:10],
            open=float(row["open"]), high=float(row["high"]),
            low=float(row["low"]), close=float(row["close"]),
            volume=int(row["volume"]),
        ))
    return bars


def price(symbol: str, days: int = 40, resolution: str = "1D") -> Optional[List[Bar]]:
    from vnstock.api.quote import Quote
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    q = Quote(symbol=symbol.upper(), source=_SOURCE)
    df = q.history(start=start.isoformat(), end=end.isoformat(), interval=resolution)
    if df is None or len(df) == 0:
        return None
    return _to_bars(df)


def fa(symbol: str, kind: str, period: str = "year") -> Any:
    """kind: overview | ratio | income | balance | cashflow. Trả list[dict] (best-effort)."""
    symbol = symbol.upper()
    if kind == "overview":
        from vnstock.api.company import Company
        c = Company(symbol=symbol, source=_SOURCE)
        df = c.overview()
    else:
        from vnstock.api.financial import Finance
        f = Finance(symbol=symbol, source=_SOURCE)
        fn = {"ratio": f.ratio, "income": f.income_statement,
              "balance": f.balance_sheet, "cashflow": f.cash_flow}[kind]
        df = fn(period=period, lang="en")
    if df is None:
        return []
    # DataFrame -> records; cột multi-index (ratio) sẽ được ép về chuỗi
    try:
        df = df.copy()
        df.columns = [".".join(map(str, c)) if isinstance(c, tuple) else str(c)
                      for c in df.columns]
        return df.to_dict(orient="records")
    except Exception:  # noqa: BLE001
        return df.to_dict(orient="records")


_MACRO = {   # chỉ tiêu -> nhóm của vnstock gen5 (Macro().currency() / Macro().economy()); cần cấp tài khoản, Khách bị chặn
    **{k: "currency" for k in ("policy_rate", "interbank_rate", "deposit_rate", "interest_rate", "exchange_rate", "omo")},
    **{k: "economy" for k in ("cpi", "credit", "money_supply", "gdp", "import_export", "fdi", "state_budget",
                              "total_investment", "industry_prod", "retail", "population_labor")},
}


def macro_catalog() -> dict:
    return dict(_MACRO)


def macro(indicator: str) -> dict:
    """Vĩ mô Việt Nam (gen5, nguồn [ASEAN]): trả records nguyên trạng của nguồn (chưa chuẩn hoá cột)."""
    if indicator not in _MACRO:
        raise ValueError(f"indicator không hợp lệ: {indicator!r}. Hợp lệ: {', '.join(sorted(_MACRO))}")
    from vnstock import Macro
    df = getattr(getattr(Macro(), _MACRO[indicator])(), indicator)()
    if df is None or len(df) == 0:
        return {"columns": [], "count": 0, "data": []}
    df = df.copy()
    if getattr(df.index, "name", None):                    # chỉ mục có tên (thường là ngày/kỳ) -> thành cột
        df = df.reset_index()
    df.columns = [".".join(map(str, c)) if isinstance(c, tuple) else str(c) for c in df.columns]
    df = df.astype(object).where(df.notna(), None)         # NaN -> null (JSON không có NaN)
    recs = df.to_dict(orient="records")
    return {"columns": list(df.columns), "count": len(recs), "data": recs}


# --- Provider EOD tương thích registry (để dùng như nguồn giá dự phòng) ---
class VNStockEODProvider:
    name = "vnstock"
    capabilities = frozenset({"eod"})

    def fetch(self, session, symbol: str, frm: int, to: int,
              resolution: str) -> Optional[List[Bar]]:
        days = max(1, (to - frm) // 86400 + 1)
        try:
            return price(symbol, days=days, resolution="1D")
        except Exception:  # noqa: BLE001
            return None
