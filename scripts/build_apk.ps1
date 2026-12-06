$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$AndroidDir = Join-Path $RepoRoot "android"
$DistDir = Join-Path $RepoRoot "dist"

$SdkPath = $env:ANDROID_HOME
if (-not $SdkPath) {
    $SdkPath = Join-Path $env:LOCALAPPDATA "Android\Sdk"
}
if (-not (Test-Path $SdkPath)) {
    throw "Android SDK not found. Set ANDROID_HOME or install Android SDK."
}

$LocalProps = Join-Path $AndroidDir "local.properties"
$EscapedSdk = $SdkPath -replace "\\", "/"
"sdk.dir=$EscapedSdk" | Set-Content -Path $LocalProps -Encoding ASCII

$GradleBat = Get-ChildItem "$env:USERPROFILE\.gradle\wrapper\dists" -Recurse -Filter "gradle.bat" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending |
    Select-Object -First 1 -ExpandProperty FullName

if (-not $GradleBat) {
    $Cmd = Get-Command gradle -ErrorAction SilentlyContinue
    if ($Cmd) { $GradleBat = $Cmd.Source }
}
if (-not $GradleBat) {
    throw "Gradle executable not found. Install Gradle or open android/ once in Android Studio."
}

Push-Location $AndroidDir
try {
    & $GradleBat assembleDebug
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle assembleDebug failed."
    }
} finally {
    Pop-Location
}

$BuiltApk = Join-Path $AndroidDir "app\build\outputs\apk\debug\app-debug.apk"
if (-not (Test-Path $BuiltApk)) {
    throw "Expected APK not found at $BuiltApk"
}

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
$OutApk = Join-Path $DistDir "PocketDesk.apk"
Copy-Item $BuiltApk $OutApk -Force
Write-Host "Built APK ready at: $OutApk"
