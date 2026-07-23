<#
.SYNOPSIS
    Starts the FastAPI Gateway (with login/auth) as a detached background process.

.PARAMETER Port
    Port to listen on.  Default: 8035.
#>

[CmdletBinding()]
param(
    [int]$Port = 8035
)

$ErrorActionPreference = "Stop"

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$VenvPython  = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$GatewayDir  = Join-Path $ProjectRoot "fastapi"
$StateDir    = Join-Path $ProjectRoot ".vibe-dev"
$LogDir      = Join-Path $StateDir "logs"
$LogFile     = Join-Path $LogDir "gateway.log"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    foreach ($oldPid in $existing.OwningProcess | Select-Object -Unique) {
        Write-Host "[start-gateway] Killing existing process $oldPid on port $Port" -ForegroundColor Yellow
        Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

$watchdogPath = Join-Path $env:TEMP "vibe_trading_gateway_$Port.ps1"

$watchdogContent = @"
`$ErrorActionPreference = 'SilentlyContinue'
`$LogFile = '$LogFile'
`$VenvPython = '$VenvPython'
`$GatewayDir = '$GatewayDir'
`$Port = $Port

Start-Transcript -Path `$LogFile -Append -Force | Out-Null

Write-Host '=== Vibe-Trading Gateway watchdog started ==='
Write-Host 'Port: '$Port
Write-Host ''

while (`$true) {
    `$startTime = Get-Date
    `$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Write-Host "[`$ts] Starting gateway on port `$Port ..."

    Set-Location `$GatewayDir
    & `$VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port `$Port
    `$exitCode = `$LASTEXITCODE

    `$ts2 = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Write-Host "[`$ts2] Gateway exited (code=`$exitCode)."

    `$uptime = (Get-Date) - `$startTime
    if (`$uptime.TotalSeconds -lt 5) {
        Write-Host 'Rapid restart detected - waiting 10s...'
        Start-Sleep -Seconds 10
    } else {
        Start-Sleep -Seconds 3
    }
}
"@

$watchdogContent | Out-File -FilePath $watchdogPath -Encoding utf8

$argumentList = @(
    "-WindowStyle", "Hidden",
    "-ExecutionPolicy", "Bypass",
    "-NoProfile",
    "-File", $watchdogPath
)

Write-Host ""
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  Vibe-Trading Gateway (detached)" -ForegroundColor Cyan
Write-Host "  http://127.0.0.1:$Port" -ForegroundColor Cyan
Write-Host "  Docs: http://127.0.0.1:$Port/api/v1/docs" -ForegroundColor Cyan
Write-Host "  Log:  $LogFile" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host ""

Start-Process -FilePath "powershell.exe" -ArgumentList $argumentList -WindowStyle Hidden

Write-Host "Gateway launched in background (hidden window)." -ForegroundColor Green
Write-Host ""
Write-Host "To stop:  powershell -ExecutionPolicy Bypass -File .\scripts\stop-gateway.ps1 -Port $Port" -ForegroundColor Yellow
Write-Host ""

Start-Sleep -Seconds 8
$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    $listenPid = $listening.OwningProcess | Select-Object -First 1
    Write-Host "[OK] Gateway is listening on port $Port (PID $listenPid)" -ForegroundColor Green
} else {
    Write-Host "[WARN] Gateway not yet listening - check log: $LogFile" -ForegroundColor Yellow
    if (Test-Path $LogFile) {
        Get-Content $LogFile -Tail 15
    }
}