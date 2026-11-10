"""FA VN từ VNDirect finfo (api-finfo.vndirect.com.vn/v4) — công khai, KHÔNG cần khoá/đăng nhập.

Cho BCTC (KQKD / CĐKT / LCTT) nhiều năm + bộ chỉ tiêu định giá theo ngày, độc lập với TCBS và vnstock.
Dữ liệu gốc là cặp (mã chỉ tiêu `itemCode`, giá trị) theo kỳ; tên chỉ tiêu lấy từ bảng `financial_models`
(cache đĩa). Mã chỉ tiêu dùng chung mọi loại hình (phi tài chính / ngân hàng / chứng khoán / bảo hiểm) cho
các khoá chuẩn ở `_KEY_COMMON`; khoá riêng phi tài chính ở `_KEY_NON_FINANCE`.

Đã kiểm chứng với FPT: Tổng TS = Nợ + VCSH; CFO+CFI+CFF = lưu chuyển thuần; 4 quý KQKD/LCTT cộng lại
bằng năm -> kỳ quý là SỐ RIÊNG QUÝ (không lũy kế). Số liệu đơn vị đồng (VND).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

import requests

FINFO = "https://api-finfo.vndirect.com.vn/v4"
_UA = "market-data-service/0.1"
_KIND = {"income": "INCOME", "balance": "BALANCESHEET", "cashflow": "CASHFLOW"}
_NOTE_BASIS = {"income": "standalone", "balance": "end_of_period", "cashflow": "standalone"}

# khoá chuẩn -> itemCode, dùng chung mọi loại hình
_KEY_COMMON = {
    "income": {"net_income_parent": 23000, "net_income": 23003, "pretax_profit": 23800},
    "balance": {"total_assets": 12700, "total_equity": 14000, "minority_interest": 14240},
    "cashflow": {"cfo": 32000, "cfi": 33000, "cff": 34000, "net_cash_change": 35000},
}
# khoá chỉ có ở doanh nghiệp phi tài chính (NON_FINANCE)
_KEY_NON_FINANCE = {
    "income": {"revenue": 21001, "gross_profit": 23100, "operating_profit": 23110,
               "eps_basic": 23001, "interest_expense": 22510, "minority_interest": 23500},
    "balance": {"total_liabilities": 13000, "cash": 11100, "inventories": 11400,
                "short_term_debt": 13110, "long_term_debt": 13340},
    "cashflow": {"capex": 32100, "cash_end": 37000},
}
_VALUATION = {"PRICE_TO_EARNINGS": "pe", "PRICE_TO_BOOK": "pb", "PRICE_TO_SALES": "ps",
              "BVPS_CR": "bvps", "DIVIDEND_YIELD": "dividend_yield"}


class FinfoError(RuntimeError):
    pass


def _get(path: str, params: dict, timeout: int = 40) -> dict:
    r = requests.get(f"{FINFO}/{path}", params=params, headers={"User-Agent": _UA}, timeout=timeout)
    if r.status_code != 200:
        raise FinfoError(f"VNDirect finfo HTTP {r.status_code} cho {path}")
    return r.json()


def _paged(path: str, q: str, sort: str, size: int = 2000, max_pages: int = 30) -> list[dict]:
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        j = _get(path, {"q": q, "sort": sort, "size": size, "page": page})
        out += j.get("data") or []
        if page >= (j.get("totalPages") or 1):
            break
    return out


class VNDirectFA:
    def __init__(self, cache_dir: str, models_ttl_days: int = 30) -> None:
        self._file = Path(cache_dir) / "financial_models.json"
        self._ttl = models_ttl_days * 86400
        self._models: Optional[dict] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ bảng định nghĩa chỉ tiêu
    def models(self) -> dict:
        """{modelType(str): {name, form, desc, items: {itemCode(str): {vi, en, level, order}}}}.
        Cache đĩa; lỗi mạng thì dùng bản cũ, không có bản cũ thì trả {} (vẫn trả số, thiếu tên)."""
        with self._lock:
            if self._models is not None:
                return self._models
            fresh = self._file.exists() and time.time() - self._file.stat().st_mtime < self._ttl
            if fresh:
                try:
                    self._models = json.loads(self._file.read_text(encoding="utf-8"))
                    return self._models
                except Exception:  # noqa: BLE001
                    pass
            try:
                self._models = self._download_models()
                self._file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._file.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._models, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self._file)
            except Exception:  # noqa: BLE001
                try:
                    self._models = json.loads(self._file.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    return {}   # không ghi vào self._models để lần sau còn thử lại
            return self._models

    @staticmethod
    def _download_models() -> dict:
        rows: list[dict] = []
        for page in range(1, 80):
            d = _get("financial_models", {"size": 500, "page": page, "sort": "displayOrder"}).get("data") or []
            if not d:
                break
            rows += d
        if not rows:
            raise FinfoError("financial_models rỗng")
        out: dict[str, dict] = {}
        for r in rows:
            m = out.setdefault(str(int(r["modelType"])), {
                "name": r.get("modelTypeName"), "form": r.get("companyForm"),
                "desc": r.get("modelVnDesc"), "items": {}})
            m["items"].setdefault(str(int(r["itemCode"])), {
                "vi": r.get("itemVnName"), "en": r.get("itemEnName"),
                "level": r.get("displayLevel"), "order": r.get("displayOrder")})
        return out

    # ------------------------------------------------------------ BCTC
    def statement(self, symbol: str, kind: str, period: str = "year",
                  from_year: Optional[int] = None) -> dict:
        if kind not in _KIND:
            raise ValueError(f"kind không hợp lệ: {kind}")
        symbol = symbol.upper()
        yearly = period != "quarter"
        year = dt.date.today().year
        start = from_year or (year - 12 if yearly else year - 5)   # >=10 năm / >=12 quý (xem P0-D)
        rows = _paged("financial_statements",
                      f"code:{symbol}~reportType:{'ANNUAL' if yearly else 'QUARTER'}~fiscalDate:gte:{start}-01-01",
                      "fiscalDate:desc")
        models = self.models()
        want = _KIND[kind]
        cand = [r for r in rows if (models.get(str(int(r["modelType"]))) or {}).get("name") == want]
        if not cand:
            raise FinfoError(f"VNDirect finfo không có {kind} {period} cho {symbol} từ {start}")
        # nếu có nhiều mẫu báo cáo cho cùng loại (vd 101 & 111), lấy mẫu có kỳ mới nhất rồi nhiều dòng nhất
        stat: dict[int, tuple[str, int]] = {}
        for r in cand:
            mt = int(r["modelType"])
            last, n = stat.get(mt, ("", 0))
            stat[mt] = (max(last, r["fiscalDate"]), n + 1)
        mt = max(stat, key=lambda k: stat[k])
        meta = models.get(str(mt)) or {}
        form = meta.get("form") or "UNKNOWN"
        keys = dict(_KEY_COMMON[kind])
        if form == "NON_FINANCE":
            keys.update(_KEY_NON_FINANCE[kind])

        by_date: dict[str, dict[int, Optional[float]]] = {}
        for r in cand:
            if int(r["modelType"]) == mt:
                by_date.setdefault(r["fiscalDate"], {})[int(r["itemCode"])] = r.get("numericValue")
        periods = []
        for fd in sorted(by_date, reverse=True):
            vals = by_date[fd]
            ym = dt.date.fromisoformat(fd)
            label = str(ym.year) if yearly else f"{ym.year}-Q{(ym.month - 1) // 3 + 1}"
            periods.append({"period": label, "fiscal_date": fd,
                            "key_figures": {k: vals.get(c) for k, c in keys.items()},
                            "values": {str(c): v for c, v in sorted(vals.items())}})
        missing = {k: "nguồn không có chỉ tiêu này cho kỳ nào trong khoảng truy vấn"
                   for k in keys if all(p["key_figures"][k] is None for p in periods)}
        names = meta.get("items") or {}
        used = {c for p in periods for c in p["values"]}
        return {
            "_source": "vndirect", "symbol": symbol, "kind": kind, "period": "year" if yearly else "quarter",
            "currency": "VND", "unit": "VND", "asof": periods[0]["fiscal_date"],
            "basis": _NOTE_BASIS[kind], "company_form": form, "model_type": mt,
            "key_codes": keys,
            "items": {c: names[c] for c in sorted(used, key=int) if c in names},
            "periods": periods,
            "meta": {"missing_fields": missing, "from_year": start, "count": len(periods)},
        }

    # ------------------------------------------------------------ định giá theo ngày + chỉ tiêu tự tính
    def valuation(self, symbol: str) -> dict:
        """P/E, P/B, P/S, BVPS, tỷ suất cổ tức của phiên gần nhất (VNDirect tính theo ngày)."""
        symbol = symbol.upper()
        today = dt.date.today()
        rows = _paged("ratios", f"code:{symbol}~reportDate:gte:{(today - dt.timedelta(days=14)).isoformat()}"
                                f"~reportDate:lte:{today.isoformat()}", "reportDate:desc")
        rows = [r for r in rows if r.get("ratioCode") in _VALUATION and r.get("value") is not None]
        if not rows:
            return {}
        asof = max(r["reportDate"] for r in rows)
        return {"asof": asof, **{_VALUATION[r["ratioCode"]]: r["value"] for r in rows if r["reportDate"] == asof}}

    def ratios(self, symbol: str, period: str = "year", from_year: Optional[int] = None) -> dict:
        """Chỉ tiêu tự tính từ BCTC (công thức công khai) + định giá hiện tại. Kỳ không đủ đầu vào -> null."""
        inc = self.statement(symbol, "income", period, from_year)
        bal = self.statement(symbol, "balance", period, from_year)
        cf_by = {p["fiscal_date"]: p["key_figures"] for p in bal["periods"]}
        inc_asc = sorted(inc["periods"], key=lambda p: p["fiscal_date"])
        yearly = inc["period"] == "year"
        out = []
        for i, p in enumerate(inc_asc):
            k, b = p["key_figures"], cf_by.get(p["fiscal_date"]) or {}
            ni = k.get("net_income_parent")
            if not yearly:   # quý: lợi nhuận 4 quý gần nhất (TTM)
                win = inc_asc[i - 3:i + 1] if i >= 3 else []
                vals = [w["key_figures"].get("net_income_parent") for w in win]
                ni = sum(vals) if len(vals) == 4 and None not in vals else None
            eq = b.get("total_equity")
            eq_parent = (eq - (b.get("minority_interest") or 0)) if eq is not None else None
            ta, rev, gp = b.get("total_assets"), k.get("revenue"), k.get("gross_profit")
            debt = None
            if b.get("short_term_debt") is not None or b.get("long_term_debt") is not None:
                debt = (b.get("short_term_debt") or 0) + (b.get("long_term_debt") or 0)

            def div(a, d):
                return round(a / d, 6) if a is not None and d else None
            out.append({"period": p["period"], "fiscal_date": p["fiscal_date"],
                        "roe": div(ni, eq_parent), "roa": div(ni, ta),
                        "gross_margin": div(gp, rev),
                        "net_margin": div(k.get("net_income_parent"), rev),
                        "debt_to_equity": div(debt, eq),
                        "liabilities_to_equity": div(b.get("total_liabilities"), eq)})
        out.reverse()
        return {
            "_source": "vndirect", "symbol": symbol.upper(), "period": inc["period"], "asof": inc["asof"],
            "currency": "VND", "unit": "ratio (0-1, không phải %)", "company_form": inc["company_form"],
            "valuation": self._safe_valuation(symbol),
            "periods": out,
            "meta": {"formulas": {
                "roe": ("LNST cổ đông mẹ / VCSH cuối kỳ (trừ lợi ích CĐ không kiểm soát)"
                        + ("" if yearly else "; LNST là TTM 4 quý")),
                "roa": "LNST cổ đông mẹ / tổng tài sản cuối kỳ",
                "gross_margin": "lợi nhuận gộp / doanh thu thuần (chỉ phi tài chính)",
                "net_margin": "LNST cổ đông mẹ / doanh thu thuần (chỉ phi tài chính)",
                "debt_to_equity": "(vay ngắn hạn + vay dài hạn) / VCSH (chỉ phi tài chính)"},
                "note": "ROE/ROA dùng số cuối kỳ (không bình quân); EPS/BVPS chưa chuẩn hoá theo điều chỉnh giá",
                "missing_fields": {k: "không đủ đầu vào cho loại hình doanh nghiệp này"
                                   for k in ("gross_margin", "net_margin", "debt_to_equity", "liabilities_to_equity")
                                   if all(r[k] is None for r in out)}},
        }

    def _safe_valuation(self, symbol: str) -> Optional[dict]:
        try:
            return self.valuation(symbol) or None
        except Exception:  # noqa: BLE001 - định giá là phần phụ, BCTC vẫn trả được
            return None

    def probe(self, symbol: str = "FPT") -> str:
        """Dùng cho /health: 1 lần gọi THẬT lấy KQKD năm."""
        d = _get("financial_statements", {"q": f"code:{symbol}~reportType:ANNUAL~modelType:2~itemCode:23000",
                                           "size": 1, "sort": "fiscalDate:desc"})
        rows = d.get("data") or []
        if not rows:
            raise FinfoError(f"VNDirect finfo không trả LNST cho {symbol}")
        return f"{symbol} LNST mẹ kỳ {rows[0]['fiscalDate']}"


_inst: Optional[VNDirectFA] = None


def get_vndirect_fa() -> VNDirectFA:
    global _inst
    if _inst is None:
        from ...config import settings
        _inst = VNDirectFA(settings.fa_cache_dir)
    return _inst
