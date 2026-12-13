[CmdletBinding()]
param(
    [string]$Staging = 'E:\BrilliantTelegramNativeBuild',
    [string]$Destination = 'F:\BrilliantBuildRelocation\telegram_out'
)

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetFullPath($Staging).TrimEnd('\') -ne 'E:\BrilliantTelegramNativeBuild' -or
    [IO.Path]::GetFullPath($Destination).TrimEnd('\') -ne 'F:\BrilliantBuildRelocation\telegram_out') {
    throw 'Only the known disposable native build output may be redirected.'
}
$link = Join-Path $Staging 'out'
if (-not (Test-Path -LiteralPath (Join-Path $Staging 'Telegram\configure.bat'))) {
    throw 'Staging checkout is not the expected exDesktop source tree.'
}
$existing = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
if ($null -ne $existing) {
    if ($existing.LinkType -ne 'Junction' -or [string]@($existing.Target)[0] -ne $Destination) {
        throw 'Existing native build output is not the expected F: junction; do not overwrite.'
    }
    Write-Output "Verified existing native output junction: $link -> $Destination"
    exit 0
}
if ((Get-PSDrive F).Free -lt 30GB) {
    throw 'Insufficient space on F: for the independent Telegram Release build output.'
}
if (Test-Path -LiteralPath $Destination) {
    throw 'Destination already exists; refusing to place a junction into an unverified directory.'
}
if ((Get-Process cmake,ninja,cl,link,robocopy,cargo,rustc -ErrorAction SilentlyContinue | Measure-Object).Count -ne 0) {
    throw 'Another compiler or file mover is still running; native junction cannot be created safely.'
}
New-Item -ItemType Directory -Path $Destination -Force | Out-Null
$output = (& cmd.exe /d /c ('mklink /J "' + $link + '" "' + $Destination + '"') 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) { throw "Unable to create native build junction: $output" }
$item = Get-Item -LiteralPath $link -Force
if ($item.LinkType -ne 'Junction' -or [string]@($item.Target)[0] -ne $Destination) {
    throw 'Unexpected NTFS reparse point after creating native build junction.'
}
$probe = '__brilliant_native_out_junction_probe__'
try {
    [IO.File]::WriteAllText((Join-Path $Destination $probe), 'verified', (New-Object Text.UTF8Encoding($false)))
    if ([IO.File]::ReadAllText((Join-Path $link $probe)) -ne 'verified') {
        throw 'NTFS junction does not support round-trip file access.'
    }
} finally {
    Remove-Item -LiteralPath (Join-Path $Destination $probe) -ErrorAction SilentlyContinue
}
Write-Output "Native CMake build output redirected to F: using verified junction: $link -> $Destination"
