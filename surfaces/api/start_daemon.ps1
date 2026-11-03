<#
    start_daemon.ps1 — Chạy API service nền trên Windows (không cần Docker).
    Dùng venv 3.12 (.venv312). "Bật là chạy nền tới khi tắt" (kiểu Metakit).

    Chạy:  powershell -ExecutionPolicy Bypass -File surfaces\api\start_daemon.ps1
    Cổng:  powershell ... start_daemon.ps1 -Port 8080
    Tắt:   powershell ... surfaces\api\stop_daemon.ps1
#>
param([int]$Port = 8000, [string]$BindHost = "127.0.0.1")

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$Py = Join-Path $Repo ".venv312\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Khong thay venv 3.12: $Py (tao bang: py -3.12 -m venv .venv312)" }

$Logs = Join-Path $Repo "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$PidFile = Join-Path $Logs "daemon.pid"
$LogFile = Join-Path $Logs "daemon.log"

# Idempotent: task watchdog gọi script này định kỳ -> nếu cổng đã có người nghe thì thôi.
# Kiểm theo CỔNG (không tin riêng pid file: pid cũ có thể đã bị tái dùng hoặc process đã chết).
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Daemon da chay (cong $Port dang lang nghe). Tat truoc bang stop_daemon.ps1."; return
}

# Chặn vnai + trỏ token TCBS mặc định (~/.mds) — có thể override bằng env sẵn có.
$env:VNSTOCK_DISABLE_GLOBAL_AGENT = "1"
$env:VNSTOCK_DISABLE_AGENT_SETUP = "1"
$env:VNSTOCK_TELEMETRY = "off"

$args = @("-m","uvicorn","market_data.api:app","--app-dir","src","--host",$BindHost,"--port","$Port")
$p = Start-Process -FilePath $Py -ArgumentList $args -WorkingDirectory $Repo `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $LogFile -RedirectStandardError (Join-Path $Logs "daemon.err.log")
$p.Id | Out-File -Encoding ascii $PidFile
Write-Host "[OK] Daemon chay nen. PID $($p.Id)  |  http://$BindHost`:$Port/health"
Write-Host "Log: $LogFile"
