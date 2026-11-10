"""Dữ liệu CHÍNH SÁCH & VĨ MÔ thế giới. Tất cả đã test thật 2026-10-27, không cần key
(trừ FRED — chỉ bật khi có MDS_FRED_API_KEY).

  World Bank      api.worldbank.org/v2        — GDP, CPI, lãi suất, M2... theo quốc gia
  IMF DataMapper  imf.org/external/datamapper — dự báo WEO (GDP, lạm phát, nợ công)
  US FiscalData   api.fiscaldata.treasury.gov — lãi suất trái phiếu KB Mỹ, nợ công
  ECB SDMX        data-api.ecb.europa.eu      — tỷ giá tham chiếu, lãi suất chính sách
  CoinGecko       api.coingecko.com           — crypto (bổ sung, không phải lõi)
  FRED            api.stlouisfed.org          — chuỗi vĩ mô Mỹ (DGS10, FEDFUNDS...)
"""
from __future__ import annotations

from typing import Any, Optional

import requests

from ...config import settings
from . import UpstreamError, session

WB = "https://api.worldbank.org/v2"
IMF = "https://www.imf.org/external/datamapper/api/v1"
TREASURY = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
ECB = "https://data-api.ecb.europa.eu/service/data"
COINGECKO = "https://api.coingecko.com/api/v3"
FRED = "https://api.stlouisfed.org/fred"

_sess: Optional[requests.Session] = None


def _s() -> requests.Session:
    global _sess
    if _sess is None:
        _sess = session()
    return _sess


_imf_sess: Optional[requests.Session] = None


def _imf_s() -> requests.Session:
    """WAF của imf.org chặn theo User-Agent: UA Chrome giả và UA tự đặt đều bị 403,
    trong khi UA mặc định của requests/curl thì 200 (thử thật 2026-10-27). Vì vậy
    riêng IMF giữ UA mặc định, không dùng session() chung."""
    global _imf_sess
    if _imf_sess is None:
        _imf_sess = requests.Session()
        _imf_sess.headers.update({"Accept": "application/json"})
        _imf_sess.request_timeout = settings.http_timeout  # type: ignore[attr-defined]
    return _imf_sess


def _json(url: str, params: Optional[dict] = None, who: str = "nguồn") -> Any:
    sess = _imf_s() if who == "IMF" else _s()
    r = sess.get(url, params=params or {}, timeout=sess.request_timeout)  # type: ignore[attr-defined]
    if r.status_code != 200:
        raise UpstreamError(f"{who} HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as e:
        raise UpstreamError(f"{who} trả dữ liệu không phải JSON") from e


# ---------------------------------------------------------------- World Bank
# Bộ chỉ tiêu hay dùng -> mã World Bank (agent gọi tên ngắn, khỏi phải nhớ mã).
WB_INDICATORS = {
    "gdp_growth": "NY.GDP.MKTP.KD.ZG",
    "gdp_usd": "NY.GDP.MKTP.CD",
    "gdp_per_capita": "NY.GDP.PCAP.CD",
    "inflation": "FP.CPI.TOTL.ZG",
    "real_interest_rate": "FR.INR.RINR",
    "lending_rate": "FR.INR.LEND",
    "deposit_rate": "FR.INR.DPST",
    "money_supply_m2_pct_gdp": "FM.LBL.BMNY.GD.ZS",
    "unemployment": "SL.UEM.TOTL.ZS",
    "current_account_pct_gdp": "BN.CAB.XOKA.GD.ZS",
    "govt_debt_pct_gdp": "GC.DOD.TOTL.GD.ZS",
    "market_cap_pct_gdp": "CM.MKT.LCAP.GD.ZS",
    "stocks_traded_pct_gdp": "CM.MKT.TRAD.GD.ZS",
    "fdi_net_inflows": "BX.KLT.DINV.CD.WD",
    "exports_pct_gdp": "NE.EXP.GNFS.ZS",
}


def worldbank(indicator: str, countries: str = "US;KR;JP;CN", mrv: int = 5) -> dict:
    code = WB_INDICATORS.get(indicator.lower().strip(), indicator.strip())
    raw = _json(f"{WB}/country/{countries}/indicator/{code}",
                # per_page lớn (20000) làm World Bank đọc rất lâu -> ReadTimeout thật khi
                # test; mrv đã giới hạn số kỳ nên 1000 dòng là thừa đủ cho 4-5 quốc gia.
                {"format": "json", "mrv": mrv, "per_page": 1000}, "World Bank")
    if not isinstance(raw, list) or len(raw) < 2:
        msg = raw[0].get("message") if isinstance(raw, list) and raw else raw
        raise UpstreamError(f"World Bank không có dữ liệu cho {code}: {msg}")
    by_country: dict[str, dict] = {}
    for p in raw[1] or []:
        c = (p.get("country") or {}).get("id") or "?"
        slot = by_country.setdefault(c, {"country": (p.get("country") or {}).get("value"),
                                         "iso3": p.get("countryiso3code"), "data": []})
        slot["data"].append({"date": p.get("date"), "value": p.get("value")})
    for slot in by_country.values():
        slot["data"].sort(key=lambda x: x["date"] or "")
    return {"indicator": code,
            "indicator_name": ((raw[1] or [{}])[0].get("indicator") or {}).get("value"),
            "last_updated": (raw[0] or {}).get("lastupdated"),
            "countries": by_country, "source": "worldbank"}


# ---------------------------------------------------------------------- IMF
IMF_INDICATORS = {
    "gdp_growth": "NGDP_RPCH",
    "inflation": "PCPIPCH",
    "govt_debt_pct_gdp": "GGXWDG_NGDP",
    "govt_balance_pct_gdp": "GGXCNL_NGDP",
    "unemployment": "LUR",
    "current_account_pct_gdp": "BCA_NGDPD",
}
# DataMapper dùng ISO3; nhận cả ISO2 cho tiện (US -> USA).
_ISO2_3 = {"US": "USA", "KR": "KOR", "JP": "JPN", "CN": "CHN", "VN": "VNM",
           "DE": "DEU", "GB": "GBR", "IN": "IND", "TW": "TWN", "HK": "HKG"}


def imf(indicator: str, countries: str = "USA/KOR/JPN/CHN", periods: int = 8) -> dict:
    code = IMF_INDICATORS.get(indicator.lower().strip(), indicator.strip())
    seps = countries.replace(",", "/").replace(";", "/").split("/")
    iso = [_ISO2_3.get(c.strip().upper(), c.strip().upper()) for c in seps if c.strip()]
    raw = _json(f"{IMF}/{code}/" + "/".join(iso), None, "IMF")
    block = ((raw or {}).get("values") or {}).get(code) or {}
    out: dict[str, Any] = {}
    for c in iso:  # DataMapper trả cả nước không yêu cầu -> lọc đúng danh sách
        series = block.get(c) or {}
        rows = [{"date": y, "value": v} for y, v in sorted(series.items())]
        out[c] = rows[-periods:] if periods else rows
    if not any(out.values()):
        raise UpstreamError(f"IMF không có dữ liệu cho {code} / {iso}")
    return {"indicator": code, "countries": out, "source": "imf-datamapper"}


# ----------------------------------------------------------- US Treasury
def treasury_rates(limit: int = 20) -> dict:
    raw = _json(f"{TREASURY}/v2/accounting/od/avg_interest_rates",
                {"sort": "-record_date", "page[size]": limit}, "Treasury")
    return {"count": len(raw.get("data") or []), "data": raw.get("data") or [],
            "source": "us-treasury-fiscaldata"}


def treasury_debt(limit: int = 20) -> dict:
    raw = _json(f"{TREASURY}/v2/accounting/od/debt_to_penny",
                {"sort": "-record_date", "page[size]": limit}, "Treasury")
    return {"count": len(raw.get("data") or []), "data": raw.get("data") or [],
            "source": "us-treasury-fiscaldata"}


# ------------------------------------------------------------------ ECB
def ecb(flow_ref: str = "EXR", key: str = "D.JPY.EUR.SP00.A", last_n: int = 10) -> dict:
    """SDMX. Ví dụ: EXR/D.USD.EUR.SP00.A (EUR/USD), FM/D.U2.EUR.4F.KR.MRR_FR.LEV (lãi suất)."""
    raw = _json(f"{ECB}/{flow_ref}/{key}",
                {"lastNObservations": last_n, "format": "jsondata"}, "ECB")
    try:
        ds = (raw.get("dataSets") or [{}])[0]
        series = next(iter((ds.get("series") or {}).values()), {})
        dims = ((raw.get("structure") or {}).get("dimensions") or {}).get("observation") or []
        dates = [v.get("id") for v in (dims[0].get("values") if dims else [])]
        rows = [{"date": dates[int(i)] if int(i) < len(dates) else i, "value": v[0]}
                for i, v in sorted((series.get("observations") or {}).items(),
                                   key=lambda kv: int(kv[0]))]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        raise UpstreamError(f"ECB trả cấu trúc SDMX không đọc được: {e}") from e
    return {"flow": flow_ref, "key": key, "count": len(rows), "data": rows, "source": "ecb-sdmx"}


# -------------------------------------------------------------- CoinGecko
def crypto(ids: str = "bitcoin,ethereum", vs: str = "usd") -> dict:
    raw = _json(f"{COINGECKO}/simple/price",
                {"ids": ids, "vs_currencies": vs, "include_24hr_change": "true",
                 "include_market_cap": "true", "include_last_updated_at": "true"}, "CoinGecko")
    if not raw:
        raise UpstreamError(f"CoinGecko không có dữ liệu cho {ids}")
    out = {"data": raw, "source": "coingecko", "currency": vs.split(",")[0].upper() if "," not in vs else None}
    # mốc cập nhật THẬT do CoinGecko trả (unix, UTC) — lấy cái cũ nhất để không báo mới hơn thực tế
    ts = [v["last_updated_at"] for v in raw.values() if isinstance(v, dict) and v.get("last_updated_at")]
    if ts:
        import datetime as _dt
        t = _dt.datetime.fromtimestamp(min(ts), _dt.timezone.utc)
        out["asof"], out["asof_time"] = t.strftime("%Y-%m-%d"), t.strftime("%Y-%m-%dT%H:%M:%SZ")
    return out


# ------------------------------------------------------------------ FRED
def fred(series_id: str, limit: int = 30) -> dict:
    """Chuỗi vĩ mô Mỹ. CẦN MDS_FRED_API_KEY (miễn phí) — chưa có thì raise, API trả 503."""
    if not settings.fred_api_key:
        raise UpstreamError("Chưa cấu hình MDS_FRED_API_KEY "
                            "(lấy miễn phí ở fred.stlouisfed.org/docs/api/api_key.html)")
    raw = _json(f"{FRED}/series/observations",
                {"series_id": series_id, "api_key": settings.fred_api_key,
                 "file_type": "json", "sort_order": "desc", "limit": limit}, "FRED")
    rows = []
    for o in reversed(raw.get("observations") or []):
        # FRED trả value là CHUỖI, và dùng "." cho ngày không có số liệu (nghỉ lễ,
        # chưa công bố) — đã gặp thật ở DGS10. Để nguyên thì agent dễ đọc "." thành
        # 0 hoặc thành số; chuẩn hoá: số thật -> float, thiếu -> null.
        v = o.get("value")
        try:
            val = float(v)
        except (TypeError, ValueError):
            val = None
        rows.append({"date": o.get("date"), "value": val})
    have = [r for r in rows if r["value"] is not None]
    return {"series_id": series_id, "count": len(rows),
            "missing": len(rows) - len(have),
            "latest": have[-1] if have else None,
            "data": rows, "source": "fred"}
