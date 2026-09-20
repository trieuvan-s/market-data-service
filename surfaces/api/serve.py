#!/usr/bin/env python
"""Surface: API service (cho trợ lý PTKT + fallback giá cho bot).

Chạy trực tiếp:
    python surfaces/api/serve.py            # cổng 8000
    MDS_PORT=8080 python surfaces/api/serve.py
Hoặc bằng uvicorn:
    uvicorn market_data.api:app --app-dir src --port 8000
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import uvicorn  # noqa: E402

# Import module/app OBJECT trực tiếp (không phải chuỗi "market_data.api:app").
# PyInstaller phân tích import tĩnh -> chuỗi import động sẽ bị bỏ sót khi đóng gói
# .exe (đã xác nhận thực nghiệm: ModuleNotFoundError khi dùng uvicorn.run("...")).
from market_data.api import app  # noqa: E402


def main() -> None:
    port = int(os.getenv("MDS_PORT", "8000"))
    host = os.getenv("MDS_HOST", "0.0.0.0")
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
