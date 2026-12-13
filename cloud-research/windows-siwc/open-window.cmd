@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "gui_windows.py"
) else (
  start "" pythonw "gui_windows.py"
)
