[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$output = 'E:\BrilliantTelegramNativeBuild\out'
$source = Join-Path $output 'CMakeFiles\rules.ninja'
$backup = 'E:\BrilliantBuildCache\telegram_rules_before_lld_20261212.ninja'
$lld = 'F:\BrilliantBuildRelocation\tools\lld-link.exe'
$expectedLld = '21D542EF31EE7308DFFB79F3E7EBF4FFA0F4A109874C95B8CC78190C36FCCBBE'
$root = Get-Item -LiteralPath $output -Force -ErrorAction Stop
if ($root.LinkType -ne 'Junction' -or
    [string]@($root.Target)[0] -ne 'F:\BrilliantBuildRelocation\telegram_out') {
    throw 'Only the known isolated F: Ninja output junction may be patched.'
}
if (-not (Test-Path -LiteralPath $source -PathType Leaf) -or
    -not (Test-Path -LiteralPath $lld -PathType Leaf)) {
    throw 'Missing generated Ninja rules or verified native lld-link.'
}
if ((Get-FileHash -LiteralPath $lld -Algorithm SHA256).Hash -ne $expectedLld) {
    throw 'Unexpected LLVM lld-link binary.'
}

# CMake 3.31 with MSVC cl.exe hardcodes the CXX link executable from the
# detected compiler toolchain. Merely specifying -DCMAKE_LINKER does not
# replace this rule. Modify *one generated Release rule* after configure;
# never replace system link.exe, compile rules, libraries, pristine source,
# Qt build files or the C++ patch.
$rule = 'rule CXX_EXECUTABLE_LINKER__Telegram_Release'
$oldLinker = 'C:\PROGRA~2\MICROS~2\18\BUILDT~1\VC\Tools\MSVC\1451~1.362\bin\Hostx64\x64\link.exe'
$text = [IO.File]::ReadAllText($source)
$begin = $text.IndexOf($rule, [StringComparison]::Ordinal)
if ($begin -lt 0 -or $text.IndexOf($rule, $begin + $rule.Length, [StringComparison]::Ordinal) -ge 0) {
    throw 'Expected exactly one Telegram Release Ninja link rule.'
}
$end = $text.IndexOf("`nrule ", $begin + $rule.Length, [StringComparison]::Ordinal)
if ($end -lt 0) { $end = $text.Length }
$block = $text.Substring($begin, $end - $begin)
if ($block.Contains($lld)) {
    Write-Output 'Telegram Release Ninja rule already links with verified Rust LLVM LLD.'
    exit 0
}
if (([regex]::Matches($block, [regex]::Escape($oldLinker))).Count -ne 1) {
    throw 'Unexpected MSVC linker path or rule contents; refusing broad replace.'
}
if (-not (Test-Path -LiteralPath $backup)) {
    Copy-Item -LiteralPath $source -Destination $backup -ErrorAction Stop
}
$replaced = $block.Replace($oldLinker, $lld)
$text = $text.Substring(0, $begin) + $replaced + $text.Substring($end)
[IO.File]::WriteAllText($source, $text, (New-Object Text.UTF8Encoding($false)))
Write-Output "Verified Telegram-only Ninja Release linker: $lld"
Write-Output "Original generated Ninja rules preserved: $backup"
