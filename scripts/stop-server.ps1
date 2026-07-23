<#
.SYNOPSIS
    Stops the detached Vibe-Trading API server and its watchdog.

.PARAMETER Port
    Port the server is running on.  Default: 8060.
#>

[CmdletBinding()]
param(
    [int]$Port = $(if ($env:VIBE_BACKEND_PORT) { [int]$env:VIBE_BACKEND_PORT } else { 8060 })
)

$ErrorActionPreference = "SilentlyContinue"

Write-Host ""
Write-Host "Stopping Vibe-Trading server on port $Port ..." -ForegroundColor Cyan

$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    foreach ($procId in $listening.OwningProcess | Select-Object -Unique) {
        Write-Host "  Killing server process PID $procId" -ForegroundColor Yellow
        Stop-Process -Id $procId -Force
    }
} else {
    Write-Host "  No process listening on port $Port" -ForegroundColor DarkGray
}

$watchdogScript = "vibe_trading_watchdog_$Port.ps1"
$watchdogProcs = Get-WmiObject Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.CommandLine -like "*$watchdogScript*" }

if ($watchdogProcs) {
    foreach ($w in $watchdogProcs) {
        Write-Host "  Killing watchdog process PID $($w.ProcessId)" -ForegroundColor Yellow
        Stop-Process -Id $w.ProcessId -Force
    }
} else {
    Write-Host "  No watchdog process found" -ForegroundColor DarkGray
}

$pythonProcs = Get-WmiObject Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*serve_main*" -and $_.CommandLine -like "*$Port*" }

if ($pythonProcs) {
    foreach ($p in $pythonProcs) {
        Write-Host "  Killing python serve_main PID $($p.ProcessId)" -ForegroundColor Yellow
        Stop-Process -Id $p.ProcessId -Force
    }
}

Start-Sleep -Seconds 2

$stillListening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($stillListening) {
    Write-Host "[FAIL] Port $Port is still in use" -ForegroundColor Red
} else {
    Write-Host "[OK] Port $Port is free" -ForegroundColor Green
}