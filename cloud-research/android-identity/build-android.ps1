param(
    [switch]$InstallOnA55
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$tools = 'E:\BrilliantAndroidTools'
$stage = Join-Path $tools 'build-work\android-identity'
$env:JAVA_HOME = Join-Path $tools 'jdk\jdk-17.0.21.1+2'
$env:ANDROID_SDK_ROOT = Join-Path $tools 'sdk'
$env:ANDROID_HOME = $env:ANDROID_SDK_ROOT
$env:ANDROID_USER_HOME = Join-Path $tools 'android-user'
$env:GRADLE_USER_HOME = Join-Path $tools 'gradle-cache'
$env:PATH = (Join-Path $env:JAVA_HOME 'bin') + ';' + $env:PATH
$gradle = Join-Path $tools 'gradle\gradle-8.10.2\bin\gradle.bat'
$adb = Join-Path $env:ANDROID_SDK_ROOT 'platform-tools\adb.exe'
$androidJar = Join-Path $env:ANDROID_SDK_ROOT 'platforms\android-35\android.jar'
foreach ($required in @($gradle, $adb, $androidJar, (Join-Path $env:JAVA_HOME 'bin\javac.exe'))) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Required Android tool missing: $required" }
}

# AGP 8.7.3 intentionally rejects non-ASCII Windows project paths.
# Build only a source COPY in an ASCII staging directory on E:, not by
# renaming/moving the user's real project and not in any other app's data.
New-Item -ItemType Directory -Force -Path $stage | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stage 'app') | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'settings.gradle') -Destination $stage -Force
Copy-Item -LiteralPath (Join-Path $root 'gradle.properties') -Destination $stage -Force
& robocopy.exe (Join-Path $root 'app') (Join-Path $stage 'app') /E /XD build .gradle /NFL /NDL /NJH /NJS /NC /NS /NP
if ($LASTEXITCODE -ge 8) { throw "Failed to mirror Android source, robocopy=$LASTEXITCODE" }

Push-Location $stage
try {
    & $gradle --no-daemon --offline --console plain :app:testDebugUnitTest :app:assembleDebug
    if ($LASTEXITCODE -ne 0) { throw "Android Gradle build failed, exit=$LASTEXITCODE" }
    $resultRoot = Join-Path $stage 'app\build\test-results\testDebugUnitTest'
    $reports = @(Get-ChildItem -LiteralPath $resultRoot -Filter 'TEST-*.xml')
    if ($reports.Count -lt 2) { throw "Not all Android JUnit reports were generated" }
    $count = 0; $fail = 0; $errors = 0
    foreach ($report in $reports) {
        [xml]$result = Get-Content -LiteralPath $report.FullName
        $count += [int]$result.testsuite.tests
        $fail += [int]$result.testsuite.failures
        $errors += [int]$result.testsuite.errors
    }
    if ($count -lt 8 -or $fail -ne 0 -or $errors -ne 0) {
        throw "Android JUnit not successful: count=$count fail=$fail errors=$errors"
    }
    $sourceApk = Join-Path $stage 'app\build\outputs\apk\debug\app-debug.apk'
    if (-not (Test-Path -LiteralPath $sourceApk)) { throw 'APK not generated' }
    $dist = Join-Path $root 'dist'
    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    $target = Join-Path $dist 'brilliant-identity-debug.apk'
    Copy-Item -LiteralPath $sourceApk -Destination $target -Force
    Write-Output "SUCCESS: $count Android JUnit tests, $target"
    Write-Output "APK SHA256: $((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash)"
    if ($InstallOnA55) {
        Write-Output 'Installing only the unique package org.brilliant.identity (no OAuth or cloud inference).'
        & $adb install -r $target
        if ($LASTEXITCODE -ne 0) { throw 'ADB install failed' }
        & $adb shell am start -n org.brilliant.identity/.MainActivity
        if ($LASTEXITCODE -ne 0) { throw 'ADB app launch failed' }
        Write-Output 'A55 activity launched. OAuth gates remain disabled in MobileConfig.java.'
    }
}
finally { Pop-Location }
