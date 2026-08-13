@echo off
setlocal enabledelayedexpansion
title XindongTool - Windows Build

echo ============================================
echo   XindongTool Windows Build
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

REM ---- 2. Create clean venv ----
echo [1/3] Preparing build venv...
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

echo [2/3] Installing dependencies (Tsinghua mirror, first run 2-5 min)...
"%PY%" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple >nul 2>&1
"%PY%" -m pip install -r requirements.txt pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto :end_fail

REM ---- 3. Clean old build ----
echo [3/3] Cleaning old build artifacts...
if exist build rmdir /s /q build
if exist "dist\XindongTool" rmdir /s /q "dist\XindongTool"
if exist "dist\XindongTool.exe" del /q "dist\XindongTool.exe"

REM ---- 4. PyInstaller onefile build ----
echo        Building single EXE (1-3 min)...
"%PY%" -m PyInstaller xindongtool_onefile.spec --noconfirm
if errorlevel 1 goto :end_fail
if not exist "dist\XindongTool.exe" (
    echo [ERROR] Build output missing.
    goto :end_fail
)

echo.
echo ============================================
echo   Build complete!
echo.
echo   Single EXE: dist\XindongTool.exe
echo.
echo   Send this single file to colleagues.
echo   Double-click to run, no installation needed.
echo ============================================

pause
exit /b 0

:end_fail
echo.
echo [BUILD FAILED] Check the error messages above.
pause
exit /b 1
