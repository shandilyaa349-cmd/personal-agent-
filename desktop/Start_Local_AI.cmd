@echo off
setlocal
cd /d "%~dp0.."
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -m desktop.launch_local_ai
) else (
  python -m desktop.launch_local_ai
)
if errorlevel 1 pause
