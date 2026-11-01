@echo off
chcp 65001 >nul
title Stop MiMo Token Statistics
set PORT=8765

echo Stopping MiMo Token Statistics on port %PORT% ...

powershell -NoProfile -Command "$p='%PORT%'; Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'python' -and $_.CommandLine -match 'server\.py' -and $_.CommandLine -match $p } | ForEach-Object { Write-Host ('Killing PID ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force }"

echo Done.
timeout /t 1 >nul
