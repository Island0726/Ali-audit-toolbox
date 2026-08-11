@echo off
REM 心动tool Windows 打包脚本
REM 用法：在项目根目录双击 build_windows.bat

echo [1/3] 安装依赖...
python -m pip install -r requirements.txt pyinstaller rapidfuzz numpy --quiet

echo [2/3] 开始打包...
pyinstaller --windowed --name "心动tool" ^
    --add-data "core;core" ^
    --add-data "ui;ui" ^
    --hidden-import pymysql ^
    --hidden-import sqlalchemy ^
    main.py

echo [3/3] 完成！
echo.
echo    dist\心动tool.exe
echo.
pause
