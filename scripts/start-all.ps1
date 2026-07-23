<#
.SYNOPSIS
    Start BOTH servers: FastAPI Gateway (8035) + Vibe-Trading Agent (8060).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\start-all.ps1
#>

[CmdletBinding()]
param(
    [int]$GatewayPort = 8035,
    [int]$AgentPort   = 8060
)

$ErrorActionPreference = "Stop"
$ScriptDir   = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir

Write-Host ""
Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  Starting Both Vibe-Trading Servers" -ForegroundColor Cyan
Write-Host "  Gateway (login/auth):  port $GatewayPort" -ForegroundColor Cyan
Write-Host "  Agent (vibe-trading):  port $AgentPort" -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan
Write-Host ""

Write-Host "[1/2] Starting Agent on port $AgentPort ..." -ForegroundColor Yellow
& powershell.exe -ExecutionPolicy Bypass -NoProfile -File (Join-Path $ScriptDir "start-server.ps1") -Port $AgentPort

Write-Host ""

Write-Host "[2/2] Starting Gateway on port $GatewayPort ..." -ForegroundColor Yellow
& powershell.exe -ExecutionPolicy Bypass -NoProfile -File (Join-Path $ScriptDir "start-gateway.ps1") -Port $GatewayPort

Write-Host ""
Write-Host "=============================================" -ForegroundColor Green
Write-Host "  Both servers started!" -ForegroundColor Green
Write-Host "  Gateway:  http://127.0.0.1:$GatewayPort" -ForegroundColor White
Write-Host "  Agent:    http://127.0.0.1:$AgentPort" -ForegroundColor White
Write-Host "  Docs:     http://127.0.0.1:$GatewayPort/api/v1/docs" -ForegroundColor White
Write-Host "=============================================" -ForegroundColor Green
Write-Host ""
Write-Host "To stop: powershell -ExecutionPolicy Bypass -File .\scripts\stop-all.ps1" -ForegroundColor Yellow
Write-Host ""

Start-Sleep -Seconds 5
$gw = Get-NetTCPConnection -LocalPort $GatewayPort -State Listen -EA SilentlyContinue
$ag = Get-NetTCPConnection -LocalPort $AgentPort -State Listen -EA SilentlyContinue
if ($gw -and $ag) {
    Write-Host "[OK] Both servers are listening." -ForegroundColor Green
} else {
    Write-Host "[WARN] One or both servers not yet listening." -ForegroundColor Yellow
}