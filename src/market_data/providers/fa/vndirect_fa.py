"""FA VN từ VNDirect finfo (api-finfo.vndirect.com.vn/v4) — công khai, KHÔNG cần khoá/đăng nhập.

Cho BCTC (KQKD / CĐKT / LCTT) nhiều năm + bộ chỉ tiêu định giá theo ngày, độc lập với TCBS và vnstock.
Dữ liệu gốc là cặp (mã chỉ tiêu `itemCode`, giá trị) theo kỳ; tên chỉ tiêu lấy từ bảng `financial_models`
(cache đĩa). Mã chỉ tiêu dùng chung mọi loại hình (phi tài chính / ngân hàng / chứng khoán / bảo hiểm) cho
các khoá chuẩn ở `_KEYS` (cùng bộ khoá cho mọi loại hình; không áp dụng -> null + lý do).

Đã kiểm chứng với FPT: Tổng TS = Nợ + VCSH; CFO+CFI+CFF = lưu chuyển thuần; 4 quý KQKD/LCTT cộng lại
bằng năm -> kỳ quý là SỐ RIÊNG QUÝ (không lũy kế). Số liệu đơn vị đồng (VND).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

import requests

FINFO = "https://api-finfo.vndirect.com.vn/v4"
_UA = "market-data-service/0.1"
_KIND = {"income": "INCOME", "balance": "BALANCESHEET", "cashflow": "CASHFLOW"}
_NOTE_BASIS = {"income": "standalone", "balance": "end_of_period", "cashflow": "standalone"}

# khoá chuẩn -> itemCode. BỘ KHOÁ GIỐNG NHAU cho mọi loại hình (shape bất biến); code là số (mọi loại hình)
# hoặc {loại_hình: code}; loại hình không có chỉ tiêu -> null + lý do trong meta.missing_fields (không bao giờ 0).
_NF, _SEC, _BANK, _INS = "NON_FINANCE", "SECURITIES", "BANK", "INSURANCE"
_KEYS = {
    "income": {
        "net_income_parent": 23000, "net_income": 23003, "pretax_profit": 23800,
        "eps_basic": 23001, "minority_interest": 23500,
        "revenue": {_NF: 21001, _SEC: 21001, _INS: 21001},
        "gross_profit": {_NF: 23100, _INS: 23100},
        "operating_profit": {_NF: 23110, _INS: 23110},
        "interest_expense": {_NF: 22510, _SEC: 22509, _BANK: 422100},
        "total_operating_income": {_BANK: 421701},      # ngân hàng: thay cho doanh thu
        "net_interest_income": {_BANK: 421900},
        "provision_expense": {_BANK: 422900},
    },
    "balance": {
        "total_assets": 12700, "total_equity": 14000, "minority_interest": 14240, "total_liabilities": 13000,
        "cash": {_NF: 11100, _SEC: 11100, _INS: 11100},
        "inventories": {_NF: 11400},
        "short_term_debt": {_NF: 13110, _SEC: 13110},
        "long_term_debt": {_NF: 13340, _SEC: 13340, _INS: 13340},
        "customer_loans": {_BANK: 412000},              # đầu vào tính LDR
        "customer_deposits": {_BANK: 413300},
    },
    "cashflow": {"cfo": 32000, "cfi": 33000, "cff": 34000, "net_cash_change": 35000,
                 "capex": 32100, "cash_end": 37000},
}


def _code(spec, form: str) -> Optional[int]:
    return spec if isinstance(spec, int) else spec.get(form)


_DIV_TYPES = {"DIVIDEND": "cash", "STOCKDIV": "stock", "KINDDIV": "bonus"}
_PAR_VND = 10000   # mệnh giá chuẩn cổ phiếu VN
_VALUATION = {"PRICE_TO_EARNINGS": "pe", "PRICE_TO_BOOK": "pb", "PRICE_TO_SALES": "ps",
              "BVPS_CR": "bvps", "DIVIDEND_YIELD": "dividend_yield"}


class FinfoError(RuntimeError):
    pass


def _get(path: str, params: dict, timeout: int = 40) -> dict:
    r = requests.get(f"{FINFO}/{path}", params=params, headers={"User-Agent": _UA}, timeout=timeout)
    if r.status_code != 200:
        raise FinfoError(f"VNDirect finfo HTTP {r.status_code} cho {path}")
    return r.json()


def _paged(path: str, q: str, sort: str, size: int = 10000, max_pages: int = 30) -> list[dict]:
    """Lấy hết các dòng của truy vấn. Dừng theo totalElements (không tin totalPages: trang sau có thể thiếu nó,
    và size=2000 từng bị cắt ở 4000 dòng đầu -> size lớn để hầu hết truy vấn gói gọn trong 1 trang)."""
    out: list[dict] = []
    total: Optional[int] = None
    for page in range(1, max_pages + 1):
        j = _get(path, {"q": q, "sort": sort, "size": size, "page": page})
        d = j.get("data") or []
        out += d
        total = j.get("totalElements", total)
        if not d or (total is not None and len(out) >= total):
            break
    return out


def _bulk(path: str, syms: list[str], qfmt: str, sort: str, size: int = 10000) -> list[dict]:
    """Truy vấn nhiều mã trong 1 request (code:A,B,C). Nếu kết quả vượt 1 trang (phân trang theo khoá không duy nhất
    có thể trùng/sót dòng) thì chia đôi danh sách mã và gọi lại, tới khi mỗi request vừa 1 trang."""
    j = _get(path, {"q": qfmt.format(codes=",".join(syms)), "sort": sort, "size": size, "page": 1})
    data = j.get("data") or []
    if (j.get("totalElements") or len(data)) > len(data):
        if len(syms) == 1:
            return _paged(path, qfmt.format(codes=syms[0]), sort, size)
        mid = len(syms) // 2
        return _bulk(path, syms[:mid], qfmt, sort, size) + _bulk(path, syms[mid:], qfmt, sort, size)
    return data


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
        return self._build(symbol, kind, yearly, start, rows)

    def _build(self, symbol: str, kind: str, yearly: bool, start: int, rows: list[dict]) -> dict:
        """Dựng response BCTC từ các dòng finfo của MỘT mã (dùng chung cho gọi lẻ và truy vấn lô)."""
        models = self.models()
        want = _KIND[kind]
        cand = [r for r in rows if (models.get(str(int(r["modelType"]))) or {}).get("name") == want]
        if not cand:
            raise FinfoError(f"VNDirect finfo không có {kind} {'year' if yearly else 'quarter'} cho {symbol} từ {start}")
        # nếu có nhiều mẫu báo cáo cho cùng loại (vd 101 & 111), lấy mẫu có kỳ mới nhất rồi nhiều dòng nhất
        stat: dict[int, tuple[str, int]] = {}
        for r in cand:
            mt = int(r["modelType"])
            last, n = stat.get(mt, ("", 0))
            stat[mt] = (max(last, r["fiscalDate"]), n + 1)
        mt = max(stat, key=lambda k: stat[k])
        meta = models.get(str(mt)) or {}
        form = meta.get("form") or "UNKNOWN"
        keys = {k: _code(spec, form) for k, spec in _KEYS[kind].items()}   # None = không áp dụng cho loại hình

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
                            "key_figures": {k: (vals.get(c) if c else None) for k, c in keys.items()},
                            "values": {str(c): v for c, v in sorted(vals.items())}})
        missing = {k: (f"không áp dụng cho loại hình {form}" if keys[k] is None
                       else "nguồn không có chỉ tiêu này cho kỳ nào trong khoảng truy vấn")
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
        return self._ratios_from(symbol, inc, bal, self._safe_valuation(symbol))

    def _ratios_from(self, symbol: str, inc: dict, bal: dict, valuation: Optional[dict]) -> dict:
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
            "valuation": valuation,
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

    # ------------------------------------------------------------ phân ngành (P1-B)
    def classification(self) -> list[dict]:
        """Bảng phân ngành ICB của VNDirect (4 cấp, mỗi dòng có danh sách mã). Cache RAM 24h."""
        now = time.time()
        with self._lock:
            hit = getattr(self, "_cls", None)
            if hit and now - hit[0] < 86400:
                return hit[1]
        rows = _get("industry_classification", {"size": 500}).get("data") or []
        try:   # codeList của VNDirect gồm cả mã đã huỷ niêm yết/chưa niêm yết -> chỉ giữ cổ phiếu đang niêm yết
            listed = {r["code"] for r in _paged("stocks", "status:listed~type:STOCK", "code:asc")}
        except Exception:  # noqa: BLE001 - không lọc được thì vẫn trả danh sách thô, tốt hơn là lỗi
            listed = set()
        cls = [{"code": x["industryCode"], "level": int(x["industryLevel"]),
                "name": (x.get("vietnameseName") or "").strip(), "name_en": (x.get("englishName") or "").strip(),
                "symbols": sorted(s for s in (x.get("codeList") or "").replace(" ", "").split(",") if s)}
               for x in rows if x.get("industryCode")]
        if listed:
            for c in cls:
                c["symbols"] = [x for x in c["symbols"] if x in listed]
        if not cls:
            raise FinfoError("industry_classification rỗng")
        with self._lock:
            self._cls = (now, cls)
        return cls

    def industry(self, symbol: str, peers_level: int = 2) -> dict:
        """Mã ICB L1-L4 + tên + danh sách mã cùng ngành (mặc định cùng ICB L2) + thông tin niêm yết."""
        sym = symbol.upper()
        cls = self.classification()
        mine = {c["level"]: c for c in cls if sym in c["symbols"]}
        if not mine:
            raise FinfoError(f"VNDirect không có phân ngành cho {sym}")
        if peers_level not in mine:
            raise ValueError(f"peers_level phải là một trong {sorted(mine)} (cấp ngành mã {sym} có)")
        stock = (_get("stocks", {"q": f"code:{sym}", "size": 1}).get("data") or [{}])[0]
        peers = mine[peers_level]
        return {
            "_source": "vndirect", "symbol": sym, "name": stock.get("companyName"),
            "short_name": stock.get("shortName"), "exchange": stock.get("floor"),
            "status": stock.get("status"), "listed_date": stock.get("listedDate"),
            "icb": {f"l{lv}": {"code": c["code"], "name": c["name"]} for lv, c in sorted(mine.items())},
            "peers": {"level": peers_level, "code": peers["code"], "name": peers["name"],
                      "count": len(peers["symbols"]) - 1, "symbols": [x for x in peers["symbols"] if x != sym]},
            "meta": {"missing_fields": {f"l{lv}": "mã không có ở cấp này trong bảng phân ngành VNDirect"
                                        for lv in (1, 2, 3, 4) if lv not in mine}},
        }

    # ------------------------------------------------------------ screen theo lô (P1-B)
    SCREEN_METRICS = {
        # tên -> (nhóm nguồn, khoá)
        "roe": ("ratio", "roe"), "roa": ("ratio", "roa"), "gross_margin": ("ratio", "gross_margin"),
        "net_margin": ("ratio", "net_margin"), "debt_to_equity": ("ratio", "debt_to_equity"),
        "liabilities_to_equity": ("ratio", "liabilities_to_equity"),
        "pe": ("val", "pe"), "pb": ("val", "pb"), "ps": ("val", "ps"), "bvps": ("val", "bvps"),
        "dividend_yield": ("val", "dividend_yield"),
        "eps": ("inc", "eps_basic"), "revenue": ("inc", "revenue"),
        "net_income_parent": ("inc", "net_income_parent"),
        "total_operating_income": ("inc", "total_operating_income"),
        "total_assets": ("bal", "total_assets"), "total_equity": ("bal", "total_equity"),
    }
    SCREEN_ALIAS = {"debt_equity": "debt_to_equity", "d_e": "debt_to_equity", "eps_basic": "eps"}
    SCREEN_MAX_SYMBOLS = 150

    def _bulk_valuation(self, symbols: list[str]) -> dict[str, dict]:
        today = dt.date.today()
        rows = _bulk("ratios", symbols, "code:{codes}~ratioCode:" + ",".join(_VALUATION)
                     + f"~reportDate:gte:{(today - dt.timedelta(days=14)).isoformat()}"
                     + f"~reportDate:lte:{today.isoformat()}", "reportDate:desc")
        out: dict[str, dict] = {}
        for r in rows:
            if r.get("ratioCode") not in _VALUATION or r.get("value") is None:
                continue
            cur = out.setdefault(r["code"], {"asof": r["reportDate"]})
            if r["reportDate"] > cur["asof"]:                         # có ngày mới hơn -> bỏ số cũ
                cur.clear()
                cur["asof"] = r["reportDate"]
            if r["reportDate"] == cur["asof"]:
                cur[_VALUATION[r["ratioCode"]]] = r["value"]
        return out

    def screen(self, sector: str, metrics: list[str], period: str = "year",
               from_year: Optional[int] = None) -> dict:
        names: list[str] = []
        for m in metrics:
            m = self.SCREEN_ALIAS.get(m, m)
            if m not in self.SCREEN_METRICS:
                raise ValueError(f"metric không hợp lệ: {m!r}. Hợp lệ: {', '.join(sorted(self.SCREEN_METRICS))}")
            if m not in names:
                names.append(m)
        if not names:
            raise ValueError("metrics rỗng")
        ent = next((c for c in self.classification() if c["code"] == sector), None)
        if not ent:
            raise ValueError(f"sector {sector!r} không có trong bảng phân ngành (xem /v1/sector/list)")
        syms = ent["symbols"]
        if len(syms) > self.SCREEN_MAX_SYMBOLS:
            raise ValueError(f"sector {sector} có {len(syms)} mã (> {self.SCREEN_MAX_SYMBOLS}); chọn ngành cấp hẹp hơn")
        yearly = period != "quarter"
        start = from_year or (dt.date.today().year - 2)             # ratio quý cần >=4 quý -> lấy 2 năm là đủ
        rows = _bulk("financial_statements", syms,
                     "code:{codes}~reportType:" + ("ANNUAL" if yearly else "QUARTER") + f"~fiscalDate:gte:{start}-01-01",
                     "fiscalDate:desc")
        by: dict[str, list[dict]] = {}
        for r in rows:
            by.setdefault(r["code"], []).append(r)
        val = self._bulk_valuation(syms) if any(self.SCREEN_METRICS[m][0] == "val" for m in names) else {}
        out: list[dict] = []
        no_data: list[str] = []
        for sym in syms:
            try:
                inc = self._build(sym, "income", yearly, start, by.get(sym, []))
                bal = self._build(sym, "balance", yearly, start, by.get(sym, []))
            except FinfoError:
                no_data.append(sym)
                continue
            rt = self._ratios_from(sym, inc, bal, val.get(sym))["periods"][0]
            srcs = {"ratio": rt, "val": val.get(sym) or {}, "inc": inc["periods"][0]["key_figures"],
                    "bal": bal["periods"][0]["key_figures"]}
            row = {"symbol": sym, "company_form": inc["company_form"], "period": inc["periods"][0]["period"],
                   "fiscal_date": inc["periods"][0]["fiscal_date"],
                   "valuation_asof": (val.get(sym) or {}).get("asof")}
            for m in names:
                kind, key = self.SCREEN_METRICS[m]
                row[m] = srcs[kind].get(key)
            out.append(row)
        stats: dict[str, dict] = {}
        for m in names:
            xs = sorted(r[m] for r in out if r[m] is not None)
            n = len(xs)
            stats[m] = ({"n": n, "min": xs[0], "median": xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2,
                         "max": xs[-1]} if n else {"n": 0, "min": None, "median": None, "max": None})
        missing = {m: "không có số cho mã nào trong ngành (không đủ đầu vào hoặc không áp dụng cho loại hình)"
                   for m in names if stats[m]["n"] == 0}
        null_by = {r["symbol"]: [m for m in names if r[m] is None] for r in out if any(r[m] is None for m in names)}
        return {
            "_source": "vndirect", "sector": {"code": ent["code"], "level": ent["level"], "name": ent["name"]},
            "period": "year" if yearly else "quarter", "metrics": names, "count": len(out),
            "asof": max((r["fiscal_date"] for r in out), default=None),
            "currency": "VND",
            "unit": ("ratio 0-1 (không phải %) cho roe/roa/margin/debt; pe/pb/ps = lần; eps/bvps = VND/cổ phiếu; "
                     "revenue/net_income_parent/total_* = VND"),
            "rows": out, "stats": stats,
            "meta": {"missing_fields": missing, "null_by_symbol": null_by, "no_data_symbols": no_data,
                     "note": "ROE/ROA dùng số cuối kỳ; định giá là phiên gần nhất (valuation_asof); mã cùng ngành "
                             "có thể khác loại hình (company_form) nên một số metric là null"},
        }

    # ------------------------------------------------------------ cổ tức (P1-C)
    def dividends(self, symbol: str, years: int = 10) -> dict:
        """Sự kiện cổ tức tiền mặt / cổ phiếu / thưởng từ VNDirect `events`. DPS là số GỐC, CHƯA điều chỉnh tách/thưởng."""
        sym = symbol.upper()
        today = dt.date.today()
        cutoff = today.replace(year=today.year - years).isoformat() if years > 0 else "0000-00-00"
        rows = _paged("events", f"code:{sym}~locale:VN", "effectiveDate:desc")
        ev: list[dict] = []
        for r in rows:
            et = r.get("type")
            ex = r.get("effectiveDate")
            if et not in _DIV_TYPES or not ex or ex < cutoff:
                continue
            kind, note = _DIV_TYPES[et], (r.get("note") or "")
            cash = ratio = None
            basis = None
            if kind == "cash":
                if r.get("dividend"):
                    cash, basis = float(r["dividend"]), "reported"
                else:
                    m = re.search(r"([\d.,]+)\s*đ(?:ồng)?\s*/\s*(?:cp|cổ phiếu)", note)
                    pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", note)
                    if m:
                        cash, basis = float(re.sub(r"[.,]", "", m.group(1))), "parsed_note"
                    elif pct:
                        cash, basis = round(float(pct.group(1).replace(",", ".")) / 100 * _PAR_VND, 2), f"percent_of_par_{_PAR_VND}"
            else:
                m = re.search(r"(\d+)\s*:\s*(\d+)", note)       # "100:15" = 100 cổ phiếu sở hữu nhận 15 cổ phiếu mới
                if m and int(m.group(1)):
                    ratio, basis = round(int(m.group(2)) / int(m.group(1)), 6), "parsed_note"
            fy = re.search(r"(?:đợt\s*\d+\s*/|năm\s*)(20\d{2})", note)
            ins = re.search(r"đợt\s*(\d+)\s*/", note)
            e = {"type": kind, "event_type": et, "fiscal_year": int(fy.group(1)) if fy else None,
                 "installment": int(ins.group(1)) if ins else None,
                 "ex_date": ex, "record_date": None,
                 "payment_date": r.get("actualDate") if kind == "cash" else None,
                 "cash_dps": cash, "stock_ratio": ratio, "dps_basis": basis, "currency": "VND",
                 "announced_date": r.get("disclosureDate"), "upcoming": ex > today.isoformat(), "note": note,
                 "source_dates": {"effectiveDate": r.get("effectiveDate"), "expiredDate": r.get("expiredDate"),
                                  "actualDate": r.get("actualDate")}}
            if kind == "cash" and cash is None:
                e["unavailable_reason"] = "nguồn không cấp mức cổ tức bằng tiền và không đọc được từ ghi chú"
            if kind != "cash" and ratio is None:
                e["unavailable_reason"] = "không đọc được tỷ lệ 'a:b' từ ghi chú sự kiện"
            ev.append(e)
        ev.sort(key=lambda x: x["ex_date"], reverse=True)
        annual: dict[int, dict] = {}
        unassigned = 0
        for e in ev:
            if e["upcoming"]:
                continue
            if e["fiscal_year"] is None:
                unassigned += 1
                continue
            a = annual.setdefault(e["fiscal_year"], {"fiscal_year": e["fiscal_year"], "cash_dps_total": None,
                                                     "cash_events": 0, "stock_events": 0, "has_null": False})
            if e["type"] == "cash":
                a["cash_events"] += 1
                if e["cash_dps"] is None:
                    a["has_null"] = True
                else:
                    a["cash_dps_total"] = round((a["cash_dps_total"] or 0.0) + e["cash_dps"], 2)
            else:
                a["stock_events"] += 1
        ann = [annual[k] for k in sorted(annual, reverse=True)]
        return {
            "_source": "vndirect", "symbol": sym, "years": years, "currency": "VND",
            "unit": "VND mỗi cổ phiếu (cash_dps; GỐC, chưa điều chỉnh tách/thưởng); stock_ratio = cổ phiếu mới trên 1 cổ phiếu sở hữu",
            "asof": max((e["announced_date"] for e in ev if e["announced_date"]), default=None),
            "count": len(ev), "events": ev, "annual": ann,
            "meta": {"missing_fields": {"record_date": "nguồn không cấp ngày đăng ký cuối cùng riêng; "
                                                       "ex_date = ngày giao dịch không hưởng quyền (effectiveDate)"},
                     "unassigned_events": unassigned,
                     "note": "annual gộp theo fiscal_year đọc được từ ghi chú; sự kiện không đọc được năm (unassigned_events) "
                             "và sự kiện upcoming (ex_date > hôm nay) không vào annual; cash_dps_total null = năm đó không có "
                             "đợt tiền mặt nào được gán; has_null = có đợt tiền mặt thiếu mức"},
        }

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
