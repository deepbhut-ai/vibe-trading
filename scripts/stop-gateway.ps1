<#
.SYNOPSIS
    Stops the detached FastAPI Gateway and its watchdog.

.PARAMETER Port
    Port the gateway is running on.  Default: 8035.
#>

[CmdletBinding()]
param(
    [int]$Port = 8035
)

$ErrorActionPreference = "SilentlyContinue"

Write-Host ""
Write-Host "Stopping Vibe-Trading Gateway on port $Port ..." -ForegroundColor Cyan

$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    foreach ($procId in $listening.OwningProcess | Select-Object -Unique) {
        Write-Host "  Killing gateway process PID $procId" -ForegroundColor Yellow
        Stop-Process -Id $procId -Force
    }
} else {
    Write-Host "  No process listening on port $Port" -ForegroundColor DarkGray
}

$watchdogScript = "vibe_trading_gateway_$Port.ps1"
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
    Where-Object { $_.CommandLine -like "*uvicorn*" -and $_.CommandLine -like "*$Port*" }

if ($pythonProcs) {
    foreach ($p in $pythonProcs) {
        Write-Host "  Killing uvicorn python PID $($p.ProcessId)" -ForegroundColor Yellow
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