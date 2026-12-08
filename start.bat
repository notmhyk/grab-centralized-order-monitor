@echo off
title Centralized Order System Setup
cd /d "%~dp0"

rem -------------------------------------------------------------------
rem Configure Environment & Paths
rem -------------------------------------------------------------------
set APP_ENV=setup
set SERVER_PORT=8767
set "PLAYWRIGHT_BROWSERS_PATH=%~dp0chromium_engine"

echo ===================================================================
echo     Centralized Order System (Setup Edition)
echo ===================================================================
echo.

set "PYTHON_EXE="

rem 1. Check for bundled portable Python runtime (Priority 1)
if exist "%~dp0python_runtime\python.exe" (
    "%~dp0python_runtime\python.exe" -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0python_runtime\python.exe"
        echo [OK] Using bundled portable Python runtime.
        goto :python_found
    )
)

rem 2. Check for local virtual environment (.venv)
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
        echo [OK] Using local virtual environment (.venv).
        goto :python_found
    )
)

rem 3. Check if python is in system PATH
where python >nul 2>nul
if %errorlevel% equ 0 (
    python -c "exit(0)" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_EXE=python"
        echo [OK] Using system PATH Python.
        goto :python_found
    )
)

rem 4. Check common Python installation paths on Windows
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    goto :python_found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :python_found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
    set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    goto :python_found
)
if exist "%ProgramFiles%\Python312\python.exe" (
    set "PYTHON_EXE=%ProgramFiles%\Python312\python.exe"
    goto :python_found
)
if exist "%ProgramFiles%\Python311\python.exe" (
    set "PYTHON_EXE=%ProgramFiles%\Python311\python.exe"
    goto :python_found
)
if exist "C:\Python312\python.exe" (
    set "PYTHON_EXE=C:\Python312\python.exe"
    goto :python_found
)

rem 5. If Python was not found anywhere, run automated bootstrap downloader!
echo ===================================================================
echo  [NOTICE] Python runtime was not detected on this PC.
echo  Centralized Order System will now automatically download and
echo  prepare a self-contained portable Python runtime.
echo  (One-time automated setup - progress shown below)
echo ===================================================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0bootstrap_env.ps1"
if exist "%~dp0python_runtime\python.exe" (
    set "PYTHON_EXE=%~dp0python_runtime\python.exe"
    goto :python_found
)
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
    goto :python_found
)

echo.
echo ===================================================================
echo  [ERROR] Automatic Python setup could not be completed.
echo  Please check internet connectivity and run start.bat again.
echo ===================================================================
echo.
pause
exit /b 1

:python_found
echo [INFO] Python engine: %PYTHON_EXE%
echo [INFO] Browser engine: %PLAYWRIGHT_BROWSERS_PATH%
echo.

rem 6. Fast verification of dependencies (skip if already installed)
echo [*] Checking Python dependencies...
"%PYTHON_EXE%" -c "import fastapi, uvicorn, playwright, psutil, win32gui, websockets, pydantic, lz4" >nul 2>nul
if %errorlevel% equ 0 goto :deps_ok

echo ===================================================================
echo  [INFO] Installing missing Python requirements from requirements.txt...
echo  Please wait, pip will show package installation progress below.
echo ===================================================================
echo.
"%PYTHON_EXE%" -m pip install --upgrade pip --quiet
"%PYTHON_EXE%" -m pip install --progress-bar on -r "%~dp0requirements.txt"
if %errorlevel% neq 0 goto :deps_error

"%PYTHON_EXE%" -c "import fastapi, uvicorn, playwright, psutil, win32gui, websockets, pydantic, lz4" >nul 2>nul
if %errorlevel% neq 0 goto :deps_error

:deps_ok
echo [OK] Python dependencies verified.

rem 7. Verify Playwright-managed Firefox engine (skip if already installed)
echo.
echo [*] Checking Firefox browser engine...
"%PYTHON_EXE%" -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); p.firefox.launch(headless=True).close(); p.stop()" >nul 2>nul
if %errorlevel% equ 0 goto :firefox_ok

echo ===================================================================
echo  [INFO] Bundled Firefox browser engine not ready.
echo  Downloading Firefox browser - isolated for order system...
echo  Please wait, Playwright will display a live progress bar below.
echo ===================================================================
echo.
"%PYTHON_EXE%" -m playwright install firefox
if %errorlevel% neq 0 goto :firefox_error

"%PYTHON_EXE%" -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); p.firefox.launch(headless=True).close(); p.stop()" >nul 2>nul
if %errorlevel% neq 0 goto :firefox_error

:firefox_ok
echo [OK] Firefox browser engine verified.

rem 8. Ensure isolated store containers & session are ready
echo.
echo [*] Initializing store container profiles and policies...
"%PYTHON_EXE%" -u setup_containers.py
if %errorlevel% neq 0 goto :containers_error

goto :launch_app

:deps_error
echo.
echo ===================================================================
echo  [ERROR] Failed to install or verify Python dependencies.
echo ===================================================================
echo.
pause
exit /b 1

:firefox_error
echo.
echo ===================================================================
echo  [ERROR] Failed to setup or verify Playwright Firefox browser.
echo ===================================================================
echo.
pause
exit /b 1

:containers_error
echo.
echo ===================================================================
echo  [ERROR] Store containers setup failed.
echo ===================================================================
echo.
pause
exit /b 1

:launch_app
echo.
echo ===================================================================
echo  All systems verified! Starting Centralized Order System [Setup]...
echo  - Dashboard: http://127.0.0.1:8767
echo  - Left Window : Live Monitoring Dashboard
echo  - Right Window: Isolated Store Tabs in 1 Browser Window
echo.
echo  Keep this black window OPEN while the system is running.
echo ===================================================================
echo.

"%PYTHON_EXE%" main.py

if %errorlevel% neq 0 (
    echo.
    echo ===================================================================
    echo  [ERROR] The application stopped unexpectedly with code %errorlevel%.
    echo  Please review the error messages above.
    echo ===================================================================
    echo.
    pause
)
