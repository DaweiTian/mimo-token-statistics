@echo off
chcp 65001 >nul
title 卸载开机自启 - MiMo Token Statistics
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0安装开机自启.ps1" -Uninstall
echo.
pause
