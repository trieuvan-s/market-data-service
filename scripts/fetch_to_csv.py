#!/usr/bin/env python
"""CLI wrapper (chạy trực tiếp không cần cài package):
  python scripts/fetch_to_csv.py --days 40
  python scripts/fetch_to_csv.py --only FPT,VNM --days 10 --multiplier 1000
  python scripts/fetch_to_csv.py --from-amibroker-dir "E:\\Fireant_Database\\AmiBroker\\EOD"
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from market_data.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
