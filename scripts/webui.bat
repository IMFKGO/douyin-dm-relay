@echo off
chcp 65001 >nul
cd /d "%~dp0.."
echo 正在启动配置界面...
echo.
set PYTHONPATH=src
python -m douyin_dm.webui %*
echo.
echo 界面已退出。
pause
