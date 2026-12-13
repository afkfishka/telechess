[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$staging = 'E:\BrilliantTelegramNativeBuild'
$source = Join-Path $staging 'cmake\options_win.cmake'
$backup = 'E:\BrilliantBuildCache\options_win_before_low_memory_link_20261212.cmake'
$pristine = 'E:\BrilliantTelegramSrc'
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw "Exact exDesktop staging CMake file missing: $source"
}
if (-not (Test-Path -LiteralPath (Join-Path $pristine '.git'))) {
    throw 'Pristine exDesktop source not found; refusing unknown staging.'
}
$before = '$<$<NOT:$<AND:$<CONFIG:Debug>,$<OR:$<BOOL:${build_win64}>,$<BOOL:${build_winarm}>>>>:$<IF:$<BOOL:$<GENEX_EVAL:$<TARGET_PROPERTY:MSVC_DEBUG_INFORMATION_FORMAT>>>,/DEBUG,/DEBUG:NONE>>'
$after = '$<$<NOT:$<AND:$<CONFIG:Debug>,$<OR:$<BOOL:${build_win64}>,$<BOOL:${build_winarm}>>>>:/DEBUG:NONE>'
$content = [IO.File]::ReadAllText($source)
if ($content.Contains($after)) {
    Write-Output 'Native test Release linker already configured with /DEBUG:NONE (no debug PDB).'
    exit 0
}
if (-not $content.Contains($before) -or
    ([regex]::Matches($content, [regex]::Escape($before))).Count -ne 1) {
    throw 'Unexpected exDesktop Release linker option: refusing broad modifications.'
}
if (Test-Path -LiteralPath $backup) {
    if ([IO.File]::ReadAllText($backup) -ne $content) {
        throw 'Preexisting CMake backup does not match staging; refusing overwrite.'
    }
} else {
    [IO.File]::WriteAllText($backup, $content, (New-Object Text.UTF8Encoding($false)))
}
[IO.File]::WriteAllText($source, $content.Replace($before, $after), (New-Object Text.UTF8Encoding($false)))
Write-Output 'Release (non-Debug) now links with /DEBUG:NONE to avoid an enormous PDB/commit footprint.'
Write-Output "Staging-only original CMake preserved: $backup"
