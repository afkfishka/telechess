[CmdletBinding()]
param([string]$StagingRoot = 'E:\BrilliantTelegramNativeBuild')

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetFullPath($StagingRoot).TrimEnd('\') -ne 'E:\BrilliantTelegramNativeBuild') {
    throw 'Only the disposable E:\BrilliantTelegramNativeBuild checkout may be modified.'
}
$prepare = Join-Path $StagingRoot 'Telegram\build\prepare\prepare.py'
if (-not (Test-Path -LiteralPath $prepare)) { throw "Missing official prepare script: $prepare" }
$revision = (& git -C $StagingRoot rev-parse HEAD).Trim()
if ($revision -ne '448b689412e49a9d5eeec00c35c2723956aeb5db') {
    throw "Unknown exDesktop revision: $revision"
}

$source = [IO.File]::ReadAllText($prepare)
$needle = '    SET "ToolsetProp="'
$replace = $needle + "`nwin64:`n" + '    SET "ToolsetProp=/property:PlatformToolset=v145"'
$existing = [regex]::Matches($source, [regex]::Escape($replace)).Count
if ($existing -eq 2) {
    Write-Output 'MSVC v145 staging override already present.'
} elseif ($existing -ne 0 -or [regex]::Matches($source, [regex]::Escape($needle)).Count -ne 2) {
    throw 'Unexpected prepare.py contents; refusing a blind toolchain edit.'
} else {
    [IO.File]::WriteAllText($prepare, $source.Replace($needle, $replace), (New-Object Text.UTF8Encoding($false)))
    Write-Output 'Applied MSVC v145 override to only two Windows dependency stages (LZMA, Breakpad).'
}

& git -C $StagingRoot diff --check -- Telegram/build/prepare/prepare.py
if ($LASTEXITCODE -ne 0) { throw 'MSVC v145 override created whitespace errors.' }

# The upstream patches repository generates libvpx VS 2022 projects with v143,
# although only MSVC v145 is installed on this machine. Make the minimal
# retargeting at generation time, not by editing generated .vcxproj files.
# This is a disposable E: dependency clone, never the pristine source tree.
$libvpxScript = 'E:\Libraries\win64\patches\build_libvpx_win.sh'
if (Test-Path -LiteralPath $libvpxScript) {
    $scriptText = [IO.File]::ReadAllText($libvpxScript)
    $normalized = $scriptText.Replace("`r`n", "`n")
    $anchor = '--size-limit=4096x4096' + "`n`n" + 'make -j$NUMBER_OF_PROCESSORS'
    $fix = @'
--size-limit=4096x4096

# Local MSVC 2026 compatibility: the upstream VS 2022 generator hardcodes v143.
if [ "$TOOLCHAIN" = "x86_64-win64-vs17" ]; then
  make -j$NUMBER_OF_PROCESSORS NO_LAUNCH_DEVENV=1
  grep -q '<PlatformToolset>v143</PlatformToolset>' vpx.vcxproj || exit 78
  grep -q '<PlatformToolset>v143</PlatformToolset>' vpxrc.vcxproj || exit 78
  sed -i 's/<PlatformToolset>v143<\/PlatformToolset>/<PlatformToolset>v145<\/PlatformToolset>/g' vpx.vcxproj vpxrc.vcxproj
fi

make -j$NUMBER_OF_PROCESSORS
'@
    if ($normalized.Contains($fix.TrimEnd("`r", "`n"))) {
        Write-Output 'libvpx v145 generation override already present.'
    } elseif ($normalized.Contains('  make -j$NUMBER_OF_PROCESSORS vpx.sln' + "`n" + '  grep -q')) {
        [IO.File]::WriteAllText($libvpxScript, $normalized.Replace('  make -j$NUMBER_OF_PROCESSORS vpx.sln', '  make -j$NUMBER_OF_PROCESSORS NO_LAUNCH_DEVENV=1'), (New-Object Text.UTF8Encoding($false)))
        Write-Output 'libvpx now generates project files without invoking MSBuild before retargeting.'
    } elseif ($normalized.Contains('if [ "$TOOLCHAIN" = "x86_64-win64-vs17" ]; then' + "`n" + '  grep -q')) {
        $before = 'if [ "$TOOLCHAIN" = "x86_64-win64-vs17" ]; then' + "`n" + '  grep -q'
        $after = 'if [ "$TOOLCHAIN" = "x86_64-win64-vs17" ]; then' + "`n" + '  make -j$NUMBER_OF_PROCESSORS vpx.sln' + "`n" + '  grep -q'
        [IO.File]::WriteAllText($libvpxScript, $normalized.Replace($before, $after), (New-Object Text.UTF8Encoding($false)))
        Write-Output 'Updated libvpx override to generate VS projects before retargeting.'
    } elseif ($normalized.Contains($anchor)) {
        $updated = $normalized.Replace($anchor, $fix.TrimEnd("`r", "`n"))
        [IO.File]::WriteAllText($libvpxScript, $updated, (New-Object Text.UTF8Encoding($false)))
        Write-Output 'Retargeted generated libvpx MSBuild projects to installed v145.'
    } else {
        throw 'Unexpected libvpx build script; refusing unverified retargeting.'
    }
} else {
    Write-Output 'libvpx scripts not yet downloaded; run this helper again after patches stage.'
}
