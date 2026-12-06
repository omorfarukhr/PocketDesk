param(
    [switch]$BumpPatch
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$AndroidDir = Join-Path $RepoRoot "android"
$DistDir = Join-Path $RepoRoot "dist"
$AppGradle = Join-Path $AndroidDir "app\build.gradle.kts"

$GradleText = Get-Content $AppGradle -Raw
$CodeMatch = [regex]::Match($GradleText, 'versionCode\s*=\s*(\d+)')
$VerMatch = [regex]::Match($GradleText, 'versionName\s*=\s*"([^"]+)"')
$VersionCode = if ($CodeMatch.Success) { [int]$CodeMatch.Groups[1].Value } else { 1 }
$Version = if ($VerMatch.Success) { $VerMatch.Groups[1].Value } else { "0.2.0" }

if ($BumpPatch) {
    $Parts = $Version.Split(".")
    if ($Parts.Length -eq 3) {
        $Version = "$($Parts[0]).$($Parts[1]).$([int]$Parts[2] + 1)"
    }
    $VersionCode += 1
    $GradleText = [regex]::Replace($GradleText, 'versionCode\s*=\s*\d+', "versionCode = $VersionCode")
    $GradleText = [regex]::Replace($GradleText, 'versionName\s*=\s*"[^"]+"', "versionName = `"$Version`"")
    Set-Content -Path $AppGradle -Value $GradleText -Encoding UTF8 -NoNewline
    Write-Host "Bumped Android version to v$Version (versionCode=$VersionCode)"
}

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

$ApkDir = Join-Path $AndroidDir "app\build\outputs\apk\debug"
$BuiltApk = Get-ChildItem $ApkDir -Filter "*.apk" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $BuiltApk) {
    throw "Expected APK not found in $ApkDir"
}

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
Remove-Item (Join-Path $DistDir "PocketDesk*.apk") -Force -ErrorAction SilentlyContinue
$OutApk = Join-Path $DistDir "PocketDesk-v$Version.apk"
Copy-Item $BuiltApk.FullName $OutApk -Force
Write-Host "Built APK ready at: $OutApk"
