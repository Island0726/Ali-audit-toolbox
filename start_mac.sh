#!/bin/bash
# 审计九部小工具 启动脚本 — 使用本机共享的系统 Python
#
# 环境约定：本机所有项目共用 Homebrew 的系统 Python（/opt/homebrew/bin/python3，3.15.2），
# 依赖已全部装在系统 Python 里，不再单独创建虚拟环境。
# 已实测：Python 3.15.2 + PySide6 6.12.1 下测试全绿、GUI 窗口可正常创建。
#
# 如提示缺少依赖，请执行：
#   /opt/homebrew/bin/python3 -m pip install -r requirements.txt
cd "$(dirname "$0")"

# 优先用 Homebrew 系统 Python；若该环境缺 PySide6，再逐个尝试其他解释器
if /opt/homebrew/bin/python3 -c "import PySide6" 2>/dev/null; then
    /opt/homebrew/bin/python3 main.py
elif python3 -c "import PySide6" 2>/dev/null; then
    python3 main.py
else
    echo "❌ 当前 Python 环境未安装 PySide6"
    echo "   请运行: /opt/homebrew/bin/python3 -m pip install -r requirements.txt"
    exit 1
fi
