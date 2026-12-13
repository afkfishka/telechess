@echo off
setlocal EnableExtensions
set "BUILD_SOURCE=E:\BrilliantTelegramNativeBuild"
set "TOOL_PATH=E:\BrilliantBuildTools31\cmake\data\bin;E:\BrilliantBuildTools\bin"
set "TEMP=E:\BrilliantBuildCache\tmp"
set "TMP=%TEMP%"
set "PIP_CACHE_DIR=E:\BrilliantBuildCache\pip"
set "CMAKE_BUILD_PARALLEL_LEVEL=4"

if not defined TDESKTOP_API_ID (
    echo ERROR: Set TDESKTOP_API_ID in the current terminal. Do not commit credentials.
    exit /b 11
)
if not defined TDESKTOP_API_HASH (
    echo ERROR: Set TDESKTOP_API_HASH in the current terminal. Do not commit credentials.
    exit /b 12
)
if not exist "%BUILD_SOURCE%\Telegram\configure.bat" (
    echo ERROR: Exact exDesktop staging tree is missing.
    exit /b 13
)
if not exist "E:\Libraries\win64\Qt-6.12.0" (
    echo ERROR: Qt 6.12.0 dependencies have not completed preparation.
    exit /b 14
)
if not exist "E:\Libraries\win64\cache_keys\qt_6.12.0" (
    echo ERROR: Qt 6.12.0 stage 30/39 was not completed; refusing an incomplete native configure.
    exit /b 14
)
if not exist "E:\Libraries\win64\Qt-6.12.0\lib\Qt6Core.lib" (
    echo ERROR: Optimized Qt 6.12.0 Core library is missing.
    exit /b 14
)
if not exist "E:\Libraries\win64\Qt-6.12.0\lib\Qt6Widgets.lib" (
    echo ERROR: Optimized Qt 6.12.0 Widgets library is missing.
    exit /b 14
)
for %%S in (tg_owt tde2e tlottie wallet-engine tinyasr tinylid tmath tmarkdown tdesktop_rust) do (
    if not exist "E:\Libraries\win64\cache_keys\%%S" (
        echo ERROR: Dependency stage %%S is not complete; finish all 39 stages first.
        exit /b 14
    )
)

rem Keep all large native object files off E: (which also holds source and dependencies).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0prepare_native_out_junction.ps1"
if errorlevel 1 exit /b 16
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0restore_webview2.ps1"
if errorlevel 1 exit /b 17
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0low_memory_release_link_staging.ps1"
if errorlevel 1 exit /b 18
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0prepare_rust_lld_staging.ps1"
if errorlevel 1 exit /b 19

call "C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b %errorlevel%
set "PATH=%TOOL_PATH%;%PATH%"
pushd "%BUILD_SOURCE%\Telegram"
if errorlevel 1 exit /b 15

rem VS 2026/v145 has no VS17/v143 generator. vcvars64 already selected x64;
rem the explicit Ninja generator also avoids upstream's implicit `-Ax64 -T v143`.
call configure.bat "-GNinja Multi-Config" -DTDESKTOP_API_ID=%TDESKTOP_API_ID% -DTDESKTOP_API_HASH=%TDESKTOP_API_HASH%
if errorlevel 1 (
    echo ERROR: Native Telegram CMake configuration failed.
    popd
    exit /b 21
)

rem CMake hardcodes MSVC link.exe in Ninja rules; change only Telegram Release
rem to the verified Rust LLD COFF linker. No recompilation of cached .obj.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0use_lld_for_telegram_ninja_staging.ps1"
if errorlevel 1 (
    echo ERROR: Verified low-memory Telegram Release linker was not configured.
    popd
    exit /b 25
)

cmake --build "%BUILD_SOURCE%\out" --config Release --target Telegram --parallel 4
if errorlevel 1 (
    echo ERROR: Native Telegram compilation or linking failed.
    popd
    exit /b 22
)
popd

if not exist "%BUILD_SOURCE%\out\Release\Telegram.exe" (
    echo ERROR: Build command returned success but Telegram.exe is missing.
    exit /b 23
)
rem A failed linker can leave a transient 2 MiB PE placeholder. Presence
rem alone is not proof: refuse any unrealistically small Telegram executable.
for %%F in ("%BUILD_SOURCE%\out\Release\Telegram.exe") do (
    if %%~zF LSS 20000000 (
        echo ERROR: Incomplete Telegram.exe from a failed link: %%~zF bytes.
        exit /b 24
    )
)
echo Native exDesktop was built: %BUILD_SOURCE%\out\Release\Telegram.exe
exit /b 0
