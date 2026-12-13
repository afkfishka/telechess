@echo off
setlocal
python -B "%~dp0build\launch_integrated_windows.py" %*
set "result=%errorlevel%"
if errorlevel 1 (
  echo.
  echo Brilliant launcher failed. See the error above.
  pause
)
exit /b %result%
