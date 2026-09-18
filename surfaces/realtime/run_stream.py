#!/usr/bin/env python
"""Surface: realtime (cho trading bot phái sinh VN30 / tài sản số).

TRẠNG THÁI: STUB — provider realtime (SSI FastConnect / DNSE) đã có khung trong
`market_data.realtime` nhưng CẦN API KEY mới chạy thật. File này minh hoạ cách một
bot lấy nến/giá trong phiên qua router; chưa có key sẽ báo RealtimeNotConfigured.

Chạy:
    MDS_REALTIME_PROVIDER=dnse python surfaces/realtime/run_stream.py VN30F2M
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from market_data.realtime import RealtimeNotConfigured  # noqa: E402
from market_data.router import DataRouter                # noqa: E402


def main() -> int:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "VN30F2M"
    router = DataRouter()
    try:
        bars, src = router.get("intraday", symbol, days=1, resolution="1")
    except RealtimeNotConfigured as e:
        print(f"[STUB] Chưa cấu hình realtime: {e}")
        print("→ Đặt MDS_SSI_CONSUMER_ID/SECRET hoặc MDS_DNSE_* rồi chạy lại.")
        return 3
    print(f"[{src}] {symbol}: {len(bars)} bars, last close={bars[-1].close}")
    # TODO (khi có key): chuyển sang streaming (websocket/MQTT) thay vì poll,
    #   rồi đẩy tick cho chiến lược của bot.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
