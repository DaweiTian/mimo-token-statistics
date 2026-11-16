@echo off
chcp 65001 >nul
title MiMo Token Statistics
cd /d "%~dp0"

rem ── 可选参数：silent = 静默模式（无窗口、无提示），供任务计划程序自启使用 ──
set "SILENT="
if /i "%~1"=="silent" set "SILENT=1"

rem ── 探测解释器：优先 python，其次 py -3 ──────────────────────────
set "PYEXE="
where python >nul 2>nul
if not errorlevel 1 set "PYEXE=python"
if not defined PYEXE (
  where py >nul 2>nul
  if not errorlevel 1 set "PYEXE=py"
)
if not defined PYEXE (
  echo [错误] 未找到 Python，请先安装 Python 3.9+ 并勾选 "Add python.exe to PATH"。
  if not defined SILENT pause
  exit /b 1
)

rem ── 防重复：端口已被监听说明服务已在跑，不再拉起第二个进程 ──────
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) { exit 1 } else { exit 0 }"
if errorlevel 1 (
  if defined SILENT exit /b 0
  echo   服务已在运行（端口 8765 已监听），无需重复启动。
  echo.
  echo     浏览器打开   http://127.0.0.1:8765/
  echo     停止服务请运行：停止统计服务.bat
  echo.
  pause
  exit /b 0
)

rem ── 后台启动：隐藏窗口，仅监听本机 127.0.0.1，输出写入日志 ──────
set "PYTHONIOENCODING=utf-8"
if exist server.log del /f /q server.log >nul 2>nul
if exist server.err.log del /f /q server.err.log >nul 2>nul

if /i "%PYEXE%"=="py" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath 'py' -ArgumentList '-3','-u','%~dp0server.py','--host','127.0.0.1' -WorkingDirectory '%~dp0' -WindowStyle Hidden -RedirectStandardOutput '%~dp0server.log' -RedirectStandardError '%~dp0server.err.log'"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath 'python' -ArgumentList '-u','%~dp0server.py','--host','127.0.0.1' -WorkingDirectory '%~dp0' -WindowStyle Hidden -RedirectStandardOutput '%~dp0server.log' -RedirectStandardError '%~dp0server.err.log'"
)

if defined SILENT exit /b 0

echo.
echo   MiMo Token Statistics 已在后台启动，本窗口会自动关闭。
echo.
echo     浏览器打开   http://127.0.0.1:8765/
echo     服务日志     server.log / server.err.log
echo     停止服务请运行：停止统计服务.bat
echo.
ping -n 4 127.0.0.1 >nul
