@echo off
setlocal enabledelayedexpansion
title OpenDroboProject - Windows External Caddy Recovery Launcher (Stage 4A)

:: Move to repository root (three levels up from beyondraid\recovery\launchers\)
pushd "%~dp0..\..\.." || (
    echo [ERROR] Could not locate OpenDroboProject repository root.
    pause
    exit /b 1
)

:: Locate Python 3.10+
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if "!PY!"=="" (
    where python >nul 2>&1 && set "PY=python"
)
if "!PY!"=="" (
    echo [ERROR] Python 3.10+ was not found in PATH.
    echo         Install Python 3 from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    popd
    exit /b 1
)
%PY% --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python command "!PY!" failed to start.
    pause
    popd
    exit /b 1
)

:: Check Administrator elevation cleanly
set "IS_ADMIN=0"
net session >nul 2>&1 && set "IS_ADMIN=1"

echo ===========================================================================
echo   OpenDroboProject - Plug-and-Play External Caddy Recovery (Windows)
echo ===========================================================================
if "!IS_ADMIN!"=="1" (
    echo   Privileges : [OK] Running as Administrator ^(live USB/SATA caddy ready!^)
) else (
    echo   Privileges : [STANDARD USER] .img recovery works; for LIVE plugged-in
    echo                USB/SATA caddy drives, right-click this file and choose
    echo                "Run as administrator"!
)
echo   SAFETY     : STRICTLY READ-ONLY. Never click "Initialize Disk" in Windows!
echo ===========================================================================
echo.

echo [Step 1] Scanning plugged-in physical drives for BeyondRAID packs...
%PY% -m beyondraid.recovery live-scan
echo.

:MENU
echo Choose a read-only recovery action:
echo   [1] Mount Plugged-In Drobo Pack as Read-Only Drive Letter (R:\) + NBD (Stage 4A)
echo   [2] Launch Desktop Recovery GUI (auto-load plugged-in caddy drives if found)
echo   [3] Clone Plugged-In Drobo Drives Safely to .img Copies First (Recommended for failing HDDs!)
echo   [4] Mount an Existing Folder of .img Clones as Read-Only Drive Letter (R:\)
echo   [5] Launch Desktop Recovery GUI (empty / browse .img clones)
echo   [6] Re-Scan Plugged-In Drives
echo   [0] Exit
echo.
set "CHOICE="
set /p "CHOICE=Select option [1]: "
if "!CHOICE!"=="" set "CHOICE=1"

if "!CHOICE!"=="1" goto OPT_1
if "!CHOICE!"=="2" goto OPT_2
if "!CHOICE!"=="3" goto OPT_3
if "!CHOICE!"=="4" goto OPT_4
if "!CHOICE!"=="5" goto OPT_5
if "!CHOICE!"=="6" goto OPT_6
if "!CHOICE!"=="0" goto OPT_0

echo [!] Invalid option "!CHOICE!".
echo.
goto MENU

:OPT_1
set "DRV="
set /p "DRV=Drive letter to mount in File Explorer [R:]: "
if "!DRV!"=="" set "DRV=R:"
set "DRV=!DRV:"=!"
echo.
echo Starting Stage 4A Read-Only Virtual Drive on !DRV! (Press Ctrl+C to unmount)...
%PY% -m beyondraid.recovery mount --live-disks --drive "!DRV!"
echo.
pause
echo.
goto MENU

:OPT_2
echo Launching OpenDrobo Desktop Recovery GUI (auto-scanning live caddy drives)...
%PY% -m beyondraid.recovery gui --live-disks
echo.
goto MENU

:OPT_3
set "DEST="
set /p "DEST=Destination folder for .img backups (e.g. D:\DroboDump): "
set "DEST=!DEST:"=!"
if "!DEST!"=="" (
    echo [!] Cancelled: no destination folder entered.
    echo.
    goto MENU
)
%PY% tools\dump_drobo_disks.py --auto --dest "!DEST!"
echo.
pause
echo.
goto MENU

:OPT_4
set "IMGDIR="
set /p "IMGDIR=Folder containing your .img disk clones (you can drag-and-drop a folder here): "
set "IMGDIR=!IMGDIR:"=!"
if "!IMGDIR!"=="" (
    echo.
    goto MENU
)
set "DRV="
set /p "DRV=Drive letter to mount in File Explorer [R:]: "
if "!DRV!"=="" set "DRV=R:"
set "DRV=!DRV:"=!"
echo.
echo Mounting .img clones from "!IMGDIR!" on !DRV! (Press Ctrl+C to unmount)...
%PY% -m beyondraid.recovery mount --folder "!IMGDIR!" --drive "!DRV!"
echo.
pause
echo.
goto MENU

:OPT_5
echo Launching OpenDrobo Desktop Recovery GUI...
%PY% -m beyondraid.recovery gui
echo.
goto MENU

:OPT_6
%PY% -m beyondraid.recovery live-scan
echo.
goto MENU

:OPT_0
popd
exit /b 0