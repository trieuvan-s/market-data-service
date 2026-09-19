<#  stop_eod_daemon.ps1 — Tắt Ⓐ EOD live daemon đã chạy bằng start_eod_daemon.ps1.  #>
$ErrorActionPreference = "SilentlyContinue"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$PidFile = Join-Path $Repo "logs\eod_daemon.pid"
if (-not (Test-Path $PidFile)) { Write-Host "Khong thay PID file — daemon chua chay?"; return }
$procId = Get-Content $PidFile
if ($procId -and (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $procId -Force
    Write-Host "[OK] Da tat EOD daemon PID $procId."
} else {
    Write-Host "Daemon khong con chay (PID $procId)."
}
Remove-Item $PidFile -ErrorAction SilentlyContinue
