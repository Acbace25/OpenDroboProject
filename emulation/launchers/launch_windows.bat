@echo off
setlocal
title OpenDrobo Virtual Drobo Emulator (Windows)
cd /d "%~dp0\..\.."

where py >nul 2>nul
if %errorlevel%==0 (
    py emulation\virtual_drobo_gui.py %*
    goto :done
)
where python >nul 2>nul
if %errorlevel%==0 (
    python emulation\virtual_drobo_gui.py %*
    goto :done
)

echo [ERROR] Python 3 not found in PATH! Install Python 3.11+ or download OpenDrobo-Emulator-GUI-win64.exe from GitHub Releases.
pause
exit /b 1

:done
if %errorlevel% neq 0 pause
