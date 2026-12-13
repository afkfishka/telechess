[CmdletBinding()]
param(
    [string]$NugetTools = 'E:\BrilliantBuildCache\python311_nuget\python.3.11.9\tools',
    [string]$EmbeddedZip = 'E:\BrilliantBuildCache\python-3.11.9-embed-amd64.zip',
    [string]$Target = 'E:\Libraries\win64\python311'
)

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetPathRoot($Target) -ne 'E:\') { throw 'Embedded runtime target must stay on E:.' }
if (-not (Test-Path -LiteralPath (Join-Path $NugetTools 'include\Python.h'))) { throw 'Python 3.11 include files missing.' }
if (-not (Test-Path -LiteralPath (Join-Path $NugetTools 'libs\python311.lib'))) { throw 'Python 3.11 link library missing.' }
if (-not (Test-Path -LiteralPath $EmbeddedZip)) { throw 'Official 3.11 embeddable archive missing.' }

$include = Join-Path $Target 'include'
$libs = Join-Path $Target 'libs'
$embed = Join-Path $Target 'embed'
if (Test-Path -LiteralPath $Target) { throw "Refusing to overwrite an existing Python runtime: $Target" }
New-Item -ItemType Directory -Force $Target | Out-Null
Copy-Item -LiteralPath (Join-Path $NugetTools 'include') -Destination $include -Recurse
Copy-Item -LiteralPath (Join-Path $NugetTools 'libs') -Destination $libs -Recurse
New-Item -ItemType Directory -Force $embed | Out-Null
Expand-Archive -LiteralPath $EmbeddedZip -DestinationPath $embed

foreach ($required in @('include\Python.h', 'libs\python311.lib', 'embed\python311.dll', 'embed\python311.zip', 'embed\python.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Target $required))) { throw "Incomplete Python runtime: $required" }
}
& (Join-Path $embed 'python.exe') -c 'import sys, json, ssl; assert sys.version_info[:2] == (3, 11); print(sys.version)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 embedded interpreter smoke test failed.' }
Write-Output "Verified Python 3.11 headers, linker and embed runtime at: $Target"
