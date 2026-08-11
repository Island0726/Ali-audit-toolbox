"""阿里TBD打标 — 包装 TBD四费表打标工具 作为心动tool的一个功能页"""
from __future__ import annotations

import sys
import os

# TBD 项目路径：源码运行时直接用绝对路径，打包后用 PyInstaller 的 _internal 目录
if getattr(sys, 'frozen', False):
    TBD_PROJECT_DIR = os.path.join(sys._MEIPASS, 'tbd_project')
else:
    TBD_PROJECT_DIR = "/Users/island/Documents/AI 知识库/TBD四费表打标工具"

if TBD_PROJECT_DIR not in sys.path:
    sys.path.insert(0, TBD_PROJECT_DIR)

from PySide6.QtWidgets import QWidget, QVBoxLayout
from PySide6.QtCore import Signal


class TBDTool(QWidget):
    """阿里TBD打标 — 嵌入原有的 MainWindow.centralWidget()"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

        from app import MainWindow

        self._mw = MainWindow()
        central = self._mw.centralWidget()
        central.setParent(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(central)

        self._mw.statusBar().messageChanged.connect(self.status_message.emit)