<#
.SYNOPSIS
    Stop BOTH servers: FastAPI Gateway (8035) + Vibe-Trading Agent (8060).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\stop-all.ps1
#>

[CmdletBinding()]
param(
    [int]$GatewayPort = 8035,
    [int]$AgentPort   = 8060
)

$ErrorActionPreference = "SilentlyContinue"
$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host ""
Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  Stopping Both Vibe-Trading Servers" -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan
Write-Host ""

Write-Host "[1/2] Stopping Gateway on port $GatewayPort ..." -ForegroundColor Yellow
& powershell.exe -ExecutionPolicy Bypass -NoProfile -File (Join-Path $ScriptDir "stop-gateway.ps1") -Port $GatewayPort

Write-Host ""

Write-Host "[2/2] Stopping Agent on port $AgentPort ..." -ForegroundColor Yellow
& powershell.exe -ExecutionPolicy Bypass -NoProfile -File (Join-Path $ScriptDir "stop-server.ps1") -Port $AgentPort

Write-Host ""
Write-Host "=============================================" -ForegroundColor Green
Write-Host "  Both servers stopped!" -ForegroundColor Green
Write-Host "=============================================" -ForegroundColor Green
Write-Host ""

$gw = Get-NetTCPConnection -LocalPort $GatewayPort -State Listen -EA SilentlyContinue
$ag = Get-NetTCPConnection -LocalPort $AgentPort -State Listen -EA SilentlyContinue
if (-not $gw -and -not $ag) {
    Write-Host "[OK] Both ports are free." -ForegroundColor Green
} else {
    Write-Host "[WARN] One or both ports still in use." -ForegroundColor Yellow
}