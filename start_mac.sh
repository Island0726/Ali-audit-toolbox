#!/bin/bash
# 心动tool 启动脚本 — 自动选择已安装依赖的 Python
cd "$(dirname "$0")"

# 优先用系统自带的 Python 3.9（已装所有依赖）
if /usr/bin/python3 -c "import PySide6" 2>/dev/null; then
    /usr/bin/python3 main.py
elif python3 -c "import PySide6" 2>/dev/null; then
    python3 main.py
else
    echo "❌ 当前 Python 环境未安装 PySide6"
    echo "   请运行: /usr/bin/python3 -m pip install PySide6 pandas openpyxl pymysql sqlalchemy"
    echo "   或用: /usr/bin/python3 main.py"
    exit 1
fi
