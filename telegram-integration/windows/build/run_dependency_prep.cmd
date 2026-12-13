@echo off
setlocal EnableExtensions
set "BUILD_SOURCE=E:\BrilliantTelegramNativeBuild"
set "TOOLCHAIN=E:\BrilliantBuildTools31\cmake\data\bin;E:\BrilliantBuildTools\bin"
set "PIP_CACHE_DIR=E:\BrilliantBuildCache\pip"
set "TEMP=E:\BrilliantBuildCache\tmp"
set "TMP=%TEMP%"
set "GIT_TERMINAL_PROMPT=0"
rem NEVER let upstream clearQtBuildTree purge the preserved Qt junction on F:.
set "CLEAR_QT_BUILD_TREE=0"
rem dump_syms is not linked by Telegram and needs ATL; skip that optional tool.
set "SKIP_DUMPSYMS=1"

if not exist "%BUILD_SOURCE%\Telegram\build\prepare\win.bat" (
    echo ERROR: Full exDesktop checkout or prepare script missing.
    exit /b 2
)
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist "E:\Libraries" mkdir "E:\Libraries"
if not exist "E:\ThirdParty" mkdir "E:\ThirdParty"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0allow_msvc_v145_staging.ps1"
if errorlevel 1 exit /b 31
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0preserve_relocated_qt_staging.ps1"
if errorlevel 1 exit /b 32
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0allow_yanked_serde_staging.ps1"
if errorlevel 1 exit /b 33

call "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b %errorlevel%
set "PATH=%TOOLCHAIN%;%PATH%"

where cl
where cmake
where ninja
cmake --version
if errorlevel 1 exit /b 3

rem The official preparer otherwise waits for an interactive key on stale caches.
call "%BUILD_SOURCE%\Telegram\build\prepare\win.bat" silent
set "RESULT=%errorlevel%"
echo BRILLIANT_DEPENDENCY_PREP_EXIT=%RESULT%
exit /b %RESULT%
