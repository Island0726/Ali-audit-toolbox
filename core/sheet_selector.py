"""工作表选择小部件 - 含文件路径 + 工作表下拉框"""
from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QWidget,
)

from core.utils import list_excel_sheets


class SheetSelector(QWidget):
    """文件路径旁的「工作表」下拉框

    在调用 set_file(path) 后自动枚举 sheets，并通过 currentTextChanged 信号
    通知外部用户切换了 sheet。
    """

    sheet_changed = Signal(str)  # 选中的 sheet 名

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("工作表:"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(140)
        self.combo.setEnabled(False)
        self.combo.currentTextChanged.connect(self.sheet_changed.emit)
        layout.addWidget(self.combo, 1)

    def set_file(self, file_path: str, preferred_sheet: str | None = None) -> None:
        """加载文件后调用：枚举 sheets，可指定优先选中的 sheet"""
        self.combo.blockSignals(True)
        self.combo.clear()
        if not file_path or not os.path.exists(file_path):
            self.combo.setEnabled(False)
            self.combo.blockSignals(False)
            return
        sheets = list_excel_sheets(file_path)
        if not sheets:
            # CSV 文件无多 sheet
            self.combo.setEnabled(False)
            self.combo.addItem("(单文件)")
            self.combo.blockSignals(False)
            return
        self.combo.setEnabled(True)
        self.combo.addItems(sheets)
        # 选择优先 sheet
        if preferred_sheet and preferred_sheet in sheets:
            idx = sheets.index(preferred_sheet)
        else:
            idx = 0
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(False)

    def current_sheet(self) -> str:
        text = self.combo.currentText()
        return "" if text == "(单文件)" else text

    def is_enabled(self) -> bool:
        return self.combo.isEnabled()
