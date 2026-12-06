$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
    & ".venv\Scripts\python.exe" -m pip install --upgrade pip
    & ".venv\Scripts\pip.exe" install -r requirements.txt
}

$PyInstallerExe = Join-Path $RepoRoot ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstallerExe)) {
    Write-Host "Installing PyInstaller..."
    & ".venv\Scripts\pip.exe" install pyinstaller
}

$PyProjectText = Get-Content (Join-Path $RepoRoot "pyproject.toml") -Raw
$VerMatch = [regex]::Match($PyProjectText, 'version\s*=\s*"([^"]+)"')
$Version = if ($VerMatch.Success) { $VerMatch.Groups[1].Value } else { "0.1.0" }

& ".venv\Scripts\python.exe" scripts\generate_icons.py

$ExeBaseName = "PocketDesk-v$Version"
$DistDir = Join-Path $RepoRoot "dist"
$WebArg = "$(Join-Path $RepoRoot 'web');web"
$IconPath = Join-Path $RepoRoot "web\icons\pocketdesk.ico"
Remove-Item (Join-Path $DistDir "PocketDesk*.exe") -Force -ErrorAction SilentlyContinue

& $PyInstallerExe `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name $ExeBaseName `
    --icon $IconPath `
    --add-data $WebArg `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.loops" `
    --hidden-import "uvicorn.loops.auto" `
    --hidden-import "uvicorn.protocols" `
    --hidden-import "uvicorn.protocols.http" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.protocols.websockets" `
    --hidden-import "uvicorn.protocols.websockets.auto" `
    --hidden-import "uvicorn.lifespan" `
    --hidden-import "uvicorn.lifespan.on" `
    --hidden-import "pystray._win32" `
    --hidden-import "pycaw" `
    --hidden-import "comtypes" `
    --hidden-import "winpty" `
    --distpath $DistDir `
    --workpath (Join-Path $RepoRoot "build\pyinstaller") `
    --specpath (Join-Path $RepoRoot "build") `
    agent\__main__.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed."
}

$OutExe = Join-Path $DistDir "$ExeBaseName.exe"
Write-Host "Standalone Windows EXE ready at: $OutExe"
