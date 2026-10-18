#!/usr/bin/env python3
"""本地快捷入口；正式入口为 ``python -m services.api``。"""

from services.api.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main())
