$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
    & ".venv\Scripts\python.exe" -m pip install --upgrade pip
    & ".venv\Scripts\pip.exe" install -r requirements.txt
}

$BinDir = Join-Path $env:LOCALAPPDATA "PocketDesk\bin"
$CloudflaredExe = Join-Path $BinDir "cloudflared.exe"
$HasCloudflared = (Get-Command "cloudflared" -ErrorAction SilentlyContinue) -or (Test-Path $CloudflaredExe)

if (-not $HasCloudflared) {
    Write-Host "Downloading official cloudflared binary to $CloudflaredExe ..."
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
    $Url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
    Invoke-WebRequest -Uri $Url -OutFile $CloudflaredExe -UseBasicParsing
}

Write-Host "Starting PocketDesk Host Agent..."
& ".venv\Scripts\python.exe" -m agent
