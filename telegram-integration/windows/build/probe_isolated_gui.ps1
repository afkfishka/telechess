[CmdletBinding()]
param([ValidateRange(1,10)][int]$Samples = 3)

$ErrorActionPreference = 'Stop'
$profilePath = 'E:\BrilliantTelegramVisualSmoke'
$expectedExe = @('E:\BrilliantTelegramNativeBuild\out\Release\Telegram.exe',
                 'F:\BrilliantBuildRelocation\telegram_out\Release\Telegram.exe')
$profileItem = Get-Item -LiteralPath $profilePath -Force
if ($profileItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Unexpected redirected test profile.'
}
$marker = Join-Path $profilePath '.brilliant-owned-isolated-profile-v1'
if (-not (Test-Path -LiteralPath $marker -PathType Leaf) -or
    ((Get-Item -LiteralPath $marker -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    [IO.File]::ReadAllText($marker).Replace("`r`n", "`n") -ne "BRILLIANT_ISOLATED_WORKDIR_V1`n$profilePath`n") {
    throw 'Missing or invalid owned test profile marker.'
}
$processes = @(Get-Process -Name Telegram -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path -in $expectedExe })
if ($processes.Count -ne 1) {
    Write-Output "ISOLATED_GUI_PROCESS_COUNT=$($processes.Count)"
    exit 3
}
$process = $processes[0]
$command = (Get-CimInstance Win32_Process -Filter "ProcessId=$($process.Id)").CommandLine
if ($command -notmatch '(?i)(?:^|\s)-workdir\s+"?E:\\BrilliantTelegramVisualSmoke\\?"?(?=\s|$)' -or
    $command -notmatch '(?i)(?:^|\s)-noupdate(?=\s|$)') {
    throw 'Refusing to inspect a Telegram process without the exact isolated workdir and noupdate.'
}

if (-not ('BrilliantGuiProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class BrilliantGuiProbe {
    [DllImport("user32.dll", SetLastError=true)]
    public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint msg,
        UIntPtr wParam, IntPtr lParam, uint flags, uint timeout, out UIntPtr result);
}
'@
}

Write-Output "ISOLATED_GUI_PID=$($process.Id)"
$allResponsive = $true
for ($i = 1; $i -le $Samples; $i++) {
    $process.Refresh()
    if ($process.HasExited) { throw 'Isolated process exited during probe.' }
    $handle = $process.MainWindowHandle
    $result = [UIntPtr]::Zero
    $responsive = $handle -ne [IntPtr]::Zero -and
        [BrilliantGuiProbe]::SendMessageTimeout($handle, 0, [UIntPtr]::Zero,
            [IntPtr]::Zero, 3, 1500, [ref]$result) -ne [IntPtr]::Zero
    Write-Output "WM_NULL_SAMPLE_$($i)=$responsive"
    if (-not $responsive) { $allResponsive = $false }
    if ($i -lt $Samples) { Start-Sleep -Milliseconds 250 }
}

# Output only fixed, content-free status markers. Never inspect window text,
# history, account IDs, message contents, or unrelated Telegram logs.
$log = Join-Path $profilePath 'log.txt'
if (Test-Path -LiteralPath $log -PathType Leaf) {
    $logItem = Get-Item -LiteralPath $log -Force
    if (-not ($logItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
        $logItem.LastWriteTime -ge $process.StartTime) {
        $markers = @(Select-String -LiteralPath $log -Pattern 'Plugins: (?:sandbox: installed|plugin brilliant_telegram_windows (?:loaded|blocked: UNKNOWN_SOURCE|unloaded))' -AllMatches |
            ForEach-Object { $_.Matches | ForEach-Object { $_.Value } })
        foreach ($markerText in ($markers | Select-Object -Last 8)) { Write-Output $markerText }
    }
}
if (-not $allResponsive) { exit 4 }
Write-Output 'ISOLATED_GUI_RESPONSIVE=True'
exit 0
