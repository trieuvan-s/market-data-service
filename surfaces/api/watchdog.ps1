<#
    watchdog.ps1 — Giam sat + tu hoi phuc cho gateway (cong 8000) va EOD live daemon.
    Task "market-data-api" chay script nay luc dang nhap va lap moi 5 phut.

    Moi lan chay:
      1. Gateway khong nghe cong, hoac /health/live khong tra loi $MaxLiveFails lan lien tiep (treo)
         -> tat tien trinh uvicorn cu (neu co) va bat lai bang start_daemon.ps1.
      2. (Chi khi co -WatchEod) EOD daemon khong chay -> bat lai bang start_eod_daemon.ps1.
         MAC DINH TAT: EOD cho AmiBroker do dich vu AmiX phu trach; gateway van phuc vu EOD qua API.
      3. Doc /health/deps (khong refresh) -> ghi logs\gateway_status.json (ready, nguon loi, gio)
         va CHI ghi logs\watchdog.log khi trang thai DOI (hoac khi khoi phuc/restart).

    Muon TAT han gateway: tat task (Disable-ScheduledTask market-data-api) roi stop_daemon.ps1,
    neu khong watchdog se bat lai trong toi da 5 phut.
#>
param([int]$Port = 8000, [string]$BindHost = "127.0.0.1", [int]$MaxLiveFails = 3, [switch]$WatchEod)

$ErrorActionPreference = "Continue"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path.TrimEnd('\')
$Logs = Join-Path $Repo "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$WLog = Join-Path $Logs "watchdog.log"
$StateFile = Join-Path $Logs "watchdog.state.json"
$StatusFile = Join-Path $Logs "gateway_status.json"
$Base = "http://$BindHost`:$Port"

# UTF-8 KHONG BOM: consumer (Python json.load...) doc duoc truc tiep
$Utf8 = New-Object System.Text.UTF8Encoding($false)
function Log([string]$m) {
    if ((Test-Path $WLog) -and ((Get-Item $WLog).Length -gt 1MB)) { Move-Item $WLog "$WLog.1" -Force }
    [IO.File]::AppendAllText($WLog, ("{0} {1}`r`n" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m), $Utf8)
}
function Get-Api([string]$path, [int]$sec) {
    try { return Invoke-RestMethod "$Base$path" -TimeoutSec $sec } catch { return $null }
}

$state = @{ liveFails = 0; summary = "" }
if (Test-Path $StateFile) {
    try { $o = Get-Content $StateFile -Raw | ConvertFrom-Json; $state.liveFails = [int]$o.liveFails; $state.summary = [string]$o.summary } catch { }
}

# ---- 1. Gateway: song/chet/treo ----
$listening = [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
$needStart = $false
if (-not $listening) {
    Log "GATEWAY khong chay (cong $Port khong nghe) -> khoi dong"
    $needStart = $true
} elseif ($null -eq (Get-Api "/health/live" 10)) {
    $state.liveFails++
    Log "GATEWAY /health/live khong tra loi (lan $($state.liveFails)/$MaxLiveFails)"
    if ($state.liveFails -ge $MaxLiveFails) {
        Log "GATEWAY treo -> tat va khoi dong lai"
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
            Where-Object { $_.CommandLine -match 'uvicorn market_data\.api' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep 2
        $needStart = $true
    }
} else {
    $state.liveFails = 0
}
if ($needStart) {
    & (Join-Path $PSScriptRoot "start_daemon.ps1") -Port $Port -BindHost $BindHost | Out-Null
    $up = $false
    for ($i = 0; $i -lt 20 -and -not $up; $i++) { Start-Sleep 2; $up = $null -ne (Get-Api "/health/live" 5) }
    if ($up) { Log "GATEWAY da len lai"; $state.liveFails = 0 } else { Log "GATEWAY KHOI DONG LAI THAT BAI (sau 40s chua tra loi)" }
}

# ---- 2. EOD daemon (tuy chon: -WatchEod) ----
$eod = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'eod_live_daemon\.py' }
if ($WatchEod -and -not $eod) {
    Log "EOD daemon khong chay -> khoi dong"
    & (Join-Path $Repo "surfaces\amibroker\start_eod_daemon.ps1") -AutoImport 0 | Out-Null
    Start-Sleep 3
    if (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'eod_live_daemon\.py' }) {
        Log "EOD daemon da len lai"
    } else { Log "EOD daemon KHOI DONG LAI THAT BAI" }
}

# ---- 3. Trang thai nguon ----
$eod = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'eod_live_daemon\.py' }
$deps = Get-Api "/health/deps" 20
$summary = "gateway=DOWN"
$status = [ordered]@{ checked_at = (Get-Date).ToString("s"); gateway = "down"; ready = $false;
                      failing = @(); eod_daemon = [bool]$eod }
if ($deps) {
    $failing = @($deps.sources.PSObject.Properties | Where-Object { $_.Value.status -eq "fail" } | ForEach-Object { $_.Name })
    $status.gateway = "up"; $status.ready = [bool]$deps.ready; $status.stale = [bool]$deps.stale
    $status.failing = $failing
    $summary = "ready=$($deps.ready) stale=$($deps.stale) fail=[$($failing -join ',')]"
}
[IO.File]::WriteAllText($StatusFile, ($status | ConvertTo-Json -Compress), $Utf8)
if ($summary -ne $state.summary) { Log "TRANG THAI: $summary"; $state.summary = $summary }

[IO.File]::WriteAllText($StateFile, ($state | ConvertTo-Json -Compress), $Utf8)
