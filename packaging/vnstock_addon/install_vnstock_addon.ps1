<#
    install_vnstock_addon.ps1 — Cài vnstock (nguồn FA dự phòng) vào thư mục riêng,
    KHÔNG đụng Python/registry của máy. Dùng Python "embeddable" (chỉ giải nén, không
    cài đặt hệ thống) + bootstrap pip + `pip install --target`.

    Đã verify: gói cài bởi Python embeddable 3.12 DÙNG ĐƯỢC bởi MarketDataAPI.exe
    (build từ Python 3.12 khác) — cùng ABI CPython 3.12 win_amd64.

    Dùng (installer gọi tự động khi user tích chọn "vnstock"):
        powershell -ExecutionPolicy Bypass -File install_vnstock_addon.ps1 -TargetDir "C:\...\api"
#>
param(
    [Parameter(Mandatory = $true)][string]$TargetDir,   # thư mục chứa MarketDataAPI.exe
    [string]$PythonVersion = "3.12.10"
)

$ErrorActionPreference = "Stop"
$Work = Join-Path $env:TEMP "mds_vnstock_addon_build"
Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Work | Out-Null

$EmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
$EmbedZip = Join-Path $Work "python-embed.zip"
$PyDir    = Join-Path $Work "pyembed"
$GetPip   = Join-Path $Work "get-pip.py"
$AddonDir = Join-Path $TargetDir "vnstock_addon"

Write-Host "1) Tải Python embeddable ($PythonVersion)..."
Invoke-WebRequest -Uri $EmbedUrl -OutFile $EmbedZip -UseBasicParsing
Expand-Archive -Path $EmbedZip -DestinationPath $PyDir -Force

Write-Host "2) Bật 'import site' (embeddable Python tắt mặc định, pip cần nó)..."
$PthFile = Get-ChildItem $PyDir -Filter "python3*._pth" | Select-Object -First 1
(Get-Content $PthFile.FullName) -replace '^#\s*import site', 'import site' |
    Set-Content $PthFile.FullName

Write-Host "3) Bootstrap pip..."
Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $GetPip -UseBasicParsing
& "$PyDir\python.exe" $GetPip --no-warn-script-location --quiet
if ($LASTEXITCODE -ne 0) { throw "Bootstrap pip that bai" }

Write-Host "4) Cai vnstock + dependency vao thu muc rieng: $AddonDir"
New-Item -ItemType Directory -Force -Path $AddonDir | Out-Null
& "$PyDir\python.exe" -m pip install --target="$AddonDir" vnstock --no-warn-script-location --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install vnstock that bai (kiem tra ket noi Internet)" }

Write-Host "5) Don dep tam..."
Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "`n[OK] Da cai vnstock (nguon FA du phong) vao: $AddonDir" -ForegroundColor Green
Write-Host "MarketDataAPI.exe se tu nhan thu muc nay khi khoi dong (khong can cau hinh them)."
