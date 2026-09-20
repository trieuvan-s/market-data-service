<#
    build_exes.ps1 — Build 4 file .exe (PyInstaller, onedir) từ venv 3.12 của repo.
    Đã verify từng exe chạy thật (fetch giá, TCBS bridge, OLE import DB thật bằng mã ảo).

    Dùng:  powershell -ExecutionPolicy Bypass -File packaging\build_exes.ps1
    Kết quả: packaging\dist\{MarketDataAPI,MarketDataEODDaemon,MdsTcbsLogin,MdsVerifyOle}\
#>
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path.TrimEnd('\')
$Py = Join-Path $Repo ".venv312\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Khong thay venv 3.12: $Py" }

$Dist = Join-Path $PSScriptRoot "dist"
$Work = Join-Path $PSScriptRoot "build"
$Spec = Join-Path $PSScriptRoot "spec"
Remove-Item $Dist, $Work, $Spec -Recurse -Force -ErrorAction SilentlyContinue
$Symbols = Join-Path $Repo "symbols\all.txt"
$JsFile  = Join-Path $Repo "surfaces\amibroker\import_amibroker.js"

function Build([string]$Name, [string]$Script, [string[]]$ExtraArgs = @()) {
    Write-Host "=== Build $Name ===" -ForegroundColor Cyan
    $args = @(
        "-m", "PyInstaller", "--onedir", "--console",
        "--paths", "$Repo\src",
        "--distpath", $Dist, "--workpath", $Work, "--specpath", $Spec,
        "--name", $Name
    ) + $ExtraArgs + @($Script)
    & $Py @args
    if ($LASTEXITCODE -ne 0) { throw "Build $Name that bai (exit $LASTEXITCODE)" }
}

# 1) API service (FA+TA cho Technical/Analyst agent) — không bundle vnstock (giữ nhẹ)
Build "MarketDataAPI" "$Repo\surfaces\api\serve.py" @(
    "--add-data", "$Symbols;symbols",
    "--hidden-import", "uvicorn.logging",
    "--hidden-import", "uvicorn.loops.auto",
    "--hidden-import", "uvicorn.protocols.http.auto",
    "--hidden-import", "uvicorn.protocols.websockets.auto",
    "--hidden-import", "uvicorn.lifespan.on"
)

# 2) TCBS login (đăng nhập OOB một lần)
Build "MdsTcbsLogin" "$PSScriptRoot\entry\mds_tcbs_login_entry.py"

# 3) Ⓐ EOD live daemon (cho AmiBroker) — nhẹ, không cần fastapi/mcp
Build "MarketDataEODDaemon" "$Repo\surfaces\amibroker\eod_live_daemon.py" @(
    "--add-data", "$Symbols;symbols",
    "--add-data", "$JsFile;."
)

# 4) Verify OLE (an toàn, mã ảo) — cần pywin32
Build "MdsVerifyOle" "$Repo\surfaces\amibroker\verify_ole_import.py" @(
    "--hidden-import", "win32com",
    "--hidden-import", "win32com.client",
    "--hidden-import", "win32timezone"
)

Write-Host "`n[OK] Build xong 4 exe tai: $Dist" -ForegroundColor Green
