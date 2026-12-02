@echo off
setlocal enabledelayedexpansion
title OpenDroboProject — Windows External Caddy Recovery Launcher (Stage 4A)

:: Move to repository root (three levels up from beyondraid\recovery\launchers\)
pushd "%~dp0..\..\.."

:: Locate Python 3
set "PY=py -3"
where py >nul 2>&1 || set "PY=python"
%PY% --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ was not found in PATH.
    echo         Install Python 3 from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

echo ===========================================================================
echo   OpenDroboProject — Strictly Read-Only External Caddy Recovery (Windows)
echo ===========================================================================
echo   NOTE: Right-click this file and choose "Run as administrator" so Windows
echo         allows read-only access to plugged-in USB/SATA Drobo drives!
echo   SAFETY: Never click "Initialize Disk" if Windows Disk Management pops up!
echo ===========================================================================
echo.

echo [Step 1] Scanning plugged-in physical drives for BeyondRAID packs...
%PY% -m beyondraid.recovery live-scan
echo.

:MENU
echo Choose a read-only recovery action:
echo   [1] Mount Plugged-In Drobo Pack as Read-Only Drive Letter (R:\) + NBD (Stage 4A)
echo   [2] Launch Desktop Recovery GUI (browse ^& copy files visually, ext4 ^& NTFS)
echo   [3] Clone Plugged-In Drobo Drives Safely to .img Copies First (Recommended for failing HDDs!)
echo   [4] Mount an Existing Folder of .img Clones as Read-Only Drive Letter (R:\)
echo   [5] Re-Scan Plugged-In Drives
echo   [0] Exit
echo.
set /p "CHOICE=Select option [1]: "
if "%CHOICE%"=="" set "CHOICE=1"

if "%CHOICE%"=="1" (
    set /p "DRV=Drive letter to mount in File Explorer [R:]: "
    if "!DRV!"=="" set "DRV=R:"
    echo.
    echo Starting Stage 4A Read-Only Virtual Drive on !DRV! (Ctrl+C to unmount)...
    %PY% -m beyondraid.recovery mount --live-disks --drive !DRV!
    pause
    goto MENU
)
if "%CHOICE%"=="2" (
    echo Launching OpenDrobo Desktop Recovery GUI...
    %PY% -m beyondraid.recovery gui
    goto MENU
)
if "%CHOICE%"=="3" (
    set /p "DEST=Destination folder for .img backups (e.g. D:\DroboDump): "
    if "!DEST!"=="" (
        echo [!] Cancelled: no destination folder entered.
        goto MENU
    )
    %PY% tools\dump_drobo_disks.py --auto --dest "!DEST!"
    pause
    goto MENU
)
if "%CHOICE%"=="4" (
    set /p "IMGDIR=Folder containing your .img disk clones: "
    if "!IMGDIR!"=="" goto MENU
    set /p "DRV=Drive letter to mount [R:]: "
    if "!DRV!"=="" set "DRV=R:"
    set "IMGS="
    for /r "!IMGDIR!" %%F in (*.img *.dd *.raw *.bin) do set "IMGS=!IMGS! "%%F""
    if "!IMGS!"=="" (
        echo [!] No .img/.dd/.raw/.bin files found in !IMGDIR!
        pause
        goto MENU
    )
    %PY% -m beyondraid.recovery mount --drive !DRV! !IMGS!
    pause
    goto MENU
)
if "%CHOICE%"=="5" (
    %PY% -m beyondraid.recovery live-scan
    echo.
    goto MENU
)
if "%CHOICE%"=="0" (
    popd
    exit /b 0
)
echo Invalid option.
goto MENU
