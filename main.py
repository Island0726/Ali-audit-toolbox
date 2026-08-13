#!/usr/bin/env python3
"""心动tool — macOS 审计工具集"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("心动tool")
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
