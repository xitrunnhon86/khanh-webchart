# Chay may chu KN Trading Chart va tu bat lai neu no bi tat bat ngo.
# Dung:  powershell -ExecutionPolicy Bypass -File server\start-server.ps1
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py   = Join-Path $here '.venv\Scripts\python.exe'
$logs = Join-Path $here 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null

while ($true) {
    $log = Join-Path $logs ("server-{0:yyyy-MM-dd}.log" -f (Get-Date))
    Add-Content $log ("==== Start {0:yyyy-MM-dd HH:mm:ss} ====" -f (Get-Date))
    & $py -m uvicorn main:app --app-dir $here --host 127.0.0.1 --port 8000 *>> $log
    Add-Content $log ("==== Stopped {0:yyyy-MM-dd HH:mm:ss}, restart in 5s ====" -f (Get-Date))
    Start-Sleep -Seconds 5
}
