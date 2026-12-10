<#
.SYNOPSIS
Start llama-server.exe locally with the calibrated Qwen4-35B-A3B profile (model + mmproj-F16).
Designed to run manually in an external terminal.

Read the model and parameters from the active profile: config/llama_profile.local.json if present
(machine-specific profile generated with calibrate_vram.py --profile-out), otherwise the reference profile
config/llama_profile.json (UD-IQ3_XXS on RTX 5070 Ti). Explicit parameters take priority.

Phase 0 note: with --n-cpu-moe 28 on RTX 5070 Ti (16 GB VRAM), MTP OFF achieves 63.51 tok/s
versus 58.86 tok/s with MTP on, saving ~1.2 GB VRAM and more than 1.2 GB RAM.
Therefore MTP is disabled in the reference profile and can be enabled with -EnableMtp
or with "mtp_enabled": true in the profile.
#>
param(
    [int]$ContextSize = 0,
    [int]$Port = 0,
    [int]$NCpuMoe = -1,
    [string]$BindHost = "",
    [switch]$EnableMtp
)

$ErrorActionPreference = "Stop"

$configDir = Join-Path $PSScriptRoot "..\config"
$profilePath = Join-Path $configDir "llama_profile.local.json"
if (-not (Test-Path $profilePath)) { $profilePath = Join-Path $configDir "llama_profile.json" }
$llamaProfile = Get-Content -Raw -Encoding UTF8 $profilePath | ConvertFrom-Json

$llamaExe = $llamaProfile.llama_server_exe
$modelPath = $llamaProfile.model_path
$mmprojPath = $llamaProfile.mmproj_path
if ($ContextSize -le 0) { $ContextSize = [int]$llamaProfile.ctx_size }
if ($Port -le 0) { $Port = [int]$llamaProfile.port }
if ($NCpuMoe -lt 0) { $NCpuMoe = [int]$llamaProfile.n_cpu_moe }
if (-not $BindHost) { $BindHost = $llamaProfile.host }
if ($BindHost -ne "127.0.0.1") {
    throw "This local model server must bind to 127.0.0.1."
}
$useMtp = $EnableMtp.IsPresent -or [bool]$llamaProfile.mtp_enabled

if (-not (Test-Path $llamaExe)) { throw "Missing $llamaExe. Run scripts/setup_env.ps1 first." }
if (-not (Test-Path $modelPath)) { throw "Missing $modelPath. Run scripts/setup_env.ps1 first." }
if (-not (Test-Path $mmprojPath)) { throw "Missing $mmprojPath. Run scripts/setup_env.ps1 first." }

$argsList = @(
    "-m", $modelPath,
    "--mmproj", $mmprojPath,
    "-c", "$ContextSize",
    "-np", "1",
    "-ngl", "99",
    "--n-cpu-moe", "$NCpuMoe",
    "--load-mode", "mmap",
    "--lazy-mode", "on",
    "-ot", "per_layer_token_embd=CPU",
    "--flash-attn", "on",
    "--jinja",
    "--reasoning-format", "deepseek",
    "--metrics",
    "--host", $BindHost,
    "--port", "$Port"
)

if ($useMtp) {
    $argsList += @("--spec-type", "draft-mtp", "--spec-draft-n-max", "3")
}

Write-Host "Profile: $profilePath"
Write-Host "Starting llama-server at http://${BindHost}:${Port} (ctx=$ContextSize, n-cpu-moe=$NCpuMoe, mtp=$useMtp)..."
& $llamaExe @argsList
