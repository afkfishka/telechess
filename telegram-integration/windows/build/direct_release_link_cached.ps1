[CmdletBinding()]
param(
    [string]$Log = 'E:\BrilliantBuildCache\telegram_direct_release_link.log'
)

$ErrorActionPreference = 'Stop'
$output = 'E:\BrilliantTelegramNativeBuild\out'
$ninja = 'E:\BrilliantBuildTools\bin\ninja.exe'
$rules = Join-Path $output 'CMakeFiles\rules.ninja'
$rsp = Join-Path $output 'CMakeFiles\Telegram.Release.rsp'
$lld = 'F:\BrilliantBuildRelocation\tools\lld-link.exe'
$vcvars = 'C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
$commandScript = 'E:\BrilliantBuildCache\telegram_direct_lld_link_20261212.cmd'
$exe = Join-Path $output 'Release\Telegram.exe'

$root = Get-Item -LiteralPath $output -Force -ErrorAction Stop
if ($root.LinkType -ne 'Junction' -or
    [string]@($root.Target)[0] -ne 'F:\BrilliantBuildRelocation\telegram_out') {
    throw 'Unrecognized Telegram build output: expected exact F: junction.'
}
foreach ($p in @($ninja, $rules, $rsp, $lld, $vcvars)) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
        throw "Missing verified native linker prerequisite: $p"
    }
}
if ((Get-Process cmake,ninja,cl,link,lld-link,rustc -ErrorAction SilentlyContinue |
        Measure-Object).Count -gt 0) {
    throw 'Another native build is running; refusing to race its outputs.'
}
$targetRule = Select-String -Path $rules -Pattern '^rule CXX_EXECUTABLE_LINKER__Telegram_Release$' -Context 0,1
if (@($targetRule).Count -ne 1 -or
    -not $targetRule.Context.PostContext[0].Contains($lld)) {
    throw 'Telegram Release Ninja rule is not configured for verified low-memory LLD.'
}
$cwd = Get-Location
try {
    Set-Location -LiteralPath $output
    $commands = @(& $ninja -f build-Release.ninja -t commands Telegram |
        Where-Object { $_ -like '*vs_link_exe*' -and $_ -like '*Telegram.Release.rsp*' })
    if ($LASTEXITCODE -ne 0 -or $commands.Count -ne 1) {
        throw 'Ninja did not provide exactly one Telegram Release link command.'
    }
    $linkCommand = $commands[0]
    if (-not $linkCommand.Contains($lld) -or
        -not $linkCommand.Contains('/DEBUG:NONE') -or
        -not $linkCommand.Contains('@CMakeFiles\Telegram.Release.rsp') -or
        -not $linkCommand.Contains('/out:Release\Telegram.exe')) {
        throw 'Unexpected release link command; refusing direct invocation.'
    }

    # Deliberately reconstruct this command from Ninja's actual generated
    # linker rule. Do not copy/link source files or re-run 2500 C++ compiles.
    $lines = New-Object 'System.Collections.Generic.List[string]'
    $lines.Add('@echo off')
    $lines.Add('setlocal EnableExtensions')
    $lines.Add(('call "' + $vcvars + '" >nul'))
    $lines.Add('if errorlevel 1 exit /b 31')
    $lines.Add('set "PATH=E:\BrilliantBuildTools31\cmake\data\bin;E:\BrilliantBuildTools\bin;%PATH%"')
    $lines.Add('cd /D "E:\BrilliantTelegramNativeBuild\out"')
    $lines.Add('if errorlevel 1 exit /b 32')
    $lines.Add($linkCommand)
    $lines.Add('set "LINK_EXIT=%errorlevel%"')
    $lines.Add('echo DIRECT_LLD_LINK_EXIT=%LINK_EXIT%')
    $lines.Add('exit /b %LINK_EXIT%')
    [IO.File]::WriteAllLines($commandScript, $lines, (New-Object Text.ASCIIEncoding))
    if (Test-Path -LiteralPath $Log) {
        throw "Direct link log already exists: $Log"
    }
    Write-Output "Invoking native direct Release link without rebuilding objects; log: $Log"
    & $commandScript *> $Log
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) { throw "Direct Telegram LLD link failed ($exitCode), inspect: $Log" }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf) -or
        (Get-Item -LiteralPath $exe).Length -lt 20000000) {
        throw "No complete Telegram.exe after linker: $exe"
    }
    Write-Output "Verified native Telegram.exe: $exe"
    Write-Output "Size: $((Get-Item -LiteralPath $exe).Length) bytes"
} finally {
    Set-Location $cwd
}
