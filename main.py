#!/usr/bin/env python3
"""审计工具箱 — macOS 审计工具集"""
from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPalette, QColor
from PySide6.QtCore import Qt


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("审计工具箱")
    app.setStyle("Fusion")

    # 强制使用浅色调色板，避免暗色模式下白字白底
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(255, 255, 255))
    palette.setColor(QPalette.WindowText, QColor(29, 29, 31))
    palette.setColor(QPalette.Base, QColor(255, 255, 255))
    palette.setColor(QPalette.AlternateBase, QColor(245, 245, 247))
    palette.setColor(QPalette.Text, QColor(29, 29, 31))
    palette.setColor(QPalette.Button, QColor(245, 245, 247))
    palette.setColor(QPalette.ButtonText, QColor(29, 29, 31))
    palette.setColor(QPalette.Highlight, QColor(0, 122, 255))
    palette.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    app.setPalette(palette)

    # 全局样式：确保下拉菜单等控件文字可见
    app.setStyleSheet("""
        QComboBox {
            color: #1d1d1f;
            background-color: #ffffff;
            border: 1px solid #ccc;
            border-radius: 4px;
            padding: 4px 8px;
        }
        QComboBox QAbstractItemView {
            color: #1d1d1f;
            background-color: #ffffff;
            selection-background-color: #007AFF;
            selection-color: #ffffff;
        }
        QComboBox::drop-down {
            border: none;
        }
    """)

    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
