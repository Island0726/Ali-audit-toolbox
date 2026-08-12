"""TBD合并汇总 — UI 组件

功能：上传历次 TBD → 检查表头/单据编号重复 → 合并汇总
     → 重新生成税务四费表、分月分项损益表
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QFileDialog, QMessageBox, QGroupBox, QListWidget, QProgressBar,
    QTextEdit, QAbstractItemView, QCheckBox,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.tbd_merge_engine import TBDMergeEngine, MergeIssue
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
        file_box = QGroupBox("① 历次 TBD 文件（可多选）")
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

        # ── ② 配比表 + 参数 ──
        cfg_box = QGroupBox("② 科目代码表与参数")
        cfg_layout = QVBoxLayout(cfg_box)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("科目代码汇总表:"))
        self.acct_edit = QLineEdit()
        self.acct_edit.setReadOnly(True)
        self.acct_edit.setPlaceholderText("选择科目代码汇总表...")
        self.acct_btn = QPushButton("选择")
        self.acct_btn.clicked.connect(self._browse_acct)
        row1.addWidget(self.acct_edit, 1)
        row1.addWidget(self.acct_btn)
        cfg_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("行业名称:"))
        self.sector_name = QLineEdit()
        row2.addWidget(self.sector_name, 1)
        row2.addWidget(QLabel("项目周期:"))
        self.project_period = QLineEdit()
        self.project_period.setPlaceholderText("如 202513-4")
        row2.addWidget(self.project_period, 1)
        cfg_layout.addLayout(row2)

        self.only_merge_check = QCheckBox("仅合并，不生成报表")
        cfg_layout.addWidget(self.only_merge_check)
        layout.addWidget(cfg_box)

        # ── ③ 操作 ──
        btn_box = QGroupBox("③ 操作")
        btn_layout = QHBoxLayout(btn_box)
        self.btn_check = QPushButton("🔍 检查并合并")
        self.btn_check.clicked.connect(self._on_check_merge)
        self.btn_save_merged = QPushButton("💾 保存汇总文件")
        self.btn_save_merged.setEnabled(False)
        self.btn_save_merged.clicked.connect(self._on_save_merged)
        self.btn_regenerate = QPushButton("▶ 重新生成报表")
        self.btn_regenerate.setEnabled(False)
        self.btn_regenerate.clicked.connect(self._on_regenerate)
        btn_layout.addWidget(self.btn_check)
        btn_layout.addWidget(self.btn_save_merged)
        btn_layout.addWidget(self.btn_regenerate)
        btn_layout.addStretch()
        layout.addWidget(btn_box)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # ── ④ 日志 ──
        log_box = QGroupBox("处理日志")
        log_layout = QVBoxLayout(log_box)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(150)
        log_layout.addWidget(self.log_text)
        layout.addWidget(log_box, 1)

    def handle_dropped_file(self, path: str) -> None:
        if path.lower().endswith(('.xlsx', '.xlsm')):
            if path not in self._tbd_files:
                self._tbd_files.append(path)
                self.file_list.addItem(path)
                self._update_count()
        else:
            QMessageBox.information(self, "提示", "请拖入 .xlsx / .xlsm 文件")

    # ── 内部方法 ──

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 TBD 文件", "",
            "Excel 文件 (*.xlsx *.xlsm);;所有文件 (*)")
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

    def _browse_acct(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择科目代码汇总表", "",
            "Excel 文件 (*.xlsx *.xlsm);;所有文件 (*)")
        if path:
            self.acct_edit.setText(path)

    def _append_log(self, msg):
        self.log_text.append(msg)
        self.log_text.verticalScrollBar().setValue(
            self.log_text.verticalScrollBar().maximum())

    def _on_check_merge(self):
        if not self._tbd_files:
            QMessageBox.warning(self, "提示", "请先添加 TBD 文件")
            return
        self.btn_check.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.log_text.clear()
        self._append_log("正在检查并合并...")

        def work():
            try:
                self._result = self._engine.check_and_merge(
                    self._tbd_files, log=lambda m: self._append_log(m))
            except Exception as e:
                self._append_log(f"[❌] {e}")
            finally:
                self.btn_check.setEnabled(True)
                self.progress.setVisible(False)

        threading.Thread(target=work, daemon=True).start()
        self._on_thread_finish()

    def _on_thread_finish(self):
        # 简化：合并逻辑不耗时（读文件可能慢但可接受）
        pass

    def _on_save_merged(self):
        if self._result is None or self._result.merged_df is None:
            QMessageBox.warning(self, "提示", "请先执行检查并合并")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存汇总文件", "TBD汇总.xlsx", "Excel 文件 (*.xlsx)")
        if not path:
            return
        try:
            self._engine.merge_to_file(self._result, path)
            self._append_log(f"[✅] 汇总文件已保存: {path}")
            self.btn_regenerate.setEnabled(True)
            QMessageBox.information(self, "完成", f"已保存: {path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", str(e))

    def _on_regenerate(self):
        if self._result is None or self._result.merged_df is None:
            QMessageBox.warning(self, "提示", "请先合并")
            return
        if not self.acct_edit.text():
            QMessageBox.warning(self, "提示", "请先选择科目代码汇总表")
            return
        if not self.sector_name.text().strip():
            QMessageBox.warning(self, "提示", "请输入行业名称")
            return
        if not self.project_period.text().strip():
            QMessageBox.warning(self, "提示", "请输入项目周期")
            return

        # 先保存合并文件到临时位置
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            merged_path = os.path.join(tmp, "merged_tbd.xlsx")
            self._engine.merge_to_file(self._result, merged_path)
            out_dir = os.path.join(tmp, "reports")
            self._append_log("正在重新生成税务四费表、分月分项损益表...")
            self.progress.setVisible(True)
            self.progress.setRange(0, 0)
            try:
                outputs = self._engine.regenerate_reports(
                    merged_path,
                    self.acct_edit.text(),
                    self.sector_name.text().strip(),
                    self.project_period.text().strip(),
                    out_dir,
                    log=lambda m: self._append_log(m),
                )
                self.progress.setVisible(False)
                for k, v in outputs.items():
                    self._append_log(f"[✅] {k}: {v}")
                QMessageBox.information(
                    self, "完成",
                    f"报表已生成:\n{outputs.get('tax_fee_report', '')}\n"
                    f"{outputs.get('pl_report', '')}")
            except Exception as e:
                self.progress.setVisible(False)
                QMessageBox.critical(self, "错误", str(e))