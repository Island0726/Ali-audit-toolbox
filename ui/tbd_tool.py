"""阿里TBD打标 — 嵌入迁移后的 TBD 核心 UI"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ui.tbd_app_widget import TBDMainWidget


class TBDTool(QWidget):
    """阿里TBD打标"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._tbd = TBDMainWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._tbd)
        # TBDMainWidget 内部没有 status bar，状态消息留空即可
