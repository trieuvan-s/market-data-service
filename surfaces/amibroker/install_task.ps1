<#
    install_task.ps1 - Đăng ký task "market-data-eod" vào Windows Task Scheduler.
    Tự dò đường dẫn repo (2 cấp trên surfaces\amibroker\) và thay __REPO_DIR__ trong XML.

    Dùng:
        powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1
        powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1 -Time 15:20
        powershell -ExecutionPolicy Bypass -File surfaces\amibroker\install_task.ps1 -Uninstall
#>
param(
    [string]$TaskName = "market-data-eod",
    [string]$Time = "15:15",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')

if ($Uninstall) {
    schtasks /Delete /TN $TaskName /F
    Write-Host "[OK] Da go task '$TaskName'."
    return
}

# Kiểm tra bat tồn tại
$Bat = Join-Path $RepoDir "surfaces\amibroker\update_eod.bat"
if (-not (Test-Path $Bat)) { throw "Khong thay $Bat - chay dung trong repo?" }

# Đọc template, thay placeholder, ghi ra file tạm
$XmlPath = Join-Path $PSScriptRoot "market-data-eod.xml"
# Template lưu UTF-8; đọc UTF-8 rồi ghi temp UTF-16 cho schtasks.
$xml = Get-Content -Raw -Encoding UTF8 $XmlPath
$xml = $xml -replace "__REPO_DIR__", $RepoDir.Replace('\','\')
# Cập nhật giờ chạy theo -Time (HH:mm)
$xml = $xml -replace "2026-01-01T\d{2}:\d{2}:00", "2026-01-01T$Time`:00"

$Tmp = Join-Path $env:TEMP "market-data-eod.filled.xml"
# Task Scheduler yêu cầu UTF-16
[System.IO.File]::WriteAllText($Tmp, $xml, [System.Text.Encoding]::Unicode)

Write-Host "Repo   : $RepoDir"
Write-Host "Chay   : cmd /c `"$Bat`"  luc $Time (T2-T6)"
schtasks /Create /TN $TaskName /XML "$Tmp" /F
Write-Host "[OK] Da dang ky task '$TaskName'. Kiem tra: schtasks /Query /TN $TaskName"
Write-Host "Chay thu ngay:      schtasks /Run /TN $TaskName"
