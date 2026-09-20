"""Entry point PyInstaller cho MdsTcbsLogin.exe."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))

from market_data.providers.fa.tcbs_mcp import login_cli  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(login_cli())
