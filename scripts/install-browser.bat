@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 首次使用需要下载 Playwright 的 Chromium 浏览器（约 150MB，只需一次）。
echo 请保持联网，下载期间窗口可能没有输出，稍等片刻。
echo.
"douyin-dm-relay.exe" --install-browser
if errorlevel 1 (
  echo.
  echo [失败] 浏览器没能装好。
  echo 排查：看本目录 data\install-browser.log
  echo 或在有 Python 的机器上执行：python -m playwright install chromium
  echo.
  pause
  exit /b 1
)
echo.
echo [完成] 现在可以双击「douyin-dm-relay.exe」打开配置界面了。
echo.
pause
