# -*- coding: utf-8 -*-
"""PyInstaller 冻结入口：一个 exe 同时承担「配置界面」和「命令行」。

为什么需要它
------------
webui 通过 `sys.executable -m douyin_dm` 调 CLI，冻结后 sys.executable
就是 exe 自己，`-m` 参数会被当成普通参数丢掉。所以约定：

    双击 exe / exe 无参数      → 启动本地配置界面（webui）
    exe --cli <args...>        → 转发给 CLI（--once / --loop / --check ...）
    exe --check 等 CLI 参数    → 也转发给 CLI（便于命令行用户直接用）
"""
from __future__ import annotations

import sys


def _install_browser() -> int:
    """首次引导：装 Playwright 的 Chromium（约 150MB，需要联网一次）。

    PyInstaller 不打包浏览器二进制，只能首次运行时下载。
    装到用户目录后长期复用，不会被 exe 的临时解包目录清掉。
    """
    try:
        from playwright.__main__ import main as pw_main
        old = sys.argv
        try:
            sys.argv = ["playwright", "install", "chromium"]
            return int(pw_main() or 0)
        finally:
            sys.argv = old
    except Exception as exc:  # noqa: BLE001
        msg = f"安装 Chromium 失败：{exc}"
        print(msg)
        print("可在本机有 Python 的环境执行：python -m playwright install chromium")
        # 窗口模式 exe 的 stdout 不会显示给用户，落一份日志到运行根便于排查
        try:
            from douyin_dm.config import ROOT
            (ROOT / "data").mkdir(parents=True, exist_ok=True)
            (ROOT / "data" / "install-browser.log").write_text(msg, "utf-8")
        except OSError:
            pass
        return 1


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "--install-browser":
        return _install_browser()
    if argv and argv[0] == "--cli":
        argv = argv[1:]
    cli_flags = {"--check", "--login", "--list-conversations", "--probe",
                 "--once", "--loop", "--retry-pending", "--interval",
                 "--max", "--scan", "--config", "--help", "-h"}
    is_cli = bool(argv) and (argv[0] in cli_flags or argv[0].startswith("--"))
    if is_cli:
        from douyin_dm.cli import main as cli_main
        return cli_main(argv)
    from douyin_dm.webui import main as webui_main
    return webui_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
