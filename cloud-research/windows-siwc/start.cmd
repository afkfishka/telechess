@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "siwc_windows.py" %*
) else (
  python "siwc_windows.py" %*
)
exit /b %errorlevel%
