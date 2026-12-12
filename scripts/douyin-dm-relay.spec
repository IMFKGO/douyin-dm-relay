# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：单文件 exe，含前端静态资源。

用法（在仓库根）：
    pip install -e . pyinstaller
    pyinstaller --clean --noconfirm scripts/douyin-dm-relay.spec

产物：dist/douyin-dm-relay.exe
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

# SPECPATH 是 spec 所在的**目录**（.../scripts），退一级才是仓库根。
# 不要写成 parent.parent —— 那会退到仓库根的上级，找不到 freeze_entry.py。
ROOT = Path(SPECPATH).resolve().parent
PUBLIC = ROOT / "src" / "douyin_dm" / "public"
ICON = PUBLIC / "app.ico"

# playwright 的 driver / node 二进制必须显式收进来，否则
# `sync_playwright().start()` 在冻结环境里找不到 driver。
pw_datas, pw_binaries, pw_hidden = collect_all("playwright")

datas = [(str(PUBLIC), "douyin_dm/public")] + pw_datas
binaries = pw_binaries
hiddenimports = [
    "douyin_dm.cli", "douyin_dm.webui", "douyin_dm.pipeline",
    "douyin_dm.fetch", "douyin_dm.output", "douyin_dm.config",
    "douyin_dm.log", "playwright.sync_api",
    "http.server", "webbrowser", "mimetypes",
] + pw_hidden

a = Analysis(
    [str(ROOT / "scripts" / "freeze_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="douyin-dm-relay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 双击不弹黑窗；命令行模式用 --cli 时建议保留 console=True
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if ICON.is_file() else None,
)
