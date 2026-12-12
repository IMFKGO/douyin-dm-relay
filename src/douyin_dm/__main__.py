# -*- coding: utf-8 -*-
"""让 `python -m douyin_dm` 直接可用。"""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
