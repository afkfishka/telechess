[CmdletBinding()]
param(
    [string]$LibraryRoot = 'E:\Libraries\win64',
    [string]$CacheRoot = 'E:\BrilliantBuildCache'
)

$ErrorActionPreference = 'Stop'
if ([IO.Path]::GetFullPath($LibraryRoot).TrimEnd('\') -ne 'E:\Libraries\win64' -or
    [IO.Path]::GetFullPath($CacheRoot).TrimEnd('\') -ne 'E:\BrilliantBuildCache') {
    throw 'Only the known disposable exDesktop dependency checkout and cache are allowed.'
}
$wallet = Join-Path $LibraryRoot 'wallet-engine'
$manifest = Join-Path $wallet 'Cargo.toml'
$key = Join-Path $LibraryRoot 'cache_keys\wallet-engine'
if (-not (Test-Path -LiteralPath $key -PathType Leaf)) {
    throw 'Wallet engine stage 34 is not cached; refusing to modify an unverified checkout.'
}
if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) {
    throw "Missing wallet-engine Cargo.toml: $manifest"
}
$revision = (& git -C $wallet rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $revision -ne 'e59e0d89d7ee90c388bf36e3334c5b276f396697') {
    throw "Unexpected wallet-engine revision: $revision"
}

# The upstream wallet-engine v0.0.7 pins a yanked serde 1.0.229 release.
# 1.0.230 is a compatible serde patch version accepted by the registry.
# Patch only the temporary build checkout, never pristine exDesktop or Git sources.
$before = 'serde = { version = "=1.0.229", features = ["derive"] }'
$after = 'serde = { version = "=1.0.230", features = ["derive"] }'
$content = [IO.File]::ReadAllText($manifest)
if ($content.Contains($after)) {
    Write-Output 'Local wallet-engine serde 1.0.230 workaround already present.'
    exit 0
}
if (-not $content.Contains($before)) {
    throw 'Unexpected wallet-engine serde pin; refusing a broad Cargo manifest change.'
}
if (([regex]::Matches($content, [regex]::Escape($before))).Count -ne 1) {
    throw 'Multiple exact serde pins in wallet-engine manifest; refusing ambiguous edit.'
}
$backup = Join-Path $CacheRoot 'wallet_engine_cargo_before_serde_yank_20261212.toml'
if (Test-Path -LiteralPath $backup) {
    if ([IO.File]::ReadAllText($backup) -ne $content) {
        throw 'Existing workaround backup does not match the pre-patch manifest.'
    }
} else {
    [IO.File]::WriteAllText($backup, $content, (New-Object Text.UTF8Encoding($false)))
}
[IO.File]::WriteAllText($manifest, $content.Replace($before, $after), (New-Object Text.UTF8Encoding($false)))
Write-Output "Pinned serde patch 1.0.229 -> 1.0.230 in cached wallet-engine manifest; original preserved at $backup"
