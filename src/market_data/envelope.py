"""P0-C: MỌI response JSON của /v1/* có `source`, `asof`, `currency`, `unit` ở cấp cao nhất.

Nguyên tắc (đã chốt với consumer stock-research-platform):
- CHỈ THÊM, không đè: trường đã có trong response giữ nguyên (FA đã có currency/unit/asof riêng).
- `asof` = mốc của DỮ LIỆU (ngày giao dịch / kỳ báo cáo / ngày nguồn cập nhật), suy ra từ chính nội dung
  response, KHÔNG BAO GIỜ là ngày gọi API. Không suy ra được -> `asof: null` + `asof_note` (không đoán).
- `currency`/`unit`: tra theo họ endpoint (bảng _RULES). Cái nào không xác định chắc chắn -> null, không bịa.
- `price_unit_vnd` (chỉ endpoint giá VN): 1 đơn vị giá trong response = bao nhiêu đồng. Chống sai 1000 lần:
  /v1/ohlcv|indicators = nghìn đồng (1000), /v1/market|sector (leaders, heatmap...) = đồng (1).
- `money_unit_vnd` (endpoint BCTC/dự phóng lấy từ TCBS): 1 đơn vị khoản mục tiền = bao nhiêu đồng.
  Chống sai 1e9 lần: TCBS trả **tỷ VND** (1e9), VNDirect trả **đồng** (tự khai unit trong payload).
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")
_PERIOD = re.compile(r"^\d{4}(-\d{2})?$")           # 2025 | 2025-09 (dữ liệu theo kỳ: WB/IMF)
_DATE_KEYS = ("asof", "date", "time", "record_date", "fmi_date", "filingDate", "end")
_OWN_KEYS = _DATE_KEYS + ("period",)                 # `period` chỉ nhận khi là ngày (leaders), nhãn như "quarter" bị loại


def _norm(x: Any) -> Optional[str]:
    if not isinstance(x, str):
        return None
    if _ISO_DAY.match(x):
        return x[:10]
    return x if _PERIOD.match(x) else None


def _own_date(rec: dict, keys=_OWN_KEYS) -> Optional[str]:
    for k in keys:
        d = _norm(rec.get(k))
        if d:
            return d
    return None


def _asof(obj: Any, depth: int = 0) -> Optional[str]:
    """Danh sách -> mốc MỚI NHẤT của các dòng; nhóm nhiều khối -> mốc CŨ NHẤT trong các khối (thận trọng:
    không báo mới hơn khối chậm nhất)."""
    if depth > 4:
        return None
    if isinstance(obj, list):
        ds = [d for d in (_own_date(r) for r in obj if isinstance(r, dict)) if d]
        return max(ds) if ds else None
    if isinstance(obj, dict):
        d = _own_date(obj)
        if d:
            return d
        lat = obj.get("latest")
        if isinstance(lat, dict) and _own_date(lat):
            return _own_date(lat)
        ch = [_asof(v, depth + 1) for v in obj.values() if isinstance(v, (dict, list))]
        ch = [c for c in ch if c]
        return min(ch) if ch else None
    return None


_FA_ROWS = re.compile(r"^/v1/fa/(ratios|income|balance|cashflow-analyze|cashflow|asset-structure)/")
_Q_END = ("03-31", "06-30", "09-30", "12-31")
_PERIOD_NOTE = ("suy từ năm/quý của kỳ báo cáo mới nhất (nguồn không cấp ngày; giả định năm tài chính = "
                "năm dương lịch, quarter 5/null = cả năm)")


def _period_asof(d: dict) -> Optional[str]:
    """BCTC TCBS: dòng {year, quarter} không có ngày -> mốc cuối kỳ mới nhất (có kèm asof_note nói rõ)."""
    rows = d.get("result")
    ends = []
    for r in rows if isinstance(rows, list) else []:
        y, q = (r.get("year"), r.get("quarter")) if isinstance(r, dict) else (None, None)
        if isinstance(y, int) and not isinstance(y, bool):
            if q in (1, 2, 3, 4):
                ends.append(f"{y}-{_Q_END[q - 1]}")
            elif q in (0, 5, None):
                ends.append(f"{y}-12-31")
    return max(ends) if ends else None


def _children_sources(d: dict) -> Optional[str]:
    """Response ghép nhiều nguồn (vd /world/snapshot): gom `source` của các khối con."""
    seen: List[str] = []

    def walk(o: Any, depth: int) -> None:
        if depth > 3 or not isinstance(o, dict):
            return
        s = o.get("source") or o.get("_source")           # FA/market dùng `_source`, world dùng `source`
        if isinstance(s, str) and s not in seen:
            seen.append(s)
        for v in o.values():
            walk(v, depth + 1)

    for v in d.values():
        walk(v, 1)
    return "+".join(seen) or None


# ---- đơn vị theo họ endpoint ------------------------------------------------------------------
_VN_PX_UNIT = "nghìn VND mỗi cổ phiếu (50.8 = 50.800 đ); volume = cổ phiếu"
_MK_VND = "VND (đồng; giá cổ phiếu tính bằng đồng, KHÔNG phải nghìn)"
_MULTI_CCY = "mỗi mục có currency riêng — đọc currency của từng mục, không cộng gộp khác tiền tệ"
_VN_PX_SRC = ("vndirect", "ssi")                     # hai nguồn OHLCV đã kiểm chứng cùng thang nghìn đồng
_FA_PX_SRC = ("vnstock", "vndirect")                 # nguồn FA đã kiểm chứng giá/vốn hoá bằng đồng


def _ok(*srcs: str) -> Callable[[dict, str], bool]:
    return lambda d, src: src in srcs


def _ccy_from_unit(d: dict) -> Optional[str]:
    u = d.get("unit")
    return u if isinstance(u, str) and re.fullmatch(r"[A-Z]{3}", u) else None


# (regex path, điều kiện áp dụng, {currency, unit, price_unit_vnd, source mặc định, catalog})
_TCBS_FA_UNIT = ("tỷ VND (1 = 1.000.000.000 đ) cho khoản mục tiền; tỷ lệ/tăng trưởng dạng 0-1; "
                 "eps/bvps = VND/cổ phiếu; pe/pb/lần che phủ = lần")
_BILLION = 1_000_000_000

_RULES: List[tuple] = [
    # --- TCBS mở rộng (2026-11-13): dự phóng không có mốc quan sát; nguồn không cấp ngày cập nhật ---
    (r"^/v1/fa/projection/", None,
     {"money_unit_vnd": _BILLION, "currency": "VND", "unit": _TCBS_FA_UNIT,
      "no_asof": "toàn bộ là số DỰ PHÓNG của TCBS cho các năm tới, không phải mốc quan sát — đừng gắn ngày"}),
    (r"^/v1/fa/(governance|company|peers|price-range)/", None,
     {"no_asof": "nguồn không cấp ngày cập nhật cho dữ liệu này (cơ cấu sở hữu/mô tả/so sánh)"}),
    (r"^/v1/fa/(ratios|income|balance|cashflow)/", _ok("tcbs"),
     {"currency": "VND", "money_unit_vnd": _BILLION, "unit": _TCBS_FA_UNIT}),
    (r"^/v1/fa/(asset-structure|cashflow-analyze)/|^/v1/sector/[^/]+/fa/(income|balance|cashflow)$", None,
     {"money_unit_vnd": _BILLION}),
    # TCBS precomputed: giá/SMA/BB bằng ĐỒNG (FPT close 49550 = 49.550 đ), khác thang nghìn đồng của bản mặc định
    (r"^/v1/indicators/", _ok("tcbs"),
     {"currency": "VND", "price_unit_vnd": 1,
      "unit": "VND (đồng) cho close/SMA/BB — KHÔNG phải nghìn như bản tự tính; RSI/ADX/Stoch không đơn vị; MACD theo nguồn"}),
    (r"^/v1/(ohlcv|data|intraday)\b", _ok(*_VN_PX_SRC),
     {"currency": "VND", "unit": _VN_PX_UNIT, "price_unit_vnd": 1000}),
    (r"^/v1/indicators/", _ok(*_VN_PX_SRC),
     {"currency": "VND", "price_unit_vnd": 1000,
      "unit": "nghìn VND cho close/MA/EMA/BB/ATR/MACD; RSI/ADX/Stoch không đơn vị; vol_avg20 = cổ phiếu"}),
    (r"^/v1/fa/overview/", _ok(*_FA_PX_SRC),
     {"currency": "VND", "unit": "VND (đồng; giá, vốn hoá, số cổ phiếu theo nguồn)", "price_unit_vnd": 1}),
    (r"^/v1/market/overview$", None,
     {"currency": "VND", "price_unit_vnd": 1,
      "unit": _MK_VND + "; tỷ lệ dạng 0-1; chỉ số dạng điểm"}),
    (r"^/v1/(market|sector/[^/]+)/(leaders|heatmap)$", None,
     {"currency": "VND", "unit": _MK_VND, "price_unit_vnd": 1}),
    (r"^/v1/market/(foreign|flow)$|^/v1/sector/[^/]+/(foreign|flow)$", None,
     {"currency": "VND", "unit": "VND (đồng)"}),
    (r"^/v1/sector/overview$", None, {"currency": "VND", "unit": "VND (đồng); fmi/tỷ lệ dạng 0-1"}),
    (r"^/v1/(market|sector/[^/]+)/breadth$", None,
     {"currency": None, "unit": "số mã (advancing/declining/unchanged); adv_ratio dạng 0-1"}),
    (r"^/v1/(market|sector/[^/]+)/index$", None,
     {"currency": None, "unit": "điểm chỉ số (tự dựng khi derived); volume = cổ phiếu"}),
    (r"^/v1/sector/money-flow$", None, {"currency": None, "unit": "FMI: tỷ trọng dạng 0-1"}),
    (r"^/v1/fa/(ratios|income|balance|cashflow)$", None, {"currency": None, "unit": "xem unit/currency của từng mã trong data"}),
    (r"^/v1/vn/macro$", None, {"catalog": True, "currency": None, "unit": "danh mục chỉ tiêu"}),
    (r"^/v1/vn/macro/", None, {"currency": None, "unit": "theo chỉ tiêu và cột của nguồn vnstock (chưa chuẩn hoá)"}),
    (r"^/v1/reference/", None, {"catalog": True, "currency": None, "unit": "danh mục phân ngành/niêm yết (không có đại lượng)"}),
    (r"^/v1/sector/list$", None, {"catalog": True, "source": "mds:catalog"}),
    (r"^/v1/symbols$", None, {"catalog": True, "source": "mds:symbols"}),
    (r"^/v1/world/markets$", None, {"catalog": True, "source": "mds:catalog"}),
    (r"^/v1/policy/catalog$", None, {"catalog": True, "source": "mds:catalog"}),
    (r"^/v1/world/(indices|fx|quotes|snapshot)$", None, {"currency": None, "unit": _MULTI_CCY}),
    (r"^/v1/world/(ohlcv|quote|indicators)/", None,
     {"unit": "giá theo currency (tiền tệ niêm yết của mã); volume = đơn vị giao dịch của sàn"}),
    (r"^/v1/world/crypto$", None, {"unit": "tiền tệ định giá = currency; *_market_cap cùng tiền tệ; *_24h_change là %"}),
    (r"^/v1/policy/us/treasury-rates$", None, {"currency": "USD", "unit": "% mỗi năm (avg_interest_rate_amt)"}),
    (r"^/v1/policy/us/debt$", None, {"currency": "USD", "unit": "USD (đồng USD, không phải triệu/tỷ)"}),
    (r"^/v1/policy/us/fred/", None,
     {"currency": None, "unit": "đơn vị theo định nghĩa series FRED (series_id); chưa chuẩn hoá"}),
    (r"^/v1/policy/imf$", None,
     {"currency": None, "unit": "đơn vị theo chỉ tiêu IMF (xem indicator và /v1/policy/catalog); chưa chuẩn hoá",
      "no_asof": "chuỗi IMF gồm cả số dự phóng tới năm cuối; nguồn không đánh dấu mốc quan sát cuối — MDS không suy đoán"}),
    (r"^/v1/policy/macro$", None,
     {"currency": None, "unit": "đơn vị theo chỉ tiêu (xem indicator/indicator_name và /v1/policy/catalog); chưa chuẩn hoá"}),
    (r"^/v1/policy/ecb$", None, {"currency": None, "unit": "theo flow/key SDMX (EXR = đơn vị ngoại tệ mỗi 1 EUR)"}),
]


def _rule(path: str, d: dict, src: Optional[str]) -> Dict[str, Any]:
    for pat, cond, vals in _RULES:
        if re.search(pat, path):
            if cond is None or cond(d, src or ""):
                return vals
            # đúng họ nhưng nguồn lạ: thử luật sau (vd indicators theo nguồn), hết luật -> không khẳng định đơn vị
    return {}


def stamp(path: str, d: Any) -> Any:
    """Trả về bản đã gắn envelope (không sửa d tại chỗ). Không phải dict -> trả nguyên."""
    if not isinstance(d, dict):
        return d
    src = d.get("source") if d.get("source") is not None else d.get("_source")
    rule = _rule(path, d, src if isinstance(src, str) else None)
    if src is None:
        src = rule.get("source") or _children_sources(d)
    asof = _norm(d.get("asof")) or (None if rule.get("catalog") or rule.get("no_asof") else _asof(d))
    currency = d["currency"] if d.get("currency") else (rule.get("currency") if "currency" in rule
                                                         else _ccy_from_unit(d))
    unit = d["unit"] if d.get("unit") else rule.get("unit")
    derived_note = None
    if asof is None and _FA_ROWS.search(path):
        asof = _period_asof(d)
        derived_note = _PERIOD_NOTE if asof else None
    head: Dict[str, Any] = {"source": src, "asof": asof, "currency": currency, "unit": unit}
    for k in ("price_unit_vnd", "money_unit_vnd"):
        if k in rule:
            head[k] = rule[k]
    if derived_note:
        head["asof_note"] = derived_note
    if asof is None:
        head["asof_note"] = ("danh mục tĩnh, không gắn ngày dữ liệu" if rule.get("catalog")
                             else rule.get("no_asof")
                             or "nguồn không cung cấp ngày của dữ liệu; MDS không suy đoán")
    out = dict(head)
    for k, v in d.items():
        if k not in head:
            out[k] = v
    if src is not None:                                # alias: consumer FA/market đọc `_source`, world đọc `source`
        out["_source"] = src
    return out
