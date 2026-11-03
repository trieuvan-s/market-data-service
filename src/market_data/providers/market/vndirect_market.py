"""Nguồn dữ liệu thị trường/ngành toàn thị trường — thay TCBS MCP (đã bị Cloudflare chặn).

Mọi thứ dựng từ API công khai, không cần đăng nhập, mỗi NGÀY chỉ tốn 3 request cho cả
~1.500 mã (đã kiểm chứng 2026-10-31):

  stock_prices  ?q=date:D                      giá/khối lượng/giá trị GD cả thị trường
  foreigns      ?q=tradingDate:D               mua/bán/ròng khối ngoại từng mã
  ratios        ?q=itemCode:51003~reportDate:D vốn hoá từng mã (MARKETCAP)
  industry_classification                      phân ngành ICB (cấp 2 = mã 4 số, trùng TCBS)
  dchart/history                               chỉ số VNINDEX/HNX/UPCOM/VN30/HNX30 + lịch GD
  iboard-query.ssi /stock/group/{VN30|HNX30}   thành phần rổ

Ngày đã đóng cửa là bất biến -> ghi đĩa một lần (cache_dir/YYYY-MM-DD.json), lần sau không
gọi mạng. Ngày hôm nay chỉ giữ trong RAM với TTL ngắn.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

import requests

log = logging.getLogger("mds.market")

FINFO = "https://api-finfo.vndirect.com.vn/v4"
DCHART = "https://dchart-api.vndirect.com.vn/dchart/history"
SSI_GROUP = "https://iboard-query.ssi.com.vn/stock/group/{}"
_UA = "market-data-service/0.1 (+market-data gateway)"

# tên mã chỉ số trên dchart (đã đo thật; HNX/UPCOM KHÔNG có hậu tố INDEX)
INDEX_SYMBOL = {"HOSE": "VNINDEX", "HNX": "HNX", "UPCOM": "UPCOM", "VN30": "VN30",
                "HNX30": "HNX30"}
_MIN_ROWS = 500      # ít hơn thế = ngày chưa có dữ liệu / API trả thiếu -> không tin
_REQ_TIMEOUT = 40


class VNDirectMarketSource:
    """Một mã trong một ngày (rows[mã]): fl(sàn) b(giá tham chiếu) c(đóng cửa) v(GTGD)
    q(KLGD) f(ngoại ròng, VND; None nếu thiếu) m(vốn hoá VND; None nếu thiếu). Giá: nghìn đồng."""

    def __init__(self, cache_dir: str | Path, today_ttl: int = 60,
                 session: Optional[requests.Session] = None) -> None:
        self.dir = Path(cache_dir)
        self.today_ttl = today_ttl
        self._s = session or requests.Session()
        # KHÔNG đặt Accept: dchart trả 406 nếu Accept là application/json (đã đo thật)
        self._s.headers.update({"User-Agent": _UA})
        self._lock = threading.Lock()
        self._mem: dict[str, tuple[float, dict]] = {}
        self._static: dict[str, tuple[float, Any]] = {}

    # ------------------------------------------------------------------ http
    def _get(self, url: str, params: Optional[dict] = None) -> Any:
        last: Optional[Exception] = None
        for attempt in range(3):
            try:
                r = self._s.get(url, params=params, timeout=_REQ_TIMEOUT)
                if r.status_code == 200:
                    return r.json()
                last = RuntimeError(f"HTTP {r.status_code} {url}")
            except (requests.RequestException, ValueError) as e:
                last = e
            time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"không lấy được {url}: {last}")

    def _rows(self, path: str, q: str) -> list[dict]:
        return self._get(f"{FINFO}/{path}", {"q": q, "size": 5000}).get("data") or []

    def _static_cached(self, key: str, ttl: float, fn) -> Any:
        with self._lock:
            hit = self._static.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
        val = fn()
        with self._lock:
            self._static[key] = (time.time(), val)
        return val

    # --------------------------------------------------------------- lịch GD
    def trading_days(self, n: int) -> list[str]:
        """n phiên gần nhất (ISO), lấy từ nến ngày VNINDEX — chính là lịch giao dịch."""
        def load() -> list[str]:
            to = int(time.time()) + 86400
            j = self._get(DCHART, {"symbol": "VNINDEX", "resolution": "1D",
                                   "from": to - 86400 * 800, "to": to})
            return [datetime.fromtimestamp(t, timezone.utc).date().isoformat()
                    for t in (j.get("t") or [])]
        days = self._static_cached("calendar", 300, load)
        return days[-n:] if n > 0 else days

    # ------------------------------------------------------------ dữ liệu ngày
    def _fetch_day(self, d: str) -> Optional[dict]:
        prices = [p for p in self._rows("stock_prices", f"date:{d}") if p.get("type") == "STOCK"]
        if len(prices) < _MIN_ROWS:
            return None
        foreign = {x["code"]: x.get("netVal") for x in self._rows("foreigns", f"tradingDate:{d}")}
        caps = {x["code"]: x.get("value")
                for x in self._rows("ratios", f"itemCode:51003~reportDate:{d}")
                if x.get("group") == "STOCK"}
        rows = {}
        for p in prices:
            c = p["code"]
            rows[c] = {"fl": p.get("floor"), "b": p.get("basicPrice"), "c": p.get("close"),
                       "v": (p.get("nmValue") or 0) + (p.get("ptValue") or 0),
                       "q": (p.get("nmVolume") or 0) + (p.get("ptVolume") or 0),
                       "f": foreign.get(c), "m": caps.get(c)}
        # ngoại/vốn hoá có thể về chậm hơn giá -> ngày chưa đủ thì đừng đóng băng
        complete = len(foreign) >= _MIN_ROWS and len(caps) >= _MIN_ROWS
        return {"date": d, "complete": complete, "rows": rows}

    def day(self, d: str) -> Optional[dict]:
        """{date, complete, rows:{mã: Row}} hoặc None nếu ngày đó chưa có dữ liệu."""
        today = date.today().isoformat()
        path = self.dir / f"{d}.json"
        if d < today and path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("cache hỏng %s — tải lại", path)
        with self._lock:
            hit = self._mem.get(d)
            if hit and time.time() - hit[0] < self.today_ttl:
                return hit[1]
        data = self._fetch_day(d)
        if data is None:
            return None
        if d < today and data["complete"]:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                           encoding="utf-8")
            tmp.replace(path)  # ghi nguyên tử: crash giữa chừng không để lại file nửa vời
        else:
            with self._lock:
                self._mem[d] = (time.time(), data)
        return data

    def days(self, ds: list[str]) -> list[dict]:
        """Nhiều ngày song song (chỉ ngày thiếu cache mới tốn mạng). Bỏ ngày không có dữ liệu."""
        with ThreadPoolExecutor(max_workers=6) as ex:
            out = list(ex.map(self.day, ds))
        return [x for x in out if x]

    # -------------------------------------------------------------- tĩnh/rổ
    def industries(self) -> dict[str, dict]:
        """{mã ICB cấp 2: {name, symbols:set}} — cùng hệ mã 4 số với TCBS."""
        def load() -> dict:
            out = {}
            for x in self._get(f"{FINFO}/industry_classification", {"size": 500}).get("data") or []:
                if str(x.get("industryLevel")) == "2":
                    out[x["industryCode"]] = {
                        "name": (x.get("vietnameseName") or "").strip(),
                        "symbols": {s for s in (x.get("codeList") or "").split(",") if s}}
            return out
        return self._static_cached("industries", 86400, load)

    def members(self, group: str) -> set[str]:
        """Thành phần rổ VN30/HNX30 (SSI)."""
        def load() -> set[str]:
            j = self._get(SSI_GROUP.format(group))
            return {x["stockSymbol"] for x in j.get("data") or [] if x.get("stockSymbol")}
        return self._static_cached(f"group:{group}", 6 * 3600, load)

    def index_series(self, exchange: str, n: int) -> list[dict]:
        """Chỉ số sàn/rổ theo ngày: [{date, index, volume}]."""
        sym = INDEX_SYMBOL[exchange]
        to = int(time.time()) + 86400
        j = self._get(DCHART, {"symbol": sym, "resolution": "1D",
                               "from": to - 86400 * max(n * 2 + 10, 40), "to": to})
        rows = [{"date": datetime.fromtimestamp(t, timezone.utc).date().isoformat(),
                 "index": c, "volume": v}
                for t, c, v in zip(j.get("t") or [], j.get("c") or [], j.get("v") or [])]
        return rows[-n:] if n > 0 else rows
