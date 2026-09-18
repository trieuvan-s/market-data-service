"""Hạ tầng realtime / intraday — DỰNG SẴN, kích hoạt khi có API key.

Không có key -> RealtimeNotConfigured (API trả HTTP 503 với hướng dẫn).
Endpoint bên dưới viết theo tài liệu công khai của nhà cung cấp; **cần chạy xác
minh lần đầu khi bạn cấp key** (đánh dấu VERIFY).

Cấu hình (biến môi trường):
  SSI  : MDS_SSI_CONSUMER_ID, MDS_SSI_CONSUMER_SECRET
  DNSE : MDS_DNSE_TOKEN  (hoặc MDS_DNSE_USERNAME + MDS_DNSE_PASSWORD)
  Chọn : MDS_REALTIME_PROVIDER = ssi | dnse
"""
from __future__ import annotations

import time
from typing import List, Optional, Protocol

import requests

from .config import settings
from .models import Bar
from .providers.base import parse_udf


class RealtimeError(RuntimeError):
    pass


class RealtimeNotConfigured(RealtimeError):
    pass


class IntradayProvider(Protocol):
    name: str

    def get_intraday(self, symbol: str, resolution: str, frm: int, to: int
                     ) -> List[Bar]:
        ...


# --------------------------------------------------------------------------
# SSI FastConnect Data
# --------------------------------------------------------------------------
class SSIFastConnect:
    """SSI FastConnect Data. Auth bằng ConsumerID/Secret -> access token."""
    name = "ssi"
    capabilities = frozenset({"intraday", "realtime"})
    AUTH = "https://fc-data.ssi.com.vn/api/v2/Market/AccessToken"
    INTRADAY = "https://fc-data.ssi.com.vn/api/v2/Market/IntradayOhlc"

    def __init__(self) -> None:
        if not (settings.ssi_consumer_id and settings.ssi_consumer_secret):
            raise RealtimeNotConfigured(
                "Chưa có MDS_SSI_CONSUMER_ID / MDS_SSI_CONSUMER_SECRET")
        self._s = requests.Session()
        self._token: Optional[str] = None
        self._token_exp = 0.0

    def _access_token(self) -> str:
        if self._token and time.time() < self._token_exp:
            return self._token
        # VERIFY: xác nhận field name khi có key thật
        r = self._s.post(self.AUTH, json={
            "consumerID": settings.ssi_consumer_id,
            "consumerSecret": settings.ssi_consumer_secret,
        }, timeout=settings.http_timeout)
        r.raise_for_status()
        data = r.json().get("data", {})
        self._token = data.get("accessToken") or data.get("AccessToken")
        if not self._token:
            raise RealtimeError(f"SSI auth không trả token: {r.text[:200]}")
        self._token_exp = time.time() + 8 * 3600  # token FastConnect ~8h
        return self._token

    def get_intraday(self, symbol: str, resolution: str, frm: int, to: int
                     ) -> List[Bar]:
        token = self._access_token()
        d_from = time.strftime("%d/%m/%Y", time.localtime(frm))
        d_to = time.strftime("%d/%m/%Y", time.localtime(to))
        # VERIFY: tham số resolution (phút) & phân trang khi có key thật
        r = self._s.get(self.INTRADAY, headers={"Authorization": f"Bearer {token}"},
                        params={"Symbol": symbol.upper(), "FromDate": d_from,
                                "ToDate": d_to, "PageIndex": 1, "PageSize": 1000,
                                "ascending": True, "resolution": resolution},
                        timeout=settings.http_timeout)
        r.raise_for_status()
        rows = r.json().get("data", []) or []
        bars: List[Bar] = []
        for row in rows:
            try:
                # SSI trả DD/MM/YYYY + HH:MM:SS
                ts = int(time.mktime(time.strptime(
                    f"{row['TradingDate']} {row.get('Time','00:00:00')}",
                    "%d/%m/%Y %H:%M:%S")))
                bars.append(Bar.from_udf(ts, row["Open"], row["High"],
                                         row["Low"], row["Close"], row.get("Volume", 0)))
            except (KeyError, ValueError, TypeError):
                continue
        return bars


# --------------------------------------------------------------------------
# DNSE EntradeX
# --------------------------------------------------------------------------
class DNSEEntradeX:
    """DNSE EntradeX. Auth JWT (token sẵn, hoặc login user/pass)."""
    name = "dnse"
    capabilities = frozenset({"intraday", "realtime"})
    LOGIN = "https://api.dnse.com.vn/auth-service/login"
    # EntradeX chart (UDF-style). VERIFY endpoint/host khi có tài khoản.
    CHART = "https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"

    def __init__(self) -> None:
        if not (settings.dnse_token or (settings.dnse_username and settings.dnse_password)):
            raise RealtimeNotConfigured(
                "Chưa có MDS_DNSE_TOKEN hoặc MDS_DNSE_USERNAME/PASSWORD")
        self._s = requests.Session()
        self._token = settings.dnse_token

    def _ensure_token(self) -> str:
        if self._token:
            return self._token
        r = self._s.post(self.LOGIN, json={"username": settings.dnse_username,
                                           "password": settings.dnse_password},
                         timeout=settings.http_timeout)
        r.raise_for_status()
        self._token = r.json().get("token", "")
        if not self._token:
            raise RealtimeError("DNSE login không trả token")
        return self._token

    def get_intraday(self, symbol: str, resolution: str, frm: int, to: int
                     ) -> List[Bar]:
        token = self._ensure_token()
        r = self._s.get(self.CHART, headers={"Authorization": f"Bearer {token}"},
                        params={"symbol": symbol.upper(), "resolution": resolution,
                                "from": frm, "to": to},
                        timeout=settings.http_timeout)
        r.raise_for_status()
        bars = parse_udf(r.json())   # EntradeX trả dạng UDF {t,o,h,l,c,v}
        return bars or []


_PROVIDERS = {"ssi": SSIFastConnect, "dnse": DNSEEntradeX}
_instance: Optional[IntradayProvider] = None


def get_realtime_provider() -> IntradayProvider:
    """Trả provider intraday đã cấu hình. Raise RealtimeNotConfigured nếu thiếu key."""
    global _instance
    if _instance is not None:
        return _instance
    name = settings.realtime_provider.lower()
    cls = _PROVIDERS.get(name)
    if cls is None:
        raise RealtimeError(f"MDS_REALTIME_PROVIDER không hợp lệ: {name}")
    _instance = cls()          # ném RealtimeNotConfigured nếu thiếu key
    return _instance
