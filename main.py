#!/usr/bin/env python3
"""审计工具箱 — macOS 审计工具集"""
from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import Qt


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("审计工具箱")
    app.setStyle("Fusion")

    # 临时验证窗口，Task 4 替换为 MainWindow
    label = QLabel("审计工具箱启动成功")
    label.setAlignment(Qt.AlignCenter)
    label.setMinimumSize(400, 200)
    label.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
