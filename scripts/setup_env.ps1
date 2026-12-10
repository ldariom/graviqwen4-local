$ErrorActionPreference = "Stop"

Write-Host "=== Phase 0: Qwen4 Local environment setup ==="

# 1. Check/install ripgrep (rg)
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
$winGetRg = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\rg.exe"
$rgCmd = Get-Command rg -ErrorAction SilentlyContinue
if (-not $rgCmd -and -not (Test-Path $winGetRg)) {
    Write-Host "[1/3] Installing ripgrep (BurntSushi.ripgrep.MSVC) via winget..."
    winget install --id BurntSushi.ripgrep.MSVC --exact --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne -1978335189) {
        throw "Error installing ripgrep via winget (exit code $LASTEXITCODE)."
    }
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
} else {
    $rgLoc = if ($rgCmd) { $rgCmd.Source } else { $winGetRg }
    Write-Host "[1/3] ripgrep already available at: $rgLoc"
}

# 2. Download and extract llama.cpp b12977 (Windows x64 CUDA 13.5 + cudart)
$llamaDir = "C:\tools\llama.cpp"
$dlDir = Join-Path $llamaDir "_downloads"
$llamaServerExe = Join-Path $llamaDir "llama-server.exe"

if (-not (Test-Path $llamaDir)) { New-Item -ItemType Directory -Path $llamaDir -Force | Out-Null }
if (-not (Test-Path $dlDir)) { New-Item -ItemType Directory -Path $dlDir -Force | Out-Null }

if (-not (Test-Path $llamaServerExe)) {
    Write-Host "[2/3] Downloading llama.cpp b12977 CUDA 13.5 + cudart from GitHub..."
    gh release download b12977 `
        --repo ggml-org/llama.cpp `
        -p "llama-b12977-bin-win-cuda-13.5-x64.zip" `
        -p "cudart-llama-bin-win-cuda-13.5-x64.zip" `
        -D $dlDir `
        --clobber
    if ($LASTEXITCODE -ne 0) {
        throw "Error downloading llama.cpp b12977 with gh (exit code $LASTEXITCODE)."
    }

    $llamaZip = Join-Path $dlDir "llama-b12977-bin-win-cuda-13.5-x64.zip"
    $cudartZip = Join-Path $dlDir "cudart-llama-bin-win-cuda-13.5-x64.zip"

    Write-Host "Extracting $llamaZip to $llamaDir..."
    Expand-Archive -Path $llamaZip -DestinationPath $llamaDir -Force

    Write-Host "Extracting $cudartZip to $llamaDir..."
    Expand-Archive -Path $cudartZip -DestinationPath $llamaDir -Force

    # If Expand-Archive created subfolders, move binaries/DLLs to the root directory C:\tools\llama.cpp
    if (-not (Test-Path $llamaServerExe)) {
        $foundServer = Get-ChildItem -Path $llamaDir -Filter "llama-server.exe" -Recurse | Select-Object -First 1
        if ($null -eq $foundServer) {
            throw "llama-server.exe was not found after extracting files to $llamaDir."
        }
        $nestedDir = $foundServer.Directory.FullName
        Write-Host "Moving files from subfolder $nestedDir to $llamaDir..."
        Get-ChildItem -Path $nestedDir | Move-Item -Destination $llamaDir -Force
    }

    # Check for cudart DLLs in subfolders
    $cudartTop = Get-ChildItem -Path $llamaDir -Filter "cudart64_*.dll" -File
    if ($cudartTop.Count -eq 0) {
        $nestedDlls = Get-ChildItem -Path $llamaDir -Filter "*.dll" -Recurse -File | Where-Object { $_.Directory.FullName -ne $llamaDir }
        foreach ($dll in $nestedDlls) {
            Move-Item -Path $dll.FullName -Destination $llamaDir -Force
        }
    }
} else {
    Write-Host "[2/3] llama-server.exe already exists at: $llamaServerExe"
}

if (-not (Test-Path $llamaServerExe)) {
    throw "Missing $llamaServerExe after installation."
}
$cudartCheck = Get-ChildItem -Path $llamaDir -Filter "cudart64_*.dll" -File
if ($cudartCheck.Count -eq 0) {
    throw "No cudart64_*.dll files were found in $llamaDir."
}
Write-Host "Verified llama-server.exe and $($cudartCheck.Count) cudart64_*.dll file(s) in $llamaDir."

# 3. Download the Qwen4-35B-A3B GGUF files (UD-IQ3_XXS + mmproj-F16) to C:\models\qwen4 with the parallel Range downloader
$modelsDir = "C:\models\qwen4"
if (-not (Test-Path $modelsDir)) { New-Item -ItemType Directory -Path $modelsDir -Force | Out-Null }

$staleHfCache = Join-Path $modelsDir ".cache"
if (Test-Path $staleHfCache) {
    Remove-Item -Path $staleHfCache -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "[3/3] Downloading Qwen4-35B-A3B-UD-IQ3_XXS (2 shards) and mmproj-F16.gguf to $modelsDir..."
$downloaderScript = Join-Path $PSScriptRoot "download_models.py"
uv run --with httpx python $downloaderScript
if ($LASTEXITCODE -ne 0) {
    throw "Error running download_models.py (exit code $LASTEXITCODE)."
}

Write-Host "=== Setup completed successfully ==="
