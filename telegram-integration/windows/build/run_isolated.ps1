[CmdletBinding()]
param(
    [string]$Executable = 'E:\BrilliantTelegramNativeBuild\out\Release\Telegram.exe',
    [string]$WorkDir = 'E:\BrilliantTelegramVisualSmoke'
)

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetPathRoot($WorkDir) -ne 'E:\') { throw 'Test profile must be on E:, not in the installed Telegram profile.' }
$expectedRoot = 'E:\BrilliantTelegramNativeBuild\out\'
$fullExe = [IO.Path]::GetFullPath($Executable)
if (-not $fullExe.StartsWith($expectedRoot, [StringComparison]::OrdinalIgnoreCase) -or
    [IO.Path]::GetFileName($fullExe) -ne 'Telegram.exe') {
    throw "Refusing to start an unverified executable outside the dedicated E: build tree: $fullExe"
}
if (-not (Test-Path -LiteralPath $fullExe -PathType Leaf)) {
    throw "Compiled Telegram.exe not found: $fullExe"
}

New-Item -ItemType Directory -Force $WorkDir | Out-Null
Write-Host "Starting patched exDesktop in independent profile: $WorkDir"
Write-Host 'No accounts are signed in automatically. Use a disposable test account only.'
Start-Process -FilePath $fullExe -WorkingDirectory (Split-Path -Parent $fullExe) -ArgumentList @('-workdir', ('"' + $WorkDir + '"'))
