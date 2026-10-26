"""Nguồn dữ liệu THẾ GIỚI (Mỹ / Hàn / Nhật / Trung) — đều công khai, không cần key.

Đã kiểm chứng chạy thật (2026-10-27):
  yahoo.py  — Yahoo chart v8: OHLCV + snapshot cho cổ phiếu/chỉ số/FX ở mọi sàn.
              (v7 `/finance/quote` và v1 `/finance/search` đã bị Yahoo khoá -> KHÔNG dùng.)
  sec.py    — SEC EDGAR: company_tickers, submissions, XBRL companyconcept/frames.
              Bắt buộc User-Agent có email (SEC chặn UA trình duyệt giả).
  macro.py  — World Bank, IMF DataMapper, US Treasury FiscalData, ECB SDMX, CoinGecko,
              FRED (chỉ bật nếu có MDS_FRED_API_KEY).

Nguồn ĐÃ THỬ VÀ LOẠI: stooq.com, data.nasdaq.com (cả hai chặn bot bằng JS challenge).
"""
from __future__ import annotations

import requests

from ...config import settings


def session(user_agent: str | None = None) -> requests.Session:
    """Session dùng chung cho các provider world (UA + timeout gắn sẵn)."""
    s = requests.Session()
    s.headers.update({"User-Agent": user_agent or settings.user_agent,
                      "Accept": "application/json, text/plain, */*"})
    s.request_timeout = settings.http_timeout  # type: ignore[attr-defined]
    return s


class UpstreamError(RuntimeError):
    """Nguồn ngoài lỗi/không có dữ liệu — API tầng trên map sang 502/404."""
