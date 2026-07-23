<#
.SYNOPSIS
    Starts the Vibe-Trading API server as a DETACHED background process
    that survives terminal closure.  Auto-restarts on crash.

.PARAMETER Port
    Port to listen on.  Default: 8060.

.PARAMETER BindHost
    Bind address.  Default: 127.0.0.1
#>

[CmdletBinding()]
param(
    [int]   $Port = $(if ($env:VIBE_BACKEND_PORT) { [int]$env:VIBE_BACKEND_PORT } else { 8060 }),
    [string]$BindHost = $(if ($env:VIBE_BACKEND_HOST) { $env:VIBE_BACKEND_HOST } else { "127.0.0.1" })
)

$ErrorActionPreference = "Stop"

$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$VenvPython  = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$AgentDir    = Join-Path $ProjectRoot "agent"
$StateDir    = Join-Path $ProjectRoot ".vibe-dev"
$LogDir      = Join-Path $StateDir "logs"
$LogFile     = Join-Path $LogDir "server.log"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[start-server] venv Python not found at $VenvPython" -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

# Kill anything already on the target port
$existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($existing) {
    foreach ($oldPid in $existing.OwningProcess | Select-Object -Unique) {
        Write-Host "[start-server] Killing existing process $oldPid on port $Port" -ForegroundColor Yellow
        Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

# Write the watchdog script to a temp file
$watchdogPath = Join-Path $env:TEMP "vibe_trading_watchdog_$Port.ps1"

$pyScriptPath = Join-Path $env:TEMP "vibe_trading_server_$Port.py"
$pyContent = @"
import sys
sys.path.insert(0, r'$AgentDir')
from api_server import serve_main
sys.exit(serve_main(['--host', '$BindHost', '--port', '$Port']))
"@
$pyContent | Out-File -FilePath $pyScriptPath -Encoding utf8

$watchdogContent = @"
`$ErrorActionPreference = 'SilentlyContinue'
`$LogFile = '$LogFile'
`$VenvPython = '$VenvPython'
`$PyScriptPath = '$pyScriptPath'

Start-Transcript -Path `$LogFile -Append -Force | Out-Null

Write-Host '=== Vibe-Trading server watchdog started ==='
Write-Host 'Port: $Port  Host: $BindHost'
Write-Host ''

while (`$true) {
    `$startTime = Get-Date
    `$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Write-Host "[`$ts] Starting server on port $Port ..."

    & `$VenvPython `$PyScriptPath
    `$exitCode = `$LASTEXITCODE

    `$ts2 = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Write-Host "[`$ts2] Server exited (code=`$exitCode)."

    `$uptime = (Get-Date) - `$startTime
    if (`$uptime.TotalSeconds -lt 5) {
        Write-Host 'Rapid restart detected - waiting 10s before retry...'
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
Write-Host "  Vibe-Trading Server (detached)" -ForegroundColor Cyan
Write-Host "  http://${BindHost}:$Port" -ForegroundColor Cyan
Write-Host "  Log:  $LogFile" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan
Write-Host ""

Start-Process -FilePath "powershell.exe" -ArgumentList $argumentList -WindowStyle Hidden

Write-Host "Server launched in background (hidden window)." -ForegroundColor Green
Write-Host "It will auto-restart if it crashes and survives terminal closure." -ForegroundColor Green
Write-Host ""
Write-Host "To stop:  powershell -ExecutionPolicy Bypass -File .\scripts\stop-server.ps1 -Port $Port" -ForegroundColor Yellow
Write-Host "To view log:  Get-Content $LogFile -Tail 50 -Wait" -ForegroundColor Yellow
Write-Host ""

Start-Sleep -Seconds 20
$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    $listenPid = $listening.OwningProcess | Select-Object -First 1
    Write-Host "[OK] Server is listening on port $Port (PID $listenPid)" -ForegroundColor Green
} else {
    Write-Host "[WARN] Server not yet listening - check log: $LogFile" -ForegroundColor Yellow
    if (Test-Path $LogFile) {
        Get-Content $LogFile -Tail 15
    }
}