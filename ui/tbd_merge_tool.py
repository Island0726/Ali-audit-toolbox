"""TBD合并汇总 — UI 组件

功能：上传历次 TBD（已打标，支持 xlsx/csv）→ 检查表头/单据编号重复
     → 合并汇总 → 保存为 Excel 或 CSV
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFileDialog, QMessageBox, QGroupBox, QListWidget, QProgressBar,
    QTextEdit, QAbstractItemView,
)
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor

from core.tbd_merge_engine import TBDMergeEngine
from core.theme import ThemeMode, theme_manager


class TBDMergeTool(QWidget):
    """TBD合并汇总"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._engine = TBDMergeEngine()
        self._result = None
        self._tbd_files: list[str] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(8)

        # ── ① TBD 文件 ──
        file_box = QGroupBox("① 历次 TBD 文件（已打标，支持 xlsx / csv）")
        file_layout = QVBoxLayout(file_box)
        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("➕ 添加 TBD 文件")
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove = QPushButton("🗑 移除选中")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self._clear_files)
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_remove)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        file_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_list.setMinimumHeight(90)
        file_layout.addWidget(self.file_list)
        self.file_count = QLabel("已选 0 个文件")
        self.file_count.setStyleSheet("color: #888;")
        file_layout.addWidget(self.file_count)
        layout.addWidget(file_box)

        # ── ② 操作 ──
        btn_box = QGroupBox("② 操作")
        btn_layout = QHBoxLayout(btn_box)
        self.btn_check = QPushButton("🔍 检查并合并")
        self.btn_check.clicked.connect(self._on_check_merge)
        self.btn_save_merged = QPushButton("💾 保存汇总文件")
        self.btn_save_merged.setEnabled(False)
        self.btn_save_merged.clicked.connect(self._on_save_merged)
        btn_layout.addWidget(self.btn_check)
        btn_layout.addWidget(self.btn_save_merged)
        btn_layout.addStretch()
        layout.addWidget(btn_box)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # ── ③ 日志 ──
        log_box = QGroupBox("处理日志")
        log_layout = QVBoxLayout(log_box)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(150)
        log_layout.addWidget(self.log_text)
        layout.addWidget(log_box, 1)

    def handle_dropped_file(self, path: str) -> None:
        if path.lower().endswith(('.xlsx', '.xlsm', '.xls', '.csv')):
            if path not in self._tbd_files:
                self._tbd_files.append(path)
                self.file_list.addItem(path)
                self._update_count()
        else:
            QMessageBox.information(self, "提示", "请拖入 xlsx / csv 文件")

    # ── 内部方法 ──

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 TBD 文件", "",
            "Excel/CSV (*.xlsx *.xlsm *.xls *.csv);;所有文件 (*)")
        for p in paths:
            if p not in self._tbd_files:
                self._tbd_files.append(p)
                self.file_list.addItem(p)
        self._update_count()

    def _remove_selected(self):
        for item in self.file_list.selectedItems():
            row = self.file_list.row(item)
            self._tbd_files.pop(row)
            self.file_list.takeItem(row)
        self._update_count()

    def _clear_files(self):
        self._tbd_files.clear()
        self.file_list.clear()
        self._update_count()

    def _update_count(self):
        self.file_count.setText(f"已选 {len(self._tbd_files)} 个文件")

    def _append_log(self, msg):
        self.log_text.append(msg)
        self.log_text.verticalScrollBar().setValue(
            self.log_text.verticalScrollBar().maximum())

    def _on_check_merge(self):
        if not self._tbd_files:
            QMessageBox.warning(self, "提示", "请先添加 TBD 文件")
            return
        self.btn_check.setEnabled(False)
        self.btn_save_merged.setEnabled(False)
        self.log_text.clear()
        self._append_log("正在检查并合并...")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)

        def work():
            try:
                self._result = self._engine.check_and_merge(
                    self._tbd_files, log=lambda m: self._append_log(m))
                # 合并完成，解锁保存按钮
                self.btn_save_merged.setEnabled(True)
            except Exception as e:
                self._append_log(f"[❌] {e}")
                QMessageBox.critical(self, "错误", str(e))
            finally:
                self.btn_check.setEnabled(True)
                self.progress.setVisible(False)
                self.status_message.emit("合并完成")

        threading.Thread(target=work, daemon=True).start()

    def _on_save_merged(self):
        if self._result is None or self._result.merged_df is None:
            QMessageBox.warning(self, "提示", "请先执行检查并合并")
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self, "保存汇总文件", "TBD汇总.xlsx",
            "Excel 文件 (*.xlsx);;CSV 文件 (*.csv)")
        if not path:
            return
        # 用户没写扩展名时，按选择的过滤类型补全
        if not os.path.splitext(path)[1]:
            if "CSV" in selected_filter:
                path += ".csv"
            else:
                path += ".xlsx"
        try:
            self._engine.merge_to_file(self._result, path)
            self._append_log(f"[✅] 汇总文件已保存: {path}")
            QMessageBox.information(self, "完成", f"已保存 {self._result.total_rows} 行到:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", str(e))