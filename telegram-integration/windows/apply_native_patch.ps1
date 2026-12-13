[CmdletBinding()]
param(
    [string]$SourceRepo = 'E:\BrilliantTelegramSrc',
    [string]$StagingRoot = 'E:\BrilliantTelegramNativeBuild'
)

$ErrorActionPreference = 'Stop'
$ExpectedCommit = '448b689412e49a9d5eeec00c35c2723956aeb5db'
$SourceRepo = (Resolve-Path -LiteralPath $SourceRepo).Path

if ([IO.Path]::GetPathRoot($StagingRoot) -ne 'E:\') {
    throw 'Native staging must be on E:; C: and D: are not used.'
}
if (Test-Path -LiteralPath $StagingRoot) {
    throw "Refusing to overwrite existing staging directory: $StagingRoot"
}

$ActualCommit = (& git -C $SourceRepo rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $ActualCommit -ne $ExpectedCommit) {
    throw "Expected exDesktop v7.5.1.2 commit $ExpectedCommit; found $ActualCommit"
}

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Patch = Join-Path $Here 'exdesktop-7.5.1.2-native.patch'
$Header = Join-Path $Here 'brilliant_shared_controller.h'
$HeaderTarget = Join-Path $StagingRoot 'Telegram\SourceFiles\exd\brilliant_shared_controller.h'

& git clone --shared --no-hardlinks --no-checkout $SourceRepo $StagingRoot
if ($LASTEXITCODE -ne 0) {
    throw 'Could not clone pristine source into isolated E: staging.'
}

& git -C $StagingRoot checkout --detach $ExpectedCommit
if ($LASTEXITCODE -ne 0) {
    throw 'Could not checkout the exact exDesktop v7.5.1.2 commit in staging.'
}

if (Test-Path -LiteralPath $HeaderTarget) {
    throw "Unexpected existing native header in fresh worktree: $HeaderTarget"
}
Copy-Item -LiteralPath $Header -Destination $HeaderTarget

& git -C $StagingRoot apply --check $Patch
if ($LASTEXITCODE -ne 0) {
    throw 'Native patch did not apply cleanly. The staging worktree was left untouched by the patch.'
}

& git -C $StagingRoot apply $Patch
if ($LASTEXITCODE -ne 0) {
    throw 'Native patch application failed. Inspect the isolated E: worktree.'
}

& git -C $StagingRoot diff --check
if ($LASTEXITCODE -ne 0) {
    throw 'git diff --check found whitespace errors in the native source patch.'
}

Write-Host "Prepared isolated exDesktop source patch at: $StagingRoot"
Write-Host 'No installed Telegram, profile or tdata was accessed.'
Write-Host 'This script does not build, launch or install the client.'
& git -C $StagingRoot status --short
