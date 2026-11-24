@echo off
rem SC2 Copilot: pick your race, the computer, the map and the coach's build, then play.
rem Double-click this file, or pin a shortcut to it (right-click it, Send to, Desktop).
rem It runs: uv run copilot start, in this folder (copilot/launcher.py; README.md).
setlocal
cd /d "%~dp0"
rem uv's Python lives outside AppData (CLAUDE.md, the Windows machine).
set "UV_PYTHON_INSTALL_DIR=%USERPROFILE%\.local\share\uv\python"
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not exist "%UV%" set "UV=uv"
"%UV%" run copilot start %*
echo.
echo Press any key to close this window.
pause >nul
endlocal
