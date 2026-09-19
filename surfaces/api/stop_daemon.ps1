<#  stop_daemon.ps1 — Tắt API daemon đã chạy bằng start_daemon.ps1.  #>
$ErrorActionPreference = "SilentlyContinue"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$PidFile = Join-Path $Repo "logs\daemon.pid"
if (-not (Test-Path $PidFile)) { Write-Host "Khong thay PID file — daemon chua chay?"; return }
$procId = Get-Content $PidFile
if ($procId -and (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $procId -Force
    Write-Host "[OK] Da tat daemon PID $procId."
} else {
    Write-Host "Daemon khong con chay (PID $procId)."
}
Remove-Item $PidFile -ErrorAction SilentlyContinue
