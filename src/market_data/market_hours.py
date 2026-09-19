"""Cổng giờ giao dịch TTCK Việt Nam — dùng để gate vòng lặp poll của EOD live daemon.

GIẢ ĐỊNH QUAN TRỌNG: hàm dùng `datetime.now()` (giờ hệ thống local), tức server phải
chạy ở múi giờ Việt Nam (UTC+7) hoặc bạn tự set TZ hệ điều hành thành Asia/Ho_Chi_Minh.
Deploy ở server múi giờ khác mà không chỉnh TZ sẽ làm sai lệch cổng giờ.

Giới hạn đã biết: KHÔNG có lịch nghỉ lễ TTCK VN (chỉ loại thứ 7/CN). Ngày lễ vẫn coi là
"ngày giao dịch" -> daemon sẽ poll nhưng nguồn dữ liệu (VNDirect/SSI) không có phiên mới nên
chỉ lặp lại giá hôm trước, không gây hại, chỉ tốn vài lần gọi API thừa.
"""
from __future__ import annotations

import datetime as dt
from typing import List, Tuple

from .config import settings


def _parse_hm(s: str) -> Tuple[int, int]:
    h, m = s.split(":")
    return int(h), int(m)


def is_trading_day(now: dt.datetime) -> bool:
    """Thứ 2 - Thứ 6. Không loại trừ ngày lễ VN (xem giới hạn ở docstring module)."""
    return now.weekday() < 5  # 0=Mon .. 4=Fri


def session_windows(now: dt.datetime) -> List[Tuple[dt.datetime, dt.datetime]]:
    """Các khung giờ giao dịch trong ngày `now` (buổi sáng + buổi chiều, gộp ATC)."""
    d = now.date()
    o1h, o1m = _parse_hm(settings.eod_morning_open)
    c1h, c1m = _parse_hm(settings.eod_morning_close)
    o2h, o2m = _parse_hm(settings.eod_afternoon_open)
    c2h, c2m = _parse_hm(settings.eod_afternoon_close)
    return [
        (dt.datetime(d.year, d.month, d.day, o1h, o1m), dt.datetime(d.year, d.month, d.day, c1h, c1m)),
        (dt.datetime(d.year, d.month, d.day, o2h, o2m), dt.datetime(d.year, d.month, d.day, c2h, c2m)),
    ]


def is_market_open(now: dt.datetime = None) -> bool:  # type: ignore[assignment]
    """True nếu đang trong phiên giao dịch (sáng hoặc chiều+ATC) của một ngày trong tuần."""
    now = now or dt.datetime.now()
    if not is_trading_day(now):
        return False
    return any(start <= now <= end for start, end in session_windows(now))


def seconds_until_next_open(now: dt.datetime = None) -> int:  # type: ignore[assignment]
    """Số giây tới lần mở cửa kế tiếp (dùng để daemon ngủ dài khi thị trường đóng cửa)."""
    now = now or dt.datetime.now()
    for offset in range(0, 8):  # quét tối đa 1 tuần tới
        day = now + dt.timedelta(days=offset)
        if not is_trading_day(day):
            continue
        for start, _end in session_windows(day):
            if start > now:
                return max(1, int((start - now).total_seconds()))
    return 3600  # fallback, không nên tới đây
