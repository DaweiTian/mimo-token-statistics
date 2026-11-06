@echo off
chcp 65001 >nul
title Stop MiMo Token Statistics
cd /d "%~dp0"
set PORT=8765

echo 正在停止 MiMo Token Statistics（端口 %PORT%）...

rem ── 双路命中：① 监听端口的进程 ② 命令行含本目录 server.py 的解释器 ──
powershell -NoProfile -ExecutionPolicy Bypass -Command "$me='%~dp0server.py'; $pids=@(); try { $pids += (Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue).OwningProcess } catch {}; Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python' -and $_.CommandLine -and $_.CommandLine.Contains($me) } | ForEach-Object { $pids += $_.ProcessId }; $pids = $pids | Where-Object { $_ } | Sort-Object -Unique; if (-not $pids) { Write-Host '未发现运行中的服务。'; exit 0 }; foreach ($id in $pids) { Write-Host ('停止 PID ' + $id); Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }; Write-Host '完成。'"

echo.
ping -n 3 127.0.0.1 >nul
