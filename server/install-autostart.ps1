# Dang ky cho may chu KN Trading Chart tu chay moi khi dang nhap Windows (dung tren VPS).
# Chay 1 lan:  powershell -ExecutionPolicy Bypass -File server\install-autostart.ps1
# Go bo:       Unregister-ScheduledTask -TaskName "KN Trading Chart Server" -Confirm:$false
$here   = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here 'start-server.ps1'

$action   = New-ScheduledTaskAction -Execute 'powershell.exe' `
            -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'KN Trading Chart Server' -Action $action -Trigger $trigger `
    -Settings $settings -Description 'KN Trading Chart - may chu gia MT5' -Force | Out-Null
Write-Host 'Da dang ky. May chu se tu chay moi lan dang nhap Windows.'
Write-Host 'Chay ngay:  Start-ScheduledTask -TaskName "KN Trading Chart Server"'
