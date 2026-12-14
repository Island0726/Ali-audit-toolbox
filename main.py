#!/usr/bin/env python3
"""审计九部小工具 — macOS 审计工具集"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication


def main() -> None:
    # 全局异常兜底：未捕获异常写入本地日志，便于审计人员报障定位（P2-4）
    from core.error_handler import install_excepthook
    install_excepthook()

    app = QApplication(sys.argv)
    app.setApplicationName("审计九部小工具")
    app.setStyle("Fusion")

    # 全局：禁用 QComboBox 的滚轮响应
    from ui.main_window import install_no_wheel_combos
    install_no_wheel_combos(app)

    # 主题由 MainWindow 启动时通过 theme_manager.apply(AUTO) 统一应用

    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
