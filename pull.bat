@echo off
title Centralized Order System - Pull Latest Update
cd /d "%~dp0"

set "REPO_RAW_UPDATER=https://raw.githubusercontent.com/notmhyk/Centralized-Order-System-Setup/main/update_from_github.py"
set "PYTHON_EXE="

rem 1. Locate Python (bundled portable runtime first, then .venv, then system PATH)
if exist "%~dp0python_runtime\python.exe" (
    "%~dp0python_runtime\python.exe" -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0python_runtime\python.exe"
        goto :python_ready
    )
)

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        goto :python_ready
    )
)

where python >nul 2>nul
if %errorlevel% equ 0 (
    python -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=python"
        goto :python_ready
    )
)

echo [ERROR] Python runtime not found in this folder.
echo         Please run start.bat once first to set up the runtime.
echo.
pause
exit /b 1

:python_ready
rem 2. Self-bootstrap: fetch update_from_github.py if missing OR empty/corrupted (< 1000 bytes from a previous failed download)
set "NEED_UPDATER=0"
if not exist "%~dp0update_from_github.py" set "NEED_UPDATER=1"
if exist "%~dp0update_from_github.py" (
    for %%A in ("%~dp0update_from_github.py") do if %%~zA LSS 1000 set "NEED_UPDATER=1"
)

if "%NEED_UPDATER%"=="1" (
    echo [*] Initializing GitHub updater script...
    if exist "%~dp0update_from_github.py" del /f /q "%~dp0update_from_github.py" >nul 2>nul
    if exist "%~dp0update_from_github.py.tmp" del /f /q "%~dp0update_from_github.py.tmp" >nul 2>nul

    rem Try Windows native curl.exe first (uses Windows SChannel SSL store), then PowerShell, then Python with pip certifi CA bundle
    where curl.exe >nul 2>nul
    if not errorlevel 1 (
        curl.exe -fsSL --ssl-no-revoke -H "User-Agent: GrabUpdater" "%REPO_RAW_UPDATER%" -o "%~dp0update_from_github.py.tmp"
    )
    if not exist "%~dp0update_from_github.py.tmp" (
        powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Headers @{'User-Agent'='GrabUpdater'} -Uri '%REPO_RAW_UPDATER%' -OutFile '%~dp0update_from_github.py.tmp'"
    )
    if not exist "%~dp0update_from_github.py.tmp" (
        "%PYTHON_EXE%" -c "import ssl, urllib.request; from pip._vendor import certifi; ctx=ssl.create_default_context(cafile=certifi.where()); req=urllib.request.Request('%REPO_RAW_UPDATER%', headers={'User-Agent':'GrabUpdater'}); data=urllib.request.urlopen(req, context=ctx, timeout=20).read(); open('update_from_github.py.tmp','wb').write(data)"
    )

    if exist "%~dp0update_from_github.py.tmp" (
        for %%A in ("%~dp0update_from_github.py.tmp") do if %%~zA GEQ 1000 move /y "%~dp0update_from_github.py.tmp" "%~dp0update_from_github.py" >nul
    )

    if not exist "%~dp0update_from_github.py" (
        if exist "%~dp0update_from_github.py.tmp" del /f /q "%~dp0update_from_github.py.tmp" >nul 2>nul
        echo [ERROR] Could not download update_from_github.py from GitHub.
        echo         Please check your internet connection and try again.
        echo.
        pause
        exit /b 1
    )
)

rem 3. Run the safe updater (updates code & rebuilds extension while preserving branch stores.json and Grab logins)
"%PYTHON_EXE%" -u "%~dp0update_from_github.py"
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Update did not complete. Please see the message above.
    echo.
    pause
    exit /b 1
)

echo.
choice /C YN /N /M "Do you want to start the program now? [Y/N]: "
if errorlevel 2 goto :done
if errorlevel 1 (
    call "%~dp0start.bat"
)

:done
exit /b 0
