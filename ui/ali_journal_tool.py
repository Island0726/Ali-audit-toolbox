"""阿里序时帐对方科目 — UI 组件

功能：加载序时帐 → 识别列（日期/凭证号/科目代码/科目名称/摘要/借方/贷方）
      → 计算对方科目 → 预览 + 保存
"""
from __future__ import annotations

import os
import pandas as pd
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
    QGroupBox, QComboBox, QFormLayout, QSplitter,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.journal_engine import JournalEngine, ColumnMapping
from core.utils import smart_header_row, find_best_sheet
from core.sheet_selector import SheetSelector
from core.theme import ThemeMode, theme_manager


class AliCounterpartTool(QWidget):
    """阿里序时帐对方科目"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = JournalEngine()
        self._df: pd.DataFrame | None = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 文件加载 ──
        file_group = QGroupBox("📄 上传序时帐")
        file_layout = QVBoxLayout(file_group)

        file_row = QHBoxLayout()
        self.file_path = QLineEdit()
        self.file_path.setReadOnly(True)
        self.file_path.setPlaceholderText("选择 Excel/CSV 序时帐...")
        self.btn_file = QPushButton("选择文件")
        self.btn_file.clicked.connect(self._on_load_file)
        self.file_sheet = SheetSelector()
        self.file_sheet.sheet_changed.connect(self._on_sheet_changed)
        self.label_file = QLabel("")
        self.label_file.setStyleSheet("color: gray;")
        file_row.addWidget(self.file_path, 1)
        file_row.addWidget(self.file_sheet, 0)
        file_row.addWidget(self.btn_file)
        file_row.addWidget(self.label_file)
        file_layout.addLayout(file_row)

        # 列映射
        self.mappers: dict[str, QComboBox] = {}
        form = QFormLayout()
        for field in ["日期列", "凭证号列", "科目代码列", "科目名称列",
                       "摘要列", "借方金额列", "贷方金额列"]:
            combo = QComboBox()
            combo.addItem("(未选择)")
            self.mappers[field] = combo
            form.addRow(field + ":", combo)
        file_layout.addLayout(form)
        layout.addWidget(file_group)

        # ── 按钮 ──
        btn_row = QHBoxLayout()
        self.btn_run = QPushButton("▶ 计算对方科目")
        self.btn_run.setMinimumHeight(36)
        self.btn_run.clicked.connect(self._on_run)
        self.btn_run.setStyleSheet("""
            QPushButton:enabled {
                background-color: #2d6a4f; color: white; font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:disabled {
                background-color: #ccc; color: #888;
                border-radius: 6px;
            }
        """)
        self.btn_save = QPushButton("💾 保存到文件")
        self.btn_save.setMinimumHeight(36)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_run)
        btn_row.addWidget(self.btn_save)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── 左右分栏 ──
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("统计信息:"))
        self.summary_view = QLabel("")
        self.summary_view.setWordWrap(True)
        left_layout.addWidget(self.summary_view)
        left_layout.addStretch()

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("预览结果（前 50 行）:"))
        self.preview_table = QTableWidget()
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setWordWrap(True)
        self.preview_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        right_layout.addWidget(self.preview_table, 1)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([300, 700])
        layout.addWidget(splitter, 1)

    def handle_dropped_file(self, path: str) -> None:
        if os.path.isdir(path):
            QMessageBox.information(self, "提示", "请拖入 Excel/CSV 文件")
            return
        if not path.lower().endswith(('.xlsx', '.xls', '.xlsm', '.csv')):
            QMessageBox.information(self, "提示", "仅支持 Excel/CSV 文件")
            return
        self._load_file(path)

    def _on_load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择序时帐", "",
            "Excel 文件 (*.xlsx *.xls *.xlsm *.csv)"
        )
        if path:
            if not path.lower().endswith('.csv'):
                preferred = find_best_sheet(path)
            else:
                preferred = None
            self.file_sheet.set_file(path, preferred_sheet=preferred)
            self._load_file(path)

    def _on_sheet_changed(self, sheet_name: str) -> None:
        if self.file_path.text() and sheet_name:
            self._load_file(self.file_path.text(), sheet=sheet_name)

    def _load_file(self, path: str, sheet: str | None = None) -> None:
        header_row = smart_header_row(path, sheet_name=sheet)
        try:
            if path.lower().endswith(('.xlsx', '.xls', '.xlsm')):
                if sheet:
                    df = pd.read_excel(path, sheet_name=sheet, header=header_row, dtype=str)
                else:
                    df = pd.read_excel(path, header=header_row, dtype=str)
            else:
                for enc in ["utf-8", "gbk", "gb18030", "utf-8-sig"]:
                    try:
                        df = pd.read_csv(path, header=header_row, dtype=str, encoding=enc)
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    df = pd.read_csv(path, header=header_row, dtype=str)
            df = df.dropna(how="all").dropna(axis=1, how="all")
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取失败:\n{e}")
            return

        if df.empty:
            QMessageBox.warning(self, "提示", "文件为空")
            return

        self._df = df
        self.file_path.setText(path)
        sheet_text = f" | sheet: {sheet}" if sheet else ""
        self.label_file.setText(
            f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行{sheet_text}"
        )

        cols = list(df.columns)
        for combo in self.mappers.values():
            combo.clear()
            combo.addItem("(未选择)")
            combo.addItems(cols)
        self._auto_map(df)
        self.status_message.emit(f"已加载: {os.path.basename(path)}")

    def _auto_map(self, df: pd.DataFrame) -> None:
        KEYWORDS = {
            "日期列": ["GL日期", "日期", "凭证日期", "记账日期"],
            "凭证号列": ["单据编号", "凭证号", "凭证编号", "编号"],
            "科目代码列": ["科目代码", "科目编码", "科目编号"],
            "科目名称列": ["会计科目描述", "科目名称", "科目"],
            "摘要列": ["日记帐行说明", "摘要", "说明", "备注"],
            "借方金额列": ["本币借项发生额", "借方", "借方金额"],
            "贷方金额列": ["本币贷项发生额", "贷方", "贷方金额"],
        }
        cols = list(df.columns)
        for field, kws in KEYWORDS.items():
            for col in cols:
                if any(kw in col for kw in kws):
                    idx = cols.index(col) + 1
                    self.mappers[field].setCurrentIndex(idx)
                    break

    def _on_run(self) -> None:
        if self._df is None:
            QMessageBox.warning(self, "提示", "请先加载序时帐文件")
            return

        cols = {k: v.currentText() for k, v in self.mappers.items()}
        if any(c == "(未选择)" for c in cols.values()):
            QMessageBox.warning(self, "提示", "请完成所有列映射")
            return

        mapping = ColumnMapping(
            date=cols["日期列"],
            voucher_type="",  # 阿里序时帐无凭证类型
            voucher_no=cols["凭证号列"],
            debit=cols["借方金额列"],
            credit=cols["贷方金额列"],
            account_code=cols["科目代码列"],
            account_name=cols["科目名称列"],
            abstract=cols["摘要列"],
        )

        try:
            counterpart, debug = self._engine._compute_counterparts(self._df, mapping)
            self._result_df = self._df.copy()
            self._result_df["对方科目"] = counterpart.values

            self._populate_preview(self._result_df)
            self.btn_save.setEnabled(True)

            total = len(self._result_df)
            empty = debug.get("empty_total", 0)
            red = debug.get("red_letter_count", 0)
            vouchers = debug.get("voucher_count", 0)
            self.summary_view.setText(
                f"共 {total} 行 | {vouchers} 张凭证\n"
                f"对方科目已计算：红字冲销 {red} 处，空值 {empty} 行"
            )
            self.status_message.emit(
                f"对方科目计算完成: {total} 行, {vouchers} 凭证"
            )
        except Exception as e:
            QMessageBox.critical(self, "计算失败", str(e))

    def _populate_preview(self, df: pd.DataFrame) -> None:
        df_show = df.head(50)
        cols = list(df_show.columns)
        self.preview_table.setColumnCount(len(cols))
        self.preview_table.setHorizontalHeaderLabels(cols)
        self.preview_table.setRowCount(len(df_show))

        dark = theme_manager.current_effective() == ThemeMode.DARK
        for r in range(len(df_show)):
            for c, col in enumerate(cols):
                val = df_show.iloc[r, c]
                text = "" if pd.isna(val) else str(val)
                item = QTableWidgetItem(text)
                item.setForeground(QColor(0, 0, 0) if not dark else QColor("#f0f0f0"))
                item.setToolTip(text)
                self.preview_table.setItem(r, c, item)

        self.preview_table.resizeColumnsToContents()
        for c in range(len(cols)):
            if self.preview_table.columnWidth(c) > 250:
                self.preview_table.setColumnWidth(c, 250)

    def _on_save(self) -> None:
        if not hasattr(self, "_result_df") or self._result_df is None:
            return
        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存结果", "序时帐_对方科目.xlsx",
            "Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return
        try:
            self._result_df.to_excel(save_path, index=False)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            QMessageBox.information(self, "保存成功", f"已保存 {len(self._result_df)} 行到:\n{save_path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")