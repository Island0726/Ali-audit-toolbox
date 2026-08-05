#!/usr/bin/env python3
"""审计工具箱 — macOS 审计工具集"""
from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("审计工具箱")
    app.setStyle("Fusion")

    # 主题由 MainWindow 启动时通过 theme_manager.apply(AUTO) 统一应用

    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()