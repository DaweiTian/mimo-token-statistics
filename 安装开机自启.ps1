# 注册 / 卸载「MiMo Token Statistics」开机自启计划任务（当前登录用户触发）。
# 用法：powershell -ExecutionPolicy Bypass -File 安装开机自启.ps1 [-Uninstall]
param([switch]$Uninstall)
$ErrorActionPreference = 'Stop'
$name = 'MiMo Token Statistics'

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "已卸载计划任务「$name」"
    exit 0
}

$vbs = Join-Path $PSScriptRoot '自启-启动服务.vbs'
if (-not (Test-Path $vbs)) { throw "未找到 $vbs" }

# 实际登录用户：环境变量在部分宿主下不可靠，优先取交互会话所属账户
$loggedOn = $null
try { $loggedOn = (Get-CimInstance Win32_ComputerSystem -ErrorAction Stop).UserName } catch {}
if (-not $loggedOn) {
    try { $loggedOn = (& whoami).Trim() } catch {}
}

$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('//nologo "' + $vbs + '"')
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)

$reg = @{ TaskName = $name; Action = $action; Settings = $settings; Force = $true }
if ($loggedOn) {
    # 以登录用户身份、仅在已登录时运行（InteractiveToken，无需保存密码）
    $reg.Trigger = New-ScheduledTaskTrigger -AtLogOn -User $loggedOn
    $reg.User = $loggedOn
} else {
    # 当前无人登录：任意用户登录时触发
    $reg.Trigger = New-ScheduledTaskTrigger -AtLogOn
}
Register-ScheduledTask @reg | Out-Null

Write-Host "已注册计划任务「$name」：登录后延迟 15 秒静默启动（仅监听 127.0.0.1）。"
Write-Host "可在任务计划程序（taskschd.msc）中查看或删除；卸载加 -Uninstall 参数。"
