#!/bin/bash
# 心动tool 启动脚本 — 自动选择已安装依赖的 Python
cd "$(dirname "$0")"

# 启动优先级：项目构建虚拟环境(.venv-build，依赖最全) → Python 3.12 → 系统自带 Python 3.9 → 兜底 python3
# 注意：不要用 Homebrew Python 3.14 直接跑，它与最新 PySide6 存在原生崩溃兼容问题
if [ -x .venv-build/bin/python ] && .venv-build/bin/python -c "import PySide6" 2>/dev/null; then
    .venv-build/bin/python main.py
elif [ -x /opt/homebrew/bin/python3.12 ] && /opt/homebrew/bin/python3.12 -c "import PySide6" 2>/dev/null; then
    /opt/homebrew/bin/python3.12 main.py
elif /usr/bin/python3 -c "import PySide6" 2>/dev/null; then
    /usr/bin/python3 main.py
elif python3 -c "import PySide6" 2>/dev/null; then
    python3 main.py
else
    echo "❌ 当前 Python 环境未安装 PySide6"
    echo "   请运行: /usr/bin/python3 -m pip install PySide6 pandas openpyxl pymysql sqlalchemy"
    echo "   或用: /usr/bin/python3 main.py"
    exit 1
fi
