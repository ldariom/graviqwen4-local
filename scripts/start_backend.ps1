<#
.SYNOPSIS
Start the Qwen4 Local Antigravity FastAPI orchestration backend in an external terminal.
#>
param(
    [int]$Port = 8000,
    [string]$BindHost = "127.0.0.1",
    [switch]$NoReload
)

$ErrorActionPreference = "Stop"

if ($BindHost -ne "127.0.0.1") {
    throw "This local backend has no authentication and must bind to 127.0.0.1."
}

$backendDir = (Resolve-Path (Join-Path $PSScriptRoot "..\backend")).Path
$argsList = @("run", "--directory", $backendDir, "uvicorn", "app.main:app", "--host", $BindHost, "--port", "$Port")
if (-not $NoReload) {
    $appDir = Join-Path $backendDir "app"
    $argsList += @("--reload", "--reload-dir", $appDir)
}

Write-Host "Starting FastAPI backend at http://${BindHost}:${Port}..."
& uv @argsList
