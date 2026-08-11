@echo off
chcp 65001 >nul
echo === xindong tool Windows Build ===

:: Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: Python not found. Please install Python 3.9+ first.
    echo Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/3] Installing dependencies (Tsinghua mirror)...
python -m pip install -r requirements.txt pyinstaller rapidfuzz numpy -i https://pypi.tuna.tsinghua.edu.cn/simple --quiet
if %errorlevel% neq 0 (
    echo ERROR: pip install failed. Check network or pip version.
    pause
    exit /b 1
)

echo [2/3] Building...
pyinstaller --windowed --name "xindong" --add-data "core;core" --add-data "ui;ui" --hidden-import pymysql --hidden-import sqlalchemy main.py
if %errorlevel% neq 0 (
    echo ERROR: Build failed. Check the output above.
    pause
    exit /b 1
)

echo.
echo [3/3] Done! EXE is at dist\xindong.exe
pause
