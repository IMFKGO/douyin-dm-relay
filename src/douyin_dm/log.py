# -*- coding: utf-8 -*-
"""极简日志：控制台 + 可选文件。不引第三方依赖。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

_LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40}
_level = 20
_file: Path | None = None


def setup(log_file: Path | None = None, debug: bool = False) -> None:
    global _level, _file
    _level = 10 if debug else 20
    _file = log_file
    if _file is not None:
        try:
            _file.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            _file = None


def _emit(level: str, msg: str, args: tuple) -> None:
    if _LEVELS.get(level, 20) < _level:
        return
    try:
        text = msg % args if args else msg
    except (TypeError, ValueError):
        text = f"{msg} {args}"
    line = f"[{time.strftime('%m-%d %H:%M:%S')}] [{level.upper()}] {text}"
    stream = sys.stderr if level in {"warn", "error"} else sys.stdout
    try:
        print(line, file=stream, flush=True)
    except Exception:  # noqa: BLE001
        pass
    if _file is not None:
        try:
            with _file.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def debug(msg: str, *args) -> None:
    _emit("debug", msg, args)


def info(msg: str, *args) -> None:
    _emit("info", msg, args)


def warn(msg: str, *args) -> None:
    _emit("warn", msg, args)


def error(msg: str, *args) -> None:
    _emit("error", msg, args)


class _Logger:
    """把模块级函数包成对象，方便 `from .log import log; log.info(...)`。"""

    debug = staticmethod(debug)
    info = staticmethod(info)
    warn = staticmethod(warn)
    error = staticmethod(error)
    setup = staticmethod(setup)


log = _Logger()
