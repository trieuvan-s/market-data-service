#!/usr/bin/env python
"""Ⓐ EOD live daemon — thay thế vai trò "luồng EOD" của FireAnt Metakit.

Khác với `fetch_to_csv.py` (chạy 1 lần), file này CHẠY NỀN LIÊN TỤC: trong giờ giao
dịch, poll giá mỗi `MDS_EOD_POLL_INTERVAL` giây để cập nhật CÂY NẾN NGÀY đang hình
thành (O/H/L/C/V theo giá hiện tại) — KHÔNG có dữ liệu tick — rồi tự nạp vào AmiBroker
qua OLE. Ngoài giờ giao dịch, daemon ngủ và tự kiểm tra định kỳ tới khi mở cửa lại.

Chạy:
    python surfaces/amibroker/eod_live_daemon.py                  # chạy nền theo giờ TT
    python surfaces/amibroker/eod_live_daemon.py --once            # ép chạy 1 vòng ngay (test/thủ công)
    python surfaces/amibroker/eod_live_daemon.py --once --ignore-market-hours
    python surfaces/amibroker/eod_live_daemon.py --only FPT,VNM --once

Dừng: Ctrl+C (foreground) hoặc dùng stop_eod_daemon.ps1 (khi chạy nền qua start_eod_daemon.ps1).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from market_data.config import settings          # noqa: E402
from market_data.exporters.amibroker import write_csv, write_format  # noqa: E402
from market_data.market_hours import is_market_open, seconds_until_next_open  # noqa: E402
from market_data.service import get_service       # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
_CSV_PATH = os.path.join(settings.export_dir, "amibroker_import.csv")
_FMT_PATH = os.path.join(settings.export_dir, "vnd.format")
# import_amibroker.js là tài nguyên ĐÓNG GÓI SẴN (chỉ đọc). Khi build .exe (PyInstaller),
# __file__ trỏ vào _internal (nơi --add-data giải nén), KHÁC thư mục chứa .exe — dùng
# sys._MEIPASS khi frozen để tìm đúng chỗ (đã xác nhận thực nghiệm _HERE sai khi frozen).
if getattr(sys, "frozen", False):
    _JS_PATH = os.path.join(getattr(sys, "_MEIPASS", _HERE), "import_amibroker.js")
else:
    _JS_PATH = os.path.join(_HERE, "import_amibroker.js")


def log(msg: str) -> None:
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def run_cycle(symbols, days: int, auto_import: bool, db_path: str) -> bool:
    """Một vòng: kéo giá -> ghi CSV -> (tuỳ chọn) nạp AmiBroker. Trả True nếu có dữ liệu."""
    svc = get_service()
    t0 = time.time()
    data = svc.get_many(symbols, days=days)
    ok = sum(1 for b, _ in data.values() if b)
    err = sum(1 for b, s in data.values() if not b and s == "ERR")
    n_rows = write_csv(_CSV_PATH, data, settings.price_multiplier)
    write_format(_FMT_PATH)
    log(f"fetch: {ok}/{len(symbols)} mã có data ({err} lỗi mạng), {n_rows} dòng, "
        f"{time.time()-t0:.1f}s")

    if not n_rows:
        log("KHÔNG có dữ liệu nào -> bỏ qua nạp AmiBroker vòng này")
        return False

    if auto_import:
        args = ["cscript", "//nologo", _JS_PATH]
        if db_path:
            args.append(db_path)
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=120)
            tail = (r.stdout or r.stderr or "").strip().splitlines()
            last = tail[-1] if tail else ""
            if r.returncode == 0:
                log(f"import AmiBroker OK: {last}")
            else:
                log(f"[LỖI] import AmiBroker (rc={r.returncode}): {last}")
        except Exception as e:  # noqa: BLE001
            log(f"[LỖI] không chạy được cscript: {type(e).__name__}: {e}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Ⓐ EOD live daemon (poll trong phiên)")
    ap.add_argument("--only", default="", help="chỉ các mã này (test), phẩy ngăn cách")
    ap.add_argument("--limit", type=int, default=0, help="giới hạn số mã đầu (test)")
    ap.add_argument("--days", type=int, default=settings.eod_days)
    ap.add_argument("--once", action="store_true", help="chạy đúng 1 vòng rồi thoát")
    ap.add_argument("--ignore-market-hours", action="store_true",
                    help="bỏ qua cổng giờ giao dịch (dùng với --once để test thủ công)")
    ap.add_argument("--auto-import", type=int, default=int(settings.eod_auto_import))
    ap.add_argument("--db", default=settings.eod_amibroker_db)
    args = ap.parse_args()

    svc = get_service()
    if args.only:
        symbols = [s.strip().upper() for s in args.only.split(",") if s.strip()]
    else:
        symbols = svc.symbols()
    if args.limit:
        symbols = symbols[:args.limit]
    if not symbols:
        log("Không có mã nào để chạy."); return 2

    log(f"Ⓐ EOD live daemon khởi động | {len(symbols)} mã | poll={settings.eod_poll_interval}s "
        f"| phiên {settings.eod_morning_open}-{settings.eod_morning_close} & "
        f"{settings.eod_afternoon_open}-{settings.eod_afternoon_close} "
        f"| auto_import={bool(args.auto_import)}")

    if args.once:
        open_now = args.ignore_market_hours or is_market_open()
        if not open_now:
            log("Thị trường đang ĐÓNG cửa (dùng --ignore-market-hours để ép chạy).")
            return 0
        ok = run_cycle(symbols, args.days, bool(args.auto_import), args.db)
        return 0 if ok else 1

    consecutive_errors = 0
    while True:
        try:
            if is_market_open():
                run_cycle(symbols, args.days, bool(args.auto_import), args.db)
                consecutive_errors = 0
                time.sleep(settings.eod_poll_interval)
            else:
                wait = min(settings.eod_idle_check, seconds_until_next_open())
                log(f"Thị trường đóng cửa. Ngủ {wait}s rồi kiểm tra lại...")
                time.sleep(max(1, wait))
        except KeyboardInterrupt:
            log("Nhận Ctrl+C — dừng daemon.")
            return 0
        except Exception as e:  # noqa: BLE001 - không để 1 lỗi làm chết vòng lặp
            consecutive_errors += 1
            log(f"[LỖI vòng lặp] {type(e).__name__}: {e} (lỗi liên tiếp: {consecutive_errors})")
            time.sleep(min(300, settings.eod_poll_interval * consecutive_errors))


if __name__ == "__main__":
    raise SystemExit(main())
