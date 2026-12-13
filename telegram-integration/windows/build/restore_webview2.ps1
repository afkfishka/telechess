[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$out = 'E:\BrilliantTelegramNativeBuild\out'
$expected = Join-Path $out 'packages\Microsoft.Web.WebView2'
$versioned = Join-Path $out 'packages\Microsoft.Web.WebView2.1.0.1901.177'
$libRelative = 'build\native\x64\WebView2LoaderStatic.lib'
$output = Join-Path $expected $libRelative
$nuget = 'E:\ThirdParty\NuGet\nuget.exe'
$root = Get-Item -LiteralPath $out -Force -ErrorAction Stop
if ($root.LinkType -ne 'Junction' -or
    [string]@($root.Target)[0] -ne 'F:\BrilliantBuildRelocation\telegram_out') {
    throw 'Native build output is not the expected F: NTFS junction.'
}
if (Test-Path -LiteralPath $output -PathType Leaf) {
    Write-Output "WebView2 1.0.1901.177 native static library ready: $output"
    exit 0
}
if (Test-Path -LiteralPath $expected) {
    throw 'Incomplete existing WebView2 package folder; no unsafe overwrite.'
}
if (-not (Test-Path -LiteralPath $nuget -PathType Leaf)) {
    throw 'Verified NuGet.exe missing.'
}

# CMake uses -ExcludeVersion but local NuGet may otherwise have zero sources
# and/or treat a versioned package as already installed. Use only Microsoft's
# exact package from the official NuGet HTTPS feed; keep temp/cache on E:.
$env:TEMP = 'E:\BrilliantBuildCache\tmp'
$env:TMP = $env:TEMP
$env:NUGET_PACKAGES = 'E:\BrilliantBuildCache\nuget-packages'
$env:NUGET_HTTP_CACHE_PATH = 'E:\BrilliantBuildCache\nuget-http'
$packageFolder = Join-Path $out 'packages'
if (-not (Test-Path -LiteralPath $versioned)) {
    & $nuget install Microsoft.Web.WebView2 -Version 1.0.1901.177 `
        -Source 'https://api.nuget.org/v3/index.json' `
        -OutputDirectory $packageFolder -ExcludeVersion -NonInteractive
    if ($LASTEXITCODE -ne 0) { throw "Official NuGet restore failed: $LASTEXITCODE" }
}
if (-not (Test-Path -LiteralPath $output -PathType Leaf)) {
    $fromLib = Join-Path $versioned $libRelative
    if (-not (Test-Path -LiteralPath $fromLib -PathType Leaf)) {
        throw 'Official NuGet package lacks required x64 static library.'
    }
    Rename-Item -LiteralPath $versioned -NewName 'Microsoft.Web.WebView2' -ErrorAction Stop
}
if (-not (Test-Path -LiteralPath $output -PathType Leaf)) {
    throw 'NuGet restore did not produce the native WebView2 link input.'
}
Write-Output "Verified native WebView2 library: $output"
