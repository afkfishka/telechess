[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$source = 'E:\ThirdParty\rust\rustup\toolchains\1.96.1-x86_64-pc-windows-msvc\lib\rustlib\x86_64-pc-windows-msvc\bin\rust-lld.exe'
$destination = 'F:\BrilliantBuildRelocation\tools\lld-link.exe'
$toolRoot = Split-Path -Parent $destination
$expectedSha256 = '21D542EF31EE7308DFFB79F3E7EBF4FFA0F4A109874C95B8CC78190C36FCCBBE'
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw "Exact installed Rust LLVM linker missing: $source"
}
if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $expectedSha256) {
    throw 'Bundled Rust LLD version/hash changed; refusing unverified linker.'
}
New-Item -ItemType Directory -Force -Path $toolRoot | Out-Null
if (-not (Test-Path -LiteralPath $destination -PathType Leaf)) {
    # LLD selects its MSVC COFF/link.exe flavor when invoked as lld-link.exe.
    Copy-Item -LiteralPath $source -Destination $destination -ErrorAction Stop
}
if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $expectedSha256) {
    throw 'Copied LLD executable is not the verified Rust toolchain linker.'
}
Write-Output "Verified native low-memory COFF linker: $destination"
