"""Chuẩn hoá payload TCBS (tcinvest-*) sang shape MDS — hàm THUẦN, không mạng, test offline được.

Nguyên tắc (xem memory mds-scope-report-data-status):
- Thiếu -> `None` + lý do trong `meta.missing_fields`. KHÔNG suy thành 0, không tự tính xấp xỉ.
- Ngày -> ISO `yyyy-mm-dd`. TCBS dùng `1753-01-01` làm mốc giả "không áp dụng" -> `None`.
- Tên field của TCBS KHÔNG khớp mô tả tool của họ (vd NIM thật là `netInterestMargin`, mô tả ghi
  `interestMargin`) -> mỗi chỉ tiêu tra theo DANH SÁCH tên khả dĩ, tên nào không có thì null.
- Tiền trong BCTC/ratio TCBS là **tỷ VND**; tỷ lệ dạng 0-1. Ghi rõ ở `unit`, không tự đổi thang.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

_SENTINEL = ("1753",)                       # TCBS: 1753-01-01 = "không áp dụng"
_DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\b")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_Q_END = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}

RATIO_UNIT = "tỷ lệ dạng 0-1 (KHÔNG phải %); pe/pb/provision_coverage = lần"
MONEY_UNIT = "tỷ VND (1 = 1.000.000.000 đồng) cho khoản mục tiền; tỷ lệ 0-1; eps/bvps = VND/cổ phiếu"


def iso_day(s: Any) -> Optional[str]:
    """`dd/mm/yy` | `dd/mm/yyyy` | `yyyy-mm-dd[ hh:mm:ss]` -> `yyyy-mm-dd`; mốc giả 1753 -> None.

    Năm 2 chữ số: TCBS chỉ trả dữ liệu từ thập niên 2000 -> 20xx (giả định, ghi trong tài liệu).
    """
    if not isinstance(s, str):
        return None
    m = _ISO.match(s)
    if m:
        return None if m.group(1) in _SENTINEL else m.group(0)
    m = _DMY.match(s)
    if not m:
        return None
    d, mo, y = m.groups()
    y = f"20{y}" if len(y) == 2 else y
    return None if y in _SENTINEL else f"{y}-{int(mo):02d}-{int(d):02d}"


def _f(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _pick(row: dict, *names: str) -> Optional[float]:
    """Lấy giá trị theo tên field đầu tiên CÓ MẶT (TCBS đổi tên giữa các bản)."""
    for n in names:
        if n in row:
            return _f(row[n])
    return None


def rows_of(body: Any, *keys: str) -> List[dict]:
    """TCBS gói danh sách dưới nhiều khoá khác nhau (listXxx | result | data | value)."""
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    if not isinstance(body, dict):
        return []
    for k in (*keys, "result", "data", "value"):
        v = body.get(k)
        if isinstance(v, list):
            return [r for r in v if isinstance(r, dict)]
    return []


def period_of(row: dict) -> Tuple[Optional[str], Optional[str]]:
    """`{year, quarter}` -> ("2025", "2025-12-31") | ("2026-Q3", "2026-09-30). quarter 5/0/None = cả năm."""
    y, q = row.get("year"), row.get("quarter")
    if not isinstance(y, int) or isinstance(y, bool):
        return None, None
    if q in (1, 2, 3, 4):
        return f"{y}-Q{q}", f"{y}-{_Q_END[q]}"
    return str(y), f"{y}-12-31"


def _by_period(rows: List[dict], build) -> List[dict]:
    out = []
    for r in rows:
        p, fd = period_of(r)
        if p:
            out.append({"period": p, "fiscal_date": fd, **build(r)})
    out.sort(key=lambda x: x["fiscal_date"] or "", reverse=True)
    return out


def _head(symbol: str, **kw) -> dict:
    return {"_source": "tcbs", "symbol": symbol.upper(), **kw}


_EMPTY = ("TCBS trả danh sách rỗng — không phân biệt được 'mã không có ở nguồn' với 'mã có nhưng chưa "
          "có dữ liệu loại này'; kiểm mã bằng /v1/fa/overview hoặc /v1/symbols")


def _empty_note(out: dict, key: str) -> dict:
    """Rỗng thì nói rõ là rỗng và vì sao chưa kết luận được — đừng để consumer hiểu là 'không có gì'."""
    if not out.get(key):
        out.setdefault("meta", {}).setdefault("missing_fields", {})[key] = _EMPTY
    return out


# --------------------------------------------------------------------------- P1-D chuyên ngành
# Mỗi chỉ tiêu: (các tên field khả dĩ của TCBS). Kiểm chứng thật trên VCB 2026-11-13.
_BANK: Dict[str, tuple] = {
    "nim": ("netInterestMargin", "interestMargin"),
    "npl": ("nonPerformingLoans", "badDebtPercentage"),
    "provision_coverage": ("provisionOnNonPerformingLoans", "provisionOnBadDebt"),
    "cir": ("costToIncome",),
    "ldr": ("loanOnDeposit",),
    "credit_growth": ("loanGrowth", "creditGrowth", "LoanGrowth"),
    "write_off_ratio": ("writeoffDebt", "cancelDebt"),
    "non_interest_income_ratio": ("nonInterestOnToi",),
    "pre_provision_on_toi": ("preProvisionOnToi",),
    "post_tax_on_toi": ("postTaxOnToi",),
    "loan_to_assets": ("loanOnAsset",),
    "loan_to_earning_assets": ("loanOnEarnAsset",),
    "deposit_to_earning_assets": ("depositOnEarnAsset",),
    "bad_debt_to_assets": ("badDebtOnAsset",),
    "liquidity_to_liabilities": ("liquidityOnLiability",),
    "equity_to_assets": ("equityOnTotalAsset",),
    "equity_to_loans": ("equityOnLoan",),
    "cost_of_financing": ("costOfFinancing",),
}
_FORM = {"NH": "BANK", "CK": "SECURITIES", "BH": "INSURANCE"}
_WHY_CK = ("TCBS không cấp chỉ tiêu chuyên ngành chứng khoán; cần bóc từ thuyết minh BCTC")
_WHY_BH = ("TCBS không cấp chỉ tiêu chuyên ngành bảo hiểm; cần bóc từ thuyết minh BCTC")
_NA_BY_FORM: Dict[str, Dict[str, str]] = {
    "BANK": {"car": "TCBS không cấp CAR (Basel); chưa có nguồn VN không cần khoá",
             "casa": "TCBS không cấp tỷ lệ CASA; cần bóc từ thuyết minh BCTC"},
    "SECURITIES": {"margin_balance": _WHY_CK, "margin_to_equity": _WHY_CK, "brokerage_market_share": _WHY_CK},
    "INSURANCE": {"combined_ratio": _WHY_BH, "loss_ratio": _WHY_BH, "expense_ratio": _WHY_BH,
                  "solvency_margin": _WHY_BH},
    "NON_FINANCE": {},
}


def company_form(company_type: Any) -> str:
    return _FORM.get(company_type, "NON_FINANCE") if isinstance(company_type, str) else "NON_FINANCE"


def specialized(symbol: str, company_type: Any, period: str, body: Any) -> dict:
    """Chỉ tiêu chuyên ngành theo loại hình. Chỉ NGÂN HÀNG có số ở TCBS; loại khác -> rỗng + lý do."""
    form = company_form(company_type)
    out = _head(symbol, company_form=form, period=period, asof=None, currency=None,
                unit=RATIO_UNIT, metrics=sorted(_BANK) if form == "BANK" else [], periods=[],
                meta={"missing_fields": dict(_NA_BY_FORM[form])})
    if form != "BANK":
        out["meta"]["unavailable_reason"] = (
            f"TCBS chỉ cấp chỉ tiêu chuyên ngành cho ngân hàng; loại hình {form} chưa có nguồn không "
            "cần khoá. Chỉ tiêu chung (roe/roa/margin/đòn bẩy) xem /v1/fa/ratios")
        return out
    ps = _by_period(rows_of(body, "result"),
                    lambda r: {k: _pick(r, *names) for k, names in _BANK.items()})
    out["periods"] = ps
    out["asof"] = ps[0]["fiscal_date"] if ps else None
    if not ps:
        out["meta"]["unavailable_reason"] = "TCBS không trả kỳ nào cho mã này"
    else:  # chỉ tiêu nào nguồn không trả ở MỌI kỳ -> nói rõ, đừng để consumer tưởng là 0
        for k in _BANK:
            if all(p[k] is None for p in ps):
                out["meta"]["missing_fields"][k] = "TCBS không trả chỉ tiêu này cho mã/kỳ đã chọn"
    return out


# --------------------------------------------------------------------------- P2-2/P2-3 quản trị
def governance(symbol: str, ov: Any, officers: Any, holders: Any, subs: Any, audits: Any) -> dict:
    """Ban lãnh đạo + cổ đông lớn + công ty con + đơn vị kiểm toán. Khối nào lỗi -> null + lý do."""
    missing: Dict[str, str] = {}

    def block(v: Any, key: str, norm, *rk: str):
        if isinstance(v, BaseException):
            missing[key] = f"TCBS lỗi khi lấy {key}: {type(v).__name__}: {str(v)[:120]}"
            return None
        rows = [norm(r) for r in rows_of(v, *rk)]
        if not rows:
            missing[key] = "TCBS không trả dòng nào cho mã này"
        return rows

    ov = ov if isinstance(ov, dict) else {}
    issued = _f(ov.get("issueShare"))
    out = _head(symbol, asof=None, currency="VND",
                unit="own_percent dạng 0-1; issued_shares = cổ phiếu; charter_capital = VND",
                exchange=ov.get("exchange"), company_form=company_form(ov.get("companyType")),
                established_year=ov.get("establishedYear"), employees=ov.get("noEmployees"),
                shareholders_count=ov.get("noShareholders"), foreign_percent=_f(ov.get("foreignPercent")),
                website=ov.get("website"),
                issued_shares=issued * 1e6 if issued is not None else None,
                charter_capital=None,
                officers=block(officers, "officers",
                               lambda r: {"name": r.get("name"), "position": r.get("position"),
                                          "own_percent": _f(r.get("ownPercent"))}, "listKeyOfficer"),
                major_shareholders=block(holders, "major_shareholders",
                                         lambda r: {"name": r.get("name"),
                                                    "own_percent": _f(r.get("ownPercent"))}, "listShareHolder"),
                subsidiaries=block(subs, "subsidiaries",
                                   lambda r: {"name": r.get("companyName"),
                                              "own_percent": _f(r.get("ownPercent"))}, "listSubCompany"),
                audit_firms=block(audits, "audit_firms",
                                  lambda r: {"year": r.get("yearReport"), "name": r.get("auditFirmName")},
                                  "listAuditFirm"),
                meta={"missing_fields": missing})
    out["meta"]["missing_fields"]["charter_capital"] = (
        "TCBS không cấp vốn điều lệ; có thể suy từ issued_shares × mệnh giá (thường 10.000 đ/cp) nếu mã "
        "chưa đổi mệnh giá — MDS không tự suy")
    if not issued:
        out["meta"]["missing_fields"]["issued_shares"] = "TCBS không trả số cổ phiếu đã phát hành cho mã này"
    out["meta"]["note"] = ("cổ đông 'Khác' là phần còn lại do nguồn gộp, không phải một pháp nhân; "
                           "danh sách chỉ gồm cổ đông nguồn công bố, không phải toàn bộ cơ cấu")
    return out


def insider_dealing(symbol: str, body: Any) -> dict:
    rows = [{"announce_date": iso_day(r.get("anDate")), "quantity": _f(r.get("quantity")),
             "price": _f(r.get("price")), "ratio": _f(r.get("ratio")),
             "dealing_action_code": r.get("dealingAction"), "dealing_method_code": r.get("dealingMethod")}
            for r in rows_of(body, "listInsiderDealing")]
    ds = [r["announce_date"] for r in rows if r["announce_date"]]
    return _empty_note(_head(symbol, asof=max(ds) if ds else None, currency="VND",
                 unit="quantity = cổ phiếu; price = VND/cổ phiếu; ratio dạng 0-1 (âm = giảm sở hữu)",
                 count=len(rows), deals=rows,
                 meta={"missing_fields": {
                     "side": "TCBS chỉ trả mã dealing_action/dealing_method, không có bảng giải mã công khai "
                             "— đừng đoán mua/bán; dùng dấu của ratio"},
                       "note": "ngày nguồn trả dạng dd/mm/yy, MDS hiểu là 20xx"}), "deals")


# --------------------------------------------------------------------------- P2-4/P2-8 sự kiện & tin
def events(symbol: str, body: Any) -> dict:
    rows = [{"id": r.get("id"), "event_code": r.get("eventCode"), "name": r.get("eventName"),
             "notify_date": iso_day(r.get("notifyDate")), "exercise_date": iso_day(r.get("exerDate")),
             "record_date": iso_day(r.get("regFinalDate")), "ex_rights_date": iso_day(r.get("exRigthDate")),
             "price_at_event": _f(r.get("price")), "price_change_ratio": _f(r.get("priceChangeRatio"))}
            for r in rows_of(body, "listEventNews")]
    ds = [d for r in rows for d in (r["notify_date"],) if d]
    return _empty_note(_head(symbol, asof=max(ds) if ds else None, currency="VND",
                 unit="price_at_event = VND/cổ phiếu; tỷ lệ dạng 0-1",
                 count=len(rows), events=rows,
                 meta={"note": "record_date/ex_rights_date = null là nguồn đánh 1753-01-01 = không áp dụng; "
                               "nội dung đầy đủ ở /v1/fa/events/detail/{id}"}), "events")


def news(symbol: str, body: Any) -> dict:
    rows = [{"id": r.get("id"), "title": r.get("title"), "source": r.get("source"),
             "publish_date": iso_day(r.get("publishDate")), "published_at": r.get("publishDate"),
             "price_at_news": _f(r.get("price")), "price_change_ratio": _f(r.get("priceChangeRatio")),
             "rsi": _f(r.get("rsi")), "rs": _f(r.get("rs"))}
            for r in rows_of(body, "listActivityNews")]
    ds = [r["publish_date"] for r in rows if r["publish_date"]]
    return _empty_note(_head(symbol, asof=max(ds) if ds else None, currency="VND",
                 unit="price_at_news = VND/cổ phiếu; tỷ lệ dạng 0-1; rsi/rs không đơn vị",
                 count=len(rows), news=rows,
                 meta={"note": "tiêu đề/nguồn do TCBS tổng hợp từ công bố của sàn; nội dung đầy đủ ở "
                               "/v1/news/detail/{id}"}), "news")


def detail(body: Any, kind: str) -> dict:
    """Chi tiết 1 tin/sự kiện. `content_html` là HTML THÔ của nguồn (chưa làm sạch)."""
    b = body if isinstance(body, dict) else {}
    date = iso_day(b.get("publishDate")) or iso_day(b.get("notifyDate"))
    return {"_source": "tcbs", "kind": kind, "id": b.get("id"), "symbol": b.get("ticker"),
            "asof": date, "currency": "VND", "unit": "price = VND/cổ phiếu; tỷ lệ dạng 0-1",
            "title": b.get("title") or b.get("eventName"), "event_code": b.get("eventCode"),
            "source_name": b.get("source"), "url": b.get("url"),
            "notify_date": iso_day(b.get("notifyDate")), "exercise_date": iso_day(b.get("exerDate")),
            "record_date": iso_day(b.get("regFinalDate")), "ex_rights_date": iso_day(b.get("exRigthDate")),
            "content_html": b.get("content") or b.get("eventDesc"),
            "price_at_event": _f(b.get("price")), "price_change_ratio": _f(b.get("priceChangeRatio")),
            "meta": {"note": "content_html là HTML thô từ nguồn — làm sạch trước khi hiển thị"}}


# --------------------------------------------------------------------------- P2-5 dòng tiền theo mã
def flow_symbol(symbol: str, body: Any, days: int) -> dict:
    rows = [{"date": iso_day(r.get("dateReport")), "foreign_buy_vol": _f(r.get("foreignBuy")),
             "foreign_sell_vol": _f(r.get("foreignSell")), "net_foreign_vol": _f(r.get("netForeignVol")),
             "acc_net_foreign_vol": _f(r.get("accNetFVol")), "total_vol": _f(r.get("totalVolume")),
             "rs_rank": _f(r.get("rsRank"))}
            for r in rows_of(body, "listVolumeForeignInfoDto")]
    rows = [r for r in rows if r["date"]]
    rows.sort(key=lambda r: r["date"], reverse=True)
    rows = rows[:days] if days else rows
    return _empty_note(_head(symbol, asof=rows[0]["date"] if rows else None, currency=None,
                 unit="khối lượng = cổ phiếu; foreign_sell_vol ÂM theo nguồn nên "
                      "net_foreign_vol = buy + sell; rs_rank 0-100",
                 count=len(rows), days=rows,
                 meta={"missing_fields": {
                     "proprietary_vol": "TCBS không cấp tự doanh theo từng mã; tổng theo sàn/ngành ở "
                                        "/v1/market/investor-classify",
                     "block_vol": "TCBS không cấp khối lượng thoả thuận theo từng mã",
                     "foreign_value": "TCBS chỉ cấp khối lượng, không cấp giá trị mua/bán ngoại theo mã"},
                       "note": "acc_net_foreign_vol là luỹ kế từ đầu chuỗi nguồn trả, không phải từ đầu năm"}), "days")


_GROUPS = {"individual": ("shb", "shs", "shbp", "shsp"),
           "institution": ("wob", "wos", "wobp", "wosp"),
           "foreign_proprietary": ("skb", "sks", "skbp", "sksp")}


def investor_classify(body: Any, scope: dict, days: int) -> dict:
    rows = []
    for r in rows_of(body, "c"):
        d = iso_day(r.get("t"))
        if not d:
            continue
        rows.append({"date": d, "timestamp": r.get("t"),
                     **{g: {"buy": _f(r.get(b)), "sell": _f(r.get(s)),
                            "buy_pct": _f(r.get(bp)), "sell_pct": _f(r.get(sp))}
                        for g, (b, s, bp, sp) in _GROUPS.items()}})
    rows.sort(key=lambda r: r["date"], reverse=True)
    rows = rows[:days] if days else rows
    return {"_source": "tcbs", "scope": scope, "asof": rows[0]["date"] if rows else None,
            "currency": "VND", "unit": "buy/sell = VND; *_pct dạng 0-1 (tổng 3 nhóm ≈ 1)",
            "count": len(rows), "days": rows,
            "meta": {"note": "foreign_proprietary là ngoại + TỰ DOANH gộp theo cách chia của TCBS, không "
                             "phải khối ngoại thuần; chỉ có theo sàn/ngành, KHÔNG theo mã. `timestamp` giữ "
                             "nguyên chuỗi nguồn (dd/mm/yy hh:mm): điểm mới nhất có thể là TRONG PHIÊN, "
                             "chưa chốt ngày",
                     "missing_fields": {
                         "proprietary_only": "TCBS gộp ngoại + tự doanh vào một nhóm, không tách riêng"}}}


# --------------------------------------------------------------------------- chuẩn ngành
_IND_KINDS = {"income": "IncomeStatement", "balance": "BalanceSheet",
              "cashflow": "CashFlow", "ratios": "FinancialRatio"}
_SKIP = ("ticker", "year", "quarter")


def industry_fa(code: str, kind: str, form: str, period: str, body: Any) -> dict:
    """Số liệu TOÀN NGÀNH (TCBS tự gộp). Giữ nguyên tên field của TCBS, chỉ chuẩn hoá kỳ."""
    ps = _by_period(rows_of(body, "result"),
                    lambda r: {k: v for k, v in r.items() if k not in _SKIP})
    return {"_source": "tcbs", "sector": {"code": code, "level": 2}, "kind": kind,
            "company_form": form, "period": period,
            "asof": ps[0]["fiscal_date"] if ps else None, "currency": "VND",
            "unit": RATIO_UNIT if kind == "ratios" else MONEY_UNIT,
            "count": len(ps), "periods": ps,
            "meta": {"note": "tên field giữ theo TCBS (chưa chuẩn hoá sang khoá MDS); đây là số GỘP "
                             "toàn ngành của TCBS, không phải trung bình các mã MDS tự tính",
                     "missing_fields": {} if ps else {
                         "periods": "TCBS không trả kỳ nào cho mã ngành này (kiểm mã ICB L2 ở /v1/sector/list)"}}}


# --------------------------------------------------------------------------- dự phóng & khuyến nghị
def projection(symbol: str, ratio: Any, fin: Any) -> dict:
    """SỐ DỰ PHÓNG của TCBS cho các năm tới -> asof = null (không phải mốc quan sát)."""
    rs = _by_period(rows_of(ratio, "result"), lambda r: {k: v for k, v in r.items() if k not in _SKIP})
    fs = _by_period(rows_of(fin, "result"), lambda r: {k: v for k, v in r.items() if k not in _SKIP})
    return _head(symbol, asof=None, currency="VND", unit=MONEY_UNIT, is_forecast=True,
                 ratios=rs, financials=fs,
                 meta={"note": "DỰ PHÓNG của TCBS, không phải số đã công bố: trích dẫn phải nói rõ là "
                               "dự phóng và nêu nguồn TCBS. MDS không kiểm chứng giả định.",
                       "asof_reason": "chuỗi toàn số dự phóng; nguồn không cấp mốc quan sát"})


_REC = {1: "buy", 2: "sell", 3: "pending_buy", 4: "pending_sell"}


def recommendations(symbol: str, body: Any) -> dict:
    rows = []
    for r in rows_of(body, "listHisRecomItem"):
        d = iso_day(r.get("d") or r.get("publishDate"))
        code = r.get("type") if r.get("type") is not None else r.get("recommend")
        rows.append({"date": d, "recommend_code": code,
                     "recommend": _REC.get(code) if isinstance(code, int) else None,
                     "target_price": _f(r.get("value") if "value" in r else r.get("targetPrice")),
                     "current_price": _f(r.get("currentPrice")), "firm": r.get("firm"),
                     "analyst": r.get("analyst"), "rationale": r.get("reason")})
    rows = [r for r in rows if r["date"]]
    rows.sort(key=lambda r: r["date"], reverse=True)
    return _empty_note(_head(symbol, asof=rows[0]["date"] if rows else None, currency="VND",
                 unit="target_price/current_price = VND/cổ phiếu",
                 count=len(rows), recommendations=rows,
                 meta={"note": "khuyến nghị của CTCK do TCBS tổng hợp — là Ý KIẾN CỦA NGUỒN, không phải "
                               "của MDS; target_price null là nguồn không nêu giá mục tiêu"}), "recommendations")


def peers(symbol: str, same: Any, recommend: Any) -> dict:
    def norm(r: dict) -> dict:
        return {"symbol": r.get("ticker"), "name": r.get("companyName"), "exchange": r.get("exchangeName"),
                "industry": r.get("industryName"), "market_cap": _f(r.get("marketCap")),
                "pe": _f(r.get("pe")), "pb": _f(r.get("pb")), "roe": _f(r.get("roe")),
                "beta": _f(r.get("beta")), "correlation": _f(r.get("correlation")),
                "stock_rating": _f(r.get("stockRating"))}
    missing: Dict[str, str] = {}
    same_rows = [norm(r) for r in rows_of(same, "value")] if not isinstance(same, BaseException) else None
    rec_rows = [norm(r) for r in rows_of(recommend, "value")] if not isinstance(recommend, BaseException) else None
    if same_rows is None:
        missing["same_industry"] = f"TCBS lỗi: {type(same).__name__}"
    if rec_rows is None:
        missing["also_viewed"] = f"TCBS lỗi: {type(recommend).__name__}"
    return _head(symbol, asof=None, currency="VND",
                 unit="market_cap = tỷ VND; roe dạng 0-1; pe/pb/beta = lần; stock_rating thang 1-5",
                 same_industry=same_rows, also_viewed=rec_rows,
                 meta={"missing_fields": missing,
                       "note": "same_industry = cùng ngành theo TCBS; also_viewed = mã nhà đầu tư thường "
                               "xem cùng (hành vi, KHÔNG phải khuyến nghị). Danh sách niêm yết đầy đủ "
                               "theo ICB ở /v1/reference/{mã}/industry"})


# --------------------------------------------------------------------------- kỹ thuật / giá
def rs_rating(symbol: str, body: Any) -> dict:
    rows = [{"date": iso_day(r.get("tradingDate")), "rs_3d": _f(r.get("v3D")), "rs_1m": _f(r.get("v1M")),
             "rs_3m": _f(r.get("v3M")), "rs_1y": _f(r.get("v1Y")), "rs_total": _f(r.get("vTC"))}
            for r in rows_of(body, "data")]
    rows = [r for r in rows if r["date"]]
    rows.sort(key=lambda r: r["date"], reverse=True)
    return _empty_note(_head(symbol, asof=rows[0]["date"] if rows else None, currency=None,
                 unit="RS rating thang 0-100 (càng cao càng mạnh so với thị trường), làm tròn 1 chữ số",
                 count=len(rows), days=rows,
                 meta={"note": "RS là xếp hạng tương đối của TCBS, không phải chỉ báo tự tính của MDS"}), "days")


def price_range(symbol: str, body: Any) -> dict:
    b = body if isinstance(body, dict) else {}
    return _head(symbol, asof=None, currency="VND",
                 unit="giá = VND/cổ phiếu (đồng, KHÔNG phải nghìn); pct dạng 0-1",
                 high_52w=_f(b.get("highestPrice")), low_52w=_f(b.get("lowestPrice")),
                 pct_to_high=_f(b.get("highestPricePercent")), pct_to_low=_f(b.get("lowestPricePercent")),
                 meta={"missing_fields": {"high_date": "TCBS không cấp ngày đạt đỉnh/đáy",
                                          "low_date": "TCBS không cấp ngày đạt đỉnh/đáy"},
                       "note": "khoảng 12 tháng gần nhất theo TCBS; pct so với giá hiện tại của nguồn",
                       "asof_reason": "nguồn không cấp mốc tính"})


def tagged(symbol: str, body: Any, *, unit: Optional[str], currency: Optional[str],
           note: str, asof: Optional[str] = None) -> dict:
    """Passthrough có nhãn: giữ NGUYÊN field của TCBS (chưa chuẩn hoá), chỉ gắn nguồn/đơn vị/ghi chú."""
    payload = body if isinstance(body, dict) else {"data": body}
    return {"_source": "tcbs", "symbol": symbol.upper() if symbol else None, "asof": asof,
            "currency": currency, "unit": unit,
            **{k: v for k, v in payload.items() if k not in ("_source", "symbol", "asof")},
            "meta": {"note": note, "shape": "passthrough: tên field theo TCBS, MDS chưa chuẩn hoá"}}


def dividends_tcbs(symbol: str, body: Any) -> dict:
    rows = [{"exercise_date": iso_day(r.get("exerciseDate")), "fiscal_year": r.get("cashYear"),
             "cash_dividend_pct": _f(r.get("cashDividendPercentage")), "method": r.get("issueMethod")}
            for r in rows_of(body, "listDividendPaymentHis")]
    ds = [r["exercise_date"] for r in rows if r["exercise_date"]]
    return _empty_note(_head(symbol, asof=max(ds) if ds else None, currency=None,
                 unit="cash_dividend_pct dạng 0-1 trên MỆNH GIÁ (0,1 = 10% = 1.000 đ/cp nếu mệnh giá 10.000)",
                 count=len(rows), events=rows,
                 meta={"missing_fields": {
                     "dps_vnd": "TCBS chỉ cấp % trên mệnh giá; quy ra đồng cần mệnh giá của mã",
                     "record_date": "TCBS chỉ cấp ngày thực hiện, không cấp ngày chốt quyền"},
                       "note": "nguồn thứ 2 để đối chiếu /v1/fa/dividends (VNDirect); ngày dạng dd/mm/yy "
                               "được hiểu là 20xx"}), "events")
