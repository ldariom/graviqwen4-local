<#
.SYNOPSIS
Start the lightweight React + Vite frontend in an external terminal.
#>
param(
    [int]$Port = 5173
)

$ErrorActionPreference = "Stop"

$frontendDir = (Resolve-Path (Join-Path $PSScriptRoot "..\frontend")).Path
Push-Location $frontendDir
try {
    Write-Host "Starting Vite frontend at http://127.0.0.1:${Port}..."
    & npm run dev -- --port $Port --host 127.0.0.1
}
finally {
    Pop-Location
}
