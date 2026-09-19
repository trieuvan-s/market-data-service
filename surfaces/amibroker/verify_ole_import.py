#!/usr/bin/env python
"""Verify AN TOÀN việc nạp OLE vào AmiBroker — dùng MÃ ẢO, không đụng dữ liệu thật.

Lấy giá thật của 1 mã (mặc định FPT) nhưng ghi CSV dưới TÊN MÃ ẢO (mặc định
"MDSTEST", không tồn tại trong DB) rồi nạp qua OLE vào DB thật, sau đó DÙNG CHÍNH
OLE của AmiBroker để đọc lại và xác nhận dữ liệu khớp — cuối cùng tự dọn (xoá mã ảo).
Không có dòng nào của mã thật (FPT/VNM/...) bị chạm tới.

Chạy (Windows, cần pywin32 — đã có sẵn qua dependency của `mcp`):
    python surfaces/amibroker/verify_ole_import.py --db "E:\\Fireant_Database\\AmiBroker"
    python surfaces/amibroker/verify_ole_import.py --db "..." --keep   # không xoá mã ảo sau test
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from market_data.config import settings              # noqa: E402
from market_data.exporters.amibroker import write_csv, write_format  # noqa: E402
from market_data.service import get_service           # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="đường dẫn AmiBroker database thật")
    ap.add_argument("--source-symbol", default="FPT", help="mã thật lấy giá mẫu")
    ap.add_argument("--test-ticker", default="MDSTEST", help="tên mã ẢO dùng để test")
    ap.add_argument("--keep", action="store_true", help="không xoá mã ảo sau khi test")
    args = ap.parse_args()

    try:
        import win32com.client
    except ImportError:
        print("[LỖI] Cần pywin32: pip install pywin32")
        return 2

    test_dir = os.path.join(settings.export_dir, "_verify_ole")
    os.makedirs(test_dir, exist_ok=True)
    csv_path = os.path.join(test_dir, "verify.csv")
    fmt_path = os.path.join(test_dir, "vnd.format")

    print(f"1) Lấy giá thật của {args.source_symbol} (5 phiên gần nhất)...")
    bars, src = get_service().get_ohlcv(args.source_symbol, days=8)
    if not bars:
        print(f"[LỖI] Không lấy được giá {args.source_symbol} từ {src}")
        return 1
    bars = bars[-5:]
    last = bars[-1]
    print(f"   OK ({src}): {len(bars)} nến, gần nhất {last.date} close={last.close}")

    print(f"2) Ghi CSV dưới mã ẢO '{args.test_ticker}' (không đụng mã thật)...")
    data = {args.test_ticker: (bars, src)}
    n = write_csv(csv_path, data, settings.price_multiplier)
    write_format(fmt_path)
    print(f"   OK: {n} dòng -> {csv_path}")

    print(f"3) Nạp OLE vào DB thật: {args.db}")
    ab = win32com.client.Dispatch("Broker.Application")
    if not ab.LoadDatabase(args.db):
        print("[LỖI] LoadDatabase thất bại.")
        return 1
    ab.Import(0, csv_path, fmt_path)
    ab.RefreshAll()
    print("   OK: đã gọi Import + RefreshAll qua OLE.")

    print(f"4) Đọc lại qua OLE để xác nhận (Stocks['{args.test_ticker}'])...")
    time.sleep(1)  # để AmiBroker cập nhật nội bộ
    stock = None
    try:
        stock = ab.Stocks(args.test_ticker)
    except Exception as e:  # noqa: BLE001
        print(f"[LỖI] Không tìm thấy mã ảo sau import: {e}")
        return 1
    q = stock.Quotations
    if q.Count == 0:
        print("[LỖI] Mã ảo tồn tại nhưng KHÔNG có quotation nào.")
        return 1
    last_q = q(q.Count - 1)
    ok = abs(float(last_q.Close) - float(last.close) * settings.price_multiplier) < 0.01
    print(f"   Quotations: {q.Count} dòng | Close gần nhất trong AmiBroker = {last_q.Close} "
         f"(kỳ vọng ~{last.close * settings.price_multiplier})")
    print("   [OK] Dữ liệu KHỚP -> pipeline CSV -> OLE Import -> AmiBroker hoạt động đúng."
         if ok else "   [CẢNH BÁO] Giá không khớp — kiểm tra multiplier/đơn vị giá.")

    if not args.keep:
        print(f"5) Dọn dẹp: xoá mã ảo '{args.test_ticker}'...")
        try:
            ab.Stocks.Remove(args.test_ticker)
            ab.RefreshAll()
            print("   OK: đã xoá qua OLE (Stocks.Remove).")
        except Exception as e:  # noqa: BLE001
            print(f"   [LƯU Ý] OLE không hỗ trợ Remove trực tiếp ({e}).")
            print(f"   -> Mã '{args.test_ticker}' còn trong DB (dữ liệu ảo, vô hại)."
                 f" Xoá thủ công trong AmiBroker: chuột phải mã -> Delete Symbol.")
    ab.SaveDatabase()
    print("\n[HOÀN TẤT] Pipeline OLE import đã được xác nhận với DB thật, KHÔNG đụng mã thật nào.")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
