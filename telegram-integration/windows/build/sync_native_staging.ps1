[CmdletBinding()]
param([string]$StagingRoot = 'E:\BrilliantTelegramNativeBuild')

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetFullPath($StagingRoot).TrimEnd('\') -ne 'E:\BrilliantTelegramNativeBuild') {
    throw 'Only the disposable E:\BrilliantTelegramNativeBuild checkout may be modified.'
}
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
$patchPath = Join-Path $projectRoot 'telegram-integration\windows\exdesktop-7.5.1.2-native.patch'
$headerPath = Join-Path $projectRoot 'telegram-integration\windows\brilliant_shared_controller.h'
$stagingHeader = Join-Path $StagingRoot 'Telegram\SourceFiles\exd\brilliant_shared_controller.h'
$expectedRevision = '448b689412e49a9d5eeec00c35c2723956aeb5db'
$actualRevision = (& git -C $StagingRoot rev-parse HEAD).Trim()
if ($actualRevision -ne $expectedRevision) { throw "Unexpected staging revision: $actualRevision" }
if (-not (Test-Path -LiteralPath $patchPath) -or -not (Test-Path -LiteralPath $headerPath)) {
    throw 'Canonical patch or controller header is missing.'
}

$paths = @(
    'Telegram/SourceFiles/exd/exd_plugins.cpp',
    'Telegram/SourceFiles/exd/exd_plugins.h',
    'Telegram/SourceFiles/exd/exd_plugins_ui.cpp',
    'Telegram/SourceFiles/exd/python/extera_host.py',
    'Telegram/SourceFiles/history/view/history_view_message.cpp',
    'Telegram/SourceFiles/data/data_session.cpp'
)
$patchPaths = @(Select-String -Path $patchPath -Pattern '^diff --git a/(.+?) b/' |
    ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique)
if (@(Compare-Object @($paths | Sort-Object) $patchPaths).Count -ne 0) {
    throw 'Canonical native patch changed its file scope; review the new paths before syncing.'
}
$dirty = @(& git -C $StagingRoot diff --name-only -- Telegram/SourceFiles)
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect staged native diff.' }
$unexpected = @($dirty | Where-Object { $_ -and $_ -notin $paths })
if ($unexpected.Count) { throw "Unexpected modifications in Telegram/SourceFiles: $($unexpected -join ', ')" }

$backupRoot = 'E:\BrilliantBuildCache'
if (-not (Test-Path -LiteralPath $backupRoot)) { throw "Backup directory missing: $backupRoot" }
$stamp = Get-Date -Format yyyyMMdd_HHmmss
$oldDiffPath = Join-Path $backupRoot "native_staging_before_sync_$stamp.patch"
$oldHeaderPath = Join-Path $backupRoot "native_header_before_sync_$stamp.h"
if (Test-Path -LiteralPath $stagingHeader) {
    Copy-Item -LiteralPath $stagingHeader -Destination $oldHeaderPath -ErrorAction Stop
}

# Use Python to preserve exact UTF-8/binary bytes in Git diffs; PS 5.1
# pipelines otherwise recode Git output and can corrupt non-ASCII patch text.
$dump = "import pathlib,subprocess,sys; pathlib.Path(sys.argv[2]).write_bytes(subprocess.check_output(['git','-C',sys.argv[1],'diff','--binary','--']+sys.argv[3:]))"
& python -B -c $dump $StagingRoot $oldDiffPath @paths
if ($LASTEXITCODE -ne 0) { throw 'Could not back up staged native diff.' }
$hasOldPatch = (Get-Item -LiteralPath $oldDiffPath).Length -gt 0
$oldReversed = $false
$newApplied = $false
try {
    if ($hasOldPatch) {
        & git -C $StagingRoot apply --reverse --check -- $oldDiffPath
        if ($LASTEXITCODE -ne 0) { throw 'Staging diff cannot be safely reversed.' }
        & git -C $StagingRoot apply --reverse -- $oldDiffPath
        if ($LASTEXITCODE -ne 0) { throw 'Failed to reverse old native changes.' }
        $oldReversed = $true
    }
    & git -C $StagingRoot apply --check --whitespace=error -- $patchPath
    if ($LASTEXITCODE -ne 0) { throw 'Current canonical patch does not apply to the restored staging files.' }
    & git -C $StagingRoot apply -- $patchPath
    if ($LASTEXITCODE -ne 0) { throw 'Failed to apply current canonical patch.' }
    $newApplied = $true
    Copy-Item -LiteralPath $headerPath -Destination $stagingHeader -Force
    & git -C $StagingRoot diff --check -- @paths
    if ($LASTEXITCODE -ne 0) { throw 'Updated staging native diff has whitespace errors.' }
} catch {
    $reason = $_
    if ($newApplied) { & git -C $StagingRoot apply --reverse -- $patchPath }
    if ($oldReversed) { & git -C $StagingRoot apply -- $oldDiffPath }
    if (Test-Path -LiteralPath $oldHeaderPath) {
        Copy-Item -LiteralPath $oldHeaderPath -Destination $stagingHeader -Force
    }
    throw $reason
}
Write-Output "Staging native patch synced to canonical revision; old diff backed up to $oldDiffPath"
Write-Output "Preserved dependency checkout, submodules, build caches and prepare.py override."
