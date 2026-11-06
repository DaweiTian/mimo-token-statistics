@echo off
chcp 65001 >nul
title MiMo Token Statistics
cd /d "%~dp0"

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
  pause
  exit /b 1
)

rem ── 后台启动：隐藏窗口，输出写入日志，便于排查启动失败 ──────────
set "PYTHONIOENCODING=utf-8"
if exist server.log del /f /q server.log >nul 2>nul
if exist server.err.log del /f /q server.err.log >nul 2>nul

if /i "%PYEXE%"=="py" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath 'py' -ArgumentList '-3','-u','%~dp0server.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden -RedirectStandardOutput '%~dp0server.log' -RedirectStandardError '%~dp0server.err.log'"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath 'python' -ArgumentList '-u','%~dp0server.py' -WorkingDirectory '%~dp0' -WindowStyle Hidden -RedirectStandardOutput '%~dp0server.log' -RedirectStandardError '%~dp0server.err.log'"
)

echo.
echo   MiMo Token Statistics 已在后台启动，本窗口会自动关闭。
echo.
echo     浏览器打开   http://127.0.0.1:8765/
echo     服务日志     server.log / server.err.log
echo     停止服务请运行：停止统计服务.bat
echo.
ping -n 4 127.0.0.1 >nul
