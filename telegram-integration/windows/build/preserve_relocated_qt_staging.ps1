[CmdletBinding()]
param([string]$StagingRoot = 'E:\BrilliantTelegramNativeBuild')

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetFullPath($StagingRoot).TrimEnd('\') -ne 'E:\BrilliantTelegramNativeBuild') {
    throw 'Only the disposable E:\BrilliantTelegramNativeBuild checkout may be modified.'
}
$prepare = Join-Path $StagingRoot 'Telegram\build\prepare\prepare.py'
if (-not (Test-Path -LiteralPath $prepare)) { throw "Missing prepare script: $prepare" }
$revision = (& git -C $StagingRoot rev-parse HEAD).Trim()
if ($revision -ne '448b689412e49a9d5eeec00c35c2723956aeb5db') {
    throw "Unknown exDesktop revision: $revision"
}

# Fail BEFORE invoking `win.bat silent`. Without a completed cache key, the
# upstream script would recursively remove an ordinary unfinished Qt folder.
$key = 'E:\Libraries\win64\cache_keys\qt_6.12.0'
if (-not (Test-Path -LiteralPath $key)) {
    $qt = 'E:\Libraries\win64\qt_6.12.0'
    $expectedTarget = 'F:\BrilliantBuildRelocation\qt_6.12.0'
    $item = Get-Item -LiteralPath $qt -Force -ErrorAction SilentlyContinue
    if ($null -eq $item -or $item.LinkType -ne 'Junction' -or
            ([IO.Path]::GetFullPath([string]@($item.Target)[0]).TrimEnd('\') -ne $expectedTarget)) {
        throw 'Unfinished Qt stage must first be verified and redirected to F: using the exact NTFS junction; refusing a destructive silent rebuild.'
    }
    foreach ($required in @('CMakeCache.txt', 'build.ninja', 'qtbase\lib\Qt6Cored.lib')) {
        if (-not (Test-Path -LiteralPath (Join-Path $qt $required))) {
            throw "Preserved Qt source or Debug build is incomplete: $required"
        }
    }
    if (-not (Test-Path -LiteralPath 'E:\Libraries\win64\Qt-6.12.0\lib\Qt6Cored.lib')) {
        throw 'Previously installed Qt Debug library is missing. Refusing destructive resume.'
    }
}

# The upstream preparer treats an incomplete Qt stage as stale. With `silent`
# it would call `rmdir /S qt_6.12.0` and destroy our preserved Qt object cache.
# This narrow guard resumes ONLY the unfinished release build after a verified
# E:->F: junction. It deliberately refuses any other stale/forced Qt rebuild.
$needle = "        commands = removeDir(stage['name']) + '\n' + stage['commands']"
$guard = @'
        # BRILLIANT_QT_RELOCATION_RESUME_V1: preserve incomplete Qt build cache.
        if stage['name'] == 'qt_6.12.0':
            _qt_dir = os.path.join(stage['directory'], stage['name'])
            _qt_redirected = (os.path.realpath(_qt_dir).lower() != os.path.abspath(_qt_dir).lower())
            if _qt_redirected:
                _qt_cache_state = checkCacheKey(stage)
                if len(onlyStages) > 0 or _qt_cache_state not in ('Good', 'Stale'):
                    error('Refusing to overwrite an existing redirected Qt build directory.')
                if _qt_cache_state == 'Stale':
                    _qt_debug_lib = os.path.join(libsDir, 'Qt-6.12.0', 'lib', 'Qt6Cored.lib')
                    if (os.path.exists(keyPath(stage))
                            or not os.path.isfile(os.path.join(_qt_dir, 'CMakeCache.txt'))
                            or not os.path.isfile(_qt_debug_lib)):
                        error('Redirected Qt stage lacks a safe confirmed Debug build; no destructive rebuild allowed.')
                    commands = 'cd qt_6.12.0\ncmake --build .\ncmake --install .'
'@
$source = [IO.File]::ReadAllText($prepare)
if ($source.Contains('BRILLIANT_QT_RELOCATION_RESUME_V1')) {
    Write-Output 'Relocated Qt stage protection is already installed in staging.'
} else {
    $matchCount = [regex]::Matches($source, [regex]::Escape($needle)).Count
    if ($matchCount -ne 1) { throw "Unexpected preparer source; expected one safe injection point, got $matchCount" }
    $updated = $source.Replace($needle, $needle + "`n" + $guard.TrimEnd("`r", "`n"))
    [IO.File]::WriteAllText($prepare, $updated, (New-Object Text.UTF8Encoding($false)))
    Write-Output 'Added fail-closed resume guard for redirected Qt 6.12.0 to staging prepare.py.'
}
& python -B -m py_compile $prepare
if ($LASTEXITCODE -ne 0) { throw 'Qt resume guard is not valid Python.' }
& git -C $StagingRoot diff --check -- Telegram/build/prepare/prepare.py
if ($LASTEXITCODE -ne 0) { throw 'Qt resume guard contains whitespace errors.' }
