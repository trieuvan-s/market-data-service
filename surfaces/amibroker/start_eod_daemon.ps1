<#
    start_eod_daemon.ps1 — Chạy Ⓐ EOD live daemon nền trên Windows (venv 3.12).
    Độc lập với API daemon (surfaces\api\start_daemon.ps1) — pid/log riêng, chạy song song được.

    Dùng:
        powershell -ExecutionPolicy Bypass -File surfaces\amibroker\start_eod_daemon.ps1
        powershell ... start_eod_daemon.ps1 -AutoImport 1 -DbPath "E:\Fireant_Database\AmiBroker"
    Tắt:
        powershell -ExecutionPolicy Bypass -File surfaces\amibroker\stop_eod_daemon.ps1
#>
param([int]$AutoImport = 0, [string]$DbPath = "")

$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$Py = Join-Path $Repo ".venv312\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Khong thay venv 3.12: $Py (tao bang: py -3.12 -m venv .venv312)" }

$Logs = Join-Path $Repo "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$PidFile = Join-Path $Logs "eod_daemon.pid"
$LogFile = Join-Path $Logs "eod_daemon.log"

# Idempotent (watchdog goi dinh ky): kiem theo TIEN TRINH that, khong tin rieng pid file (pid co the bi tai dung).
$running = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'eod_live_daemon\.py' } | Select-Object -First 1
if ($running) {
    Write-Host "EOD daemon da chay (PID $($running.ProcessId)). Tat truoc bang stop_eod_daemon.ps1."; return
}

$script = Join-Path $PSScriptRoot "eod_live_daemon.py"
$scriptArgs = @($script, "--auto-import", "$AutoImport")
if ($DbPath -ne "") { $scriptArgs += @("--db", $DbPath) }

$p = Start-Process -FilePath $Py -ArgumentList $scriptArgs -WorkingDirectory $Repo `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $LogFile -RedirectStandardError (Join-Path $Logs "eod_daemon.err.log")
$p.Id | Out-File -Encoding ascii $PidFile
Write-Host "[OK] EOD live daemon chay nen. PID $($p.Id)"
Write-Host "Log: $LogFile"
