"""SEC EDGAR (Mỹ) — hồ sơ công bố + dữ liệu tài chính XBRL. Công khai, không key.

SEC YÊU CẦU User-Agent nhận dạng được kèm email, nếu không sẽ bị chặn/403 —
đặt qua MDS_SEC_USER_AGENT. Giới hạn 10 request/giây (tự giới hạn ở đây).
Đã kiểm chứng 2026-10-27: company_tickers.json, submissions, companyconcept, frames.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Optional

import requests

from ...config import settings
from . import UpstreamError, session

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
DATA = "https://data.sec.gov"

_lock = threading.Lock()
_last = 0.0
_MIN_GAP = 0.12  # ~8 req/s, dưới mức 10 req/s SEC cho phép

_sess: Optional[requests.Session] = None
_tickers: dict[str, dict] = {}


def _s() -> requests.Session:
    global _sess
    if not settings.sec_user_agent:
        raise UpstreamError(
            "Chưa cấu hình MDS_SEC_USER_AGENT — SEC bắt buộc User-Agent kèm email liên hệ "
            "thật. Thêm vào settings.env/.env: "
            "MDS_SEC_USER_AGENT=market-data-service/1.0 (email-cua-ban@domain.com)")
    if _sess is None:
        _sess = session(settings.sec_user_agent)
    return _sess


def _get(url: str) -> Any:
    global _last
    with _lock:  # throttle toàn cục: nhiều request song song vẫn không vượt rate-limit
        gap = time.time() - _last
        if gap < _MIN_GAP:
            time.sleep(_MIN_GAP - gap)
        _last = time.time()
    r = _s().get(url, timeout=_s().request_timeout)  # type: ignore[attr-defined]
    if r.status_code == 404:
        raise UpstreamError(f"SEC không có dữ liệu: {url.rsplit('/', 1)[-1]}")
    if r.status_code == 403:
        raise UpstreamError("SEC từ chối (403) — đặt MDS_SEC_USER_AGENT = 'tên (email)'")
    if r.status_code != 200:
        raise UpstreamError(f"SEC HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise UpstreamError("SEC trả dữ liệu không phải JSON") from e


def tickers() -> dict[str, dict]:
    """Map ticker -> {cik, title}. Tải 1 lần rồi giữ trong tiến trình (~10k mã, ít đổi)."""
    global _tickers
    if not _tickers:
        raw = _get(TICKERS_URL)
        _tickers = {v["ticker"].upper(): {"cik": f"{int(v['cik_str']):010d}",
                                          "title": v["title"]}
                    for v in (raw or {}).values() if v.get("ticker")}
    return _tickers


def resolve_cik(ident: str) -> str:
    """Nhận ticker (AAPL) hoặc CIK (320193 / CIK0000320193) -> CIK 10 chữ số."""
    key = (ident or "").strip().upper().replace("CIK", "")
    if key.isdigit():
        return f"{int(key):010d}"
    hit = tickers().get((ident or "").strip().upper())
    if not hit:
        raise UpstreamError(f"Không tìm thấy mã {ident} trong danh bạ SEC")
    return hit["cik"]


def submissions(ident: str, forms: str = "", limit: int = 20) -> dict:
    """Hồ sơ công bố gần nhất (10-K/10-Q/8-K...). forms = CSV, rỗng = mọi loại."""
    cik = resolve_cik(ident)
    data = _get(f"{DATA}/submissions/CIK{cik}.json")
    recent = (data.get("filings") or {}).get("recent") or {}
    keys = ("accessionNumber", "filingDate", "reportDate", "form",
            "primaryDocument", "primaryDocDescription")
    n = len(recent.get("accessionNumber") or [])
    want = {f.strip().upper() for f in forms.split(",") if f.strip()}
    rows = []
    for i in range(n):
        row = {k: (recent.get(k) or [None] * n)[i] for k in keys}
        if want and (row["form"] or "").upper() not in want:
            continue
        acc = (row["accessionNumber"] or "").replace("-", "")
        row["url"] = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/"
                      f"{row['primaryDocument']}" if acc and row["primaryDocument"] else None)
        rows.append(row)
        if limit and len(rows) >= limit:
            break
    return {"cik": cik, "name": data.get("name"), "ticker": (data.get("tickers") or [None])[0],
            "sic": data.get("sic"), "sic_description": data.get("sicDescription"),
            "exchange": (data.get("exchanges") or [None])[0],
            "fiscal_year_end": data.get("fiscalYearEnd"),
            "count": len(rows), "filings": rows, "source": "sec-edgar"}


def concept(ident: str, tag: str, taxonomy: str = "us-gaap", unit: str = "",
            limit: int = 20) -> dict:
    """Một chỉ tiêu XBRL theo thời gian (vd tag=Revenues, Assets, NetIncomeLoss)."""
    cik = resolve_cik(ident)
    data = _get(f"{DATA}/api/xbrl/companyconcept/CIK{cik}/{taxonomy}/{tag}.json")
    units: dict = data.get("units") or {}
    uom = unit or next(iter(units), "")
    rows = units.get(uom) or []
    rows = sorted(rows, key=lambda x: (x.get("end") or "", x.get("filed") or ""))
    return {"cik": cik, "taxonomy": taxonomy, "tag": tag, "label": data.get("label"),
            "unit": uom, "units_available": list(units),
            "count": len(rows[-limit:] if limit else rows),
            "data": rows[-limit:] if limit else rows, "source": "sec-edgar-xbrl"}


def frames(tag: str, period: str, taxonomy: str = "us-gaap", unit: str = "USD",
           limit: int = 0) -> dict:
    """So sánh CÙNG chỉ tiêu giữa mọi công ty trong 1 kỳ (period = CY2024Q4I / CY2024)."""
    data = _get(f"{DATA}/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json")
    rows = data.get("data") or []
    rows = sorted(rows, key=lambda x: x.get("val") or 0, reverse=True)
    return {"taxonomy": taxonomy, "tag": tag, "unit": unit, "period": period,
            "label": data.get("label"), "count": len(rows),
            "data": rows[:limit] if limit else rows, "source": "sec-edgar-xbrl"}
