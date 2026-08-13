@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title XindongTool - Windows Build

echo ============================================
echo   XindongTool (心动tool) Windows Build
echo   (Requires: Python 3.10+ and NSIS)
echo ============================================
echo.

REM ---- 1. Check Python ----
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found.
    echo         Install Python 3.10+ from https://www.python.org/downloads/windows/
    echo         IMPORTANT: check "Add Python to PATH" during install.
    goto :end_fail
)
python --version

REM ---- 2. Check NSIS ----
set "MAKENSIS="
where makensis >nul 2>&1 && set "MAKENSIS=makensis"
if not defined MAKENSIS (
    if exist "%ProgramFiles(x86)%\NSIS\makensis.exe" set "MAKENSIS=%ProgramFiles(x86)%\NSIS\makensis.exe"
)
if not defined MAKENSIS (
    echo [WARNING] NSIS not found. Installer generation skipped.
    echo            (Optional, only needed for setup installer)
    echo.
)

REM ---- 3. Create clean venv (avoid bloating from unrelated packages in system Python) ----
echo [1/3] Preparing build venv...
REM Check the Windows venv structure (Scripts\python.exe), not just the folder:
REM a venv created on macOS/Linux has bin/ instead of Scripts/ and is unusable here.
if not exist ".venv-build\Scripts\python.exe" (
    if exist ".venv-build" rmdir /s /q ".venv-build"
    echo        Creating .venv-build ...
    python -m venv .venv-build
    if errorlevel 1 goto :end_fail
)
set "PY=.venv-build\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] venv creation failed.
    goto :end_fail
)

echo [2/3] Installing dependencies (first run: 2-5 min)...
"%PY%" -m pip install --upgrade pip >nul 2>&1
"%PY%" -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :end_fail

REM ---- 4. Clean old build ----
echo [3/3] Cleaning old build artifacts...
if exist build rmdir /s /q build
if exist "dist\XindongTool" rmdir /s /q "dist\XindongTool"
if exist "dist\XindongTool.exe" del /q "dist\XindongTool.exe"
if exist "dist\XindongTool-Setup-*.exe" del /q "dist\XindongTool-Setup-*.exe"

REM ---- 5. PyInstaller build ----
echo        Building (1-3 min)...
"%PY%" -m PyInstaller xindongtool_onefile.spec --noconfirm
if errorlevel 1 goto :end_fail
if not exist "dist\XindongTool.exe" (
    echo [ERROR] Build output missing.
    goto :end_fail
)

REM ---- 6. Optional NSIS installer ----
if defined MAKENSIS (
    echo [Optional] Generating NSIS installer...
    "%MAKENSIS%" /DAPP_VERSION=1.0.0 installer.nsi
)

echo.
echo ============================================
echo   Build complete!
echo.
echo   Single EXE: dist\XindongTool.exe
echo.
echo   Send this single file to colleagues - double-click to run.
echo   (No installation needed, extracts to temp and runs)
echo ============================================

pause
exit /b 0

:end_fail
echo.
echo [BUILD FAILED] Check the error messages above.
pause
exit /b 1
