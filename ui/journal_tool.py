"""序时帐处理 — UI 组件"""
from __future__ import annotations

import os
import pandas as pd
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QFileDialog, QMessageBox, QGroupBox, QComboBox, QTextEdit,
    QFormLayout, QSplitter,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.journal_engine import (
    JournalEngine,
    ColumnMapping,
    HierarchyRule,
)
from core.theme import get_text_color, get_warning_bg_color
from core.sheet_selector import SheetSelector
from core.utils import find_best_sheet


class JournalTool(QWidget):
    """序时帐处理工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = JournalEngine()
        self._balance_df: pd.DataFrame | None = None
        self._journal_df: pd.DataFrame | None = None
        self._mapping = ColumnMapping()
        self._hierarchy = HierarchyRule()
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 1. 科目余额表上传 ──
        balance_group = QGroupBox("1️⃣ 上传科目余额表")
        balance_layout = QHBoxLayout(balance_group)

        self.edit_balance = QLineEdit()
        self.edit_balance.setReadOnly(True)
        self.edit_balance.setPlaceholderText("选择科目余额表...")
        self.btn_balance = QPushButton("选择")
        self.btn_balance.clicked.connect(self._on_load_balance)

        self.balance_sheet = SheetSelector()
        self.balance_sheet.sheet_changed.connect(self._on_balance_sheet_changed)

        self.label_balance = QLabel("")
        self.label_balance.setStyleSheet("color: gray;")

        balance_layout.addWidget(self.edit_balance, 1)
        balance_layout.addWidget(self.balance_sheet, 0)
        balance_layout.addWidget(self.btn_balance)
        balance_layout.addWidget(self.label_balance)
        layout.addWidget(balance_group)

        # 余额表列映射
        self.balance_form = QFormLayout()
        self.balance_form_widget = QGroupBox("余额表列映射")
        self.balance_form_widget.setLayout(self.balance_form)
        self.combo_balance_code = QComboBox()
        self.combo_balance_code.currentTextChanged.connect(self._on_balance_changed)
        self.combo_balance_name = QComboBox()
        self.balance_form.addRow("科目代码列:", self.combo_balance_code)
        self.balance_form.addRow("科目名称列:", self.combo_balance_name)
        self.label_hierarchy = QLabel("")
        self.label_hierarchy.setStyleSheet("color: gray;")
        self.balance_form.addRow("推断层级:", self.label_hierarchy)
        layout.addWidget(self.balance_form_widget)
        self.balance_form_widget.setVisible(False)

        # ── 2. 序时帐上传 ──
        journal_group = QGroupBox("2️⃣ 上传序时帐")
        journal_layout = QHBoxLayout(journal_group)

        self.edit_journal = QLineEdit()
        self.edit_journal.setReadOnly(True)
        self.edit_journal.setPlaceholderText("选择序时帐文件...")
        self.btn_journal = QPushButton("选择")
        self.btn_journal.clicked.connect(self._on_load_journal)

        self.journal_sheet = SheetSelector()
        self.journal_sheet.sheet_changed.connect(self._on_journal_sheet_changed)

        self.label_journal = QLabel("")
        self.label_journal.setStyleSheet("color: gray;")

        journal_layout.addWidget(self.edit_journal, 1)
        journal_layout.addWidget(self.journal_sheet, 0)
        journal_layout.addWidget(self.btn_journal)
        journal_layout.addWidget(self.label_journal)
        layout.addWidget(journal_group)

        # 序时帐列映射
        self.journal_form_widget = QGroupBox("序时帐列映射")
        self.journal_form = QFormLayout(self.journal_form_widget)
        self.combo_date = QComboBox()
        self.combo_voucher_type = QComboBox()
        self.combo_voucher_no = QComboBox()
        self.combo_debit = QComboBox()
        self.combo_credit = QComboBox()
        self.combo_account_code = QComboBox()
        self.combo_account_name = QComboBox()

        for combo in [self.combo_date, self.combo_voucher_type, self.combo_voucher_no,
                       self.combo_debit, self.combo_credit, self.combo_account_code,
                       self.combo_account_name]:
            combo.currentTextChanged.connect(self._on_mapping_changed)

        self.journal_form.addRow("日期列:", self.combo_date)
        self.journal_form.addRow("凭证类型列:", self.combo_voucher_type)
        self.journal_form.addRow("凭证编号列:", self.combo_voucher_no)
        self.journal_form.addRow("借方金额列:", self.combo_debit)
        self.journal_form.addRow("贷方金额列:", self.combo_credit)
        self.journal_form.addRow("科目代码列:", self.combo_account_code)
        self.journal_form.addRow("科目名称列:", self.combo_account_name)
        layout.addWidget(self.journal_form_widget)
        self.journal_form_widget.setVisible(False)

        # ── 预览 ──
        layout.addWidget(QLabel("预览处理结果（前 20 行）:"))

        self.preview_table = QTableWidget()
        self.preview_table.setColumnCount(0)
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setWordWrap(True)
        self.preview_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.preview_table, 1)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        self.btn_save = QPushButton("💾 保存到新文件")
        self.btn_save.setMinimumHeight(36)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_save)
        layout.addLayout(btn_row)

    # ── 加载余额表 ──

    def _on_load_balance(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择科目余额表", "",
            "Excel/CSV 文件 (*.xlsx *.xls *.csv)"
        )
        if not file_path:
            return
        # 初始化 sheet 选择
        preferred = find_best_sheet(file_path) if not file_path.lower().endswith('.csv') else None
        self.balance_sheet.set_file(file_path, preferred_sheet=preferred)
        self._load_balance_from(file_path, sheet=self.balance_sheet.current_sheet() or None)

    def _load_balance_from(self, file_path: str, sheet: str | None) -> None:
        try:
            info = self._engine.detect_header_and_load(file_path, sheet_name=sheet)
            if info is None:
                QMessageBox.critical(self, "错误", "无法识别该文件的表头")
                return
            self._balance_df = info.df
            self._balance_info = info
            self.edit_balance.setText(file_path)
            title = info.title_summary()
            sheet_text = f" | sheet: {sheet}" if sheet else ""
            if title:
                title_preview = title[:60] + ("..." if len(title) > 60 else "")
                self.label_balance.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行{sheet_text} | 标题: {title_preview}"
                )
            else:
                self.label_balance.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行{sheet_text}"
                )
            self.balance_form_widget.setVisible(True)
            self._populate_balance_combos()
            self._on_balance_changed()
            self.status_message.emit(f"已加载余额表: {os.path.basename(file_path)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取余额表失败:\n{e}")

    def _on_balance_sheet_changed(self, sheet_name: str) -> None:
        file_path = self.edit_balance.text()
        if file_path and sheet_name:
            self._load_balance_from(file_path, sheet=sheet_name)

    def _populate_balance_combos(self) -> None:
        cols = list(self._balance_df.columns)
        self.combo_balance_code.clear()
        self.combo_balance_code.addItems(cols)
        self.combo_balance_name.clear()
        self.combo_balance_name.addItems(cols)

        # 自动识别：复用引擎的 COLUMN_KEYWORDS（账户代码/名称匹配）
        from core.journal_engine import COLUMN_KEYWORDS
        code_keywords = COLUMN_KEYWORDS["account_code"]
        name_keywords = COLUMN_KEYWORDS["account_name"]
        for i, col in enumerate(cols):
            col_str = str(col).lower()
            if not self.combo_balance_code.currentIndex() and any(
                kw.lower() in col_str for kw in code_keywords
            ):
                self.combo_balance_code.setCurrentIndex(i)
            if not self.combo_balance_name.currentIndex() and any(
                kw.lower() in col_str for kw in name_keywords
            ):
                self.combo_balance_name.setCurrentIndex(i)

    def _on_balance_changed(self) -> None:
        if self._balance_df is None:
            return
        code_col = self.combo_balance_code.currentText()
        name_col = self.combo_balance_name.currentText()
        if not code_col:
            return

        self._hierarchy = self._engine.infer_hierarchy(
            self._balance_df, code_col,
            name_col=name_col if name_col != code_col else None,
        )
        desc = self._describe_hierarchy(self._hierarchy)
        self.label_hierarchy.setText(desc)
        # 显示识别的代码/名称映射数量
        n = len(self._hierarchy.code_to_name)
        self.status_message.emit(f"余额表层级: {desc}（{n} 条代码-名称映射）")

    def _describe_hierarchy(self, rule: HierarchyRule) -> str:
        if rule.separator:
            return f"使用分隔符「{rule.separator}」拆分"
        elif rule.level_lens:
            return f"按位数拆分: {rule.level_lens}"
        return "无明确规律"

    # ── 加载序时帐 ──

    def _on_load_journal(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择序时帐文件", "",
            "Excel/CSV 文件 (*.xlsx *.xls *.csv)"
        )
        if not file_path:
            return
        preferred = find_best_sheet(file_path) if not file_path.lower().endswith('.csv') else None
        self.journal_sheet.set_file(file_path, preferred_sheet=preferred)
        self._load_journal_from(file_path, sheet=self.journal_sheet.current_sheet() or None)

    def _load_journal_from(self, file_path: str, sheet: str | None) -> None:
        try:
            info = self._engine.detect_header_and_load(file_path, sheet_name=sheet)
            if info is None:
                QMessageBox.critical(self, "错误", "无法识别该文件的表头")
                return
            self._journal_df = info.df
            self._journal_info = info
            self.edit_journal.setText(file_path)
            title = info.title_summary()
            sheet_text = f" | sheet: {sheet}" if sheet else ""
            if title:
                title_preview = title[:60] + ("..." if len(title) > 60 else "")
                self.label_journal.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行{sheet_text} | 标题: {title_preview}"
                )
            else:
                self.label_journal.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行{sheet_text}"
                )
            self.journal_form_widget.setVisible(True)
            self._populate_journal_combos()
            self._on_mapping_changed()
            self.status_message.emit(f"已加载序时帐: {os.path.basename(file_path)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取序时帐失败:\n{e}")

    def _on_journal_sheet_changed(self, sheet_name: str) -> None:
        file_path = self.edit_journal.text()
        if file_path and sheet_name:
            self._load_journal_from(file_path, sheet=sheet_name)

    def _populate_journal_combos(self) -> None:
        cols = list(self._journal_df.columns)
        combos = [self.combo_date, self.combo_voucher_type, self.combo_voucher_no,
                   self.combo_debit, self.combo_credit, self.combo_account_code,
                   self.combo_account_name]
        for c in combos:
            c.clear()
            c.addItem("(未选择)")
            c.addItems(cols)

        # 自动识别
        mapping = self._engine.detect_columns(self._journal_df)
        self._mapping = mapping

        field_to_combo = {
            "date": self.combo_date,
            "voucher_type": self.combo_voucher_type,
            "voucher_no": self.combo_voucher_no,
            "debit": self.combo_debit,
            "credit": self.combo_credit,
            "account_code": self.combo_account_code,
            "account_name": self.combo_account_name,
        }
        for field, col in vars(mapping).items():
            if col and col in cols and field in field_to_combo:
                idx = cols.index(col) + 1  # +1 because of "(未选择)"
                field_to_combo[field].setCurrentIndex(idx)

    def _on_mapping_changed(self) -> None:
        # 将 UI 选择同步到 mapping
        cols = list(self._journal_df.columns) if self._journal_df is not None else []

        def get_idx_text(combo) -> str:
            text = combo.currentText()
            return text if text != "(未选择)" else ""

        self._mapping.date = get_idx_text(self.combo_date)
        self._mapping.voucher_type = get_idx_text(self.combo_voucher_type)
        self._mapping.voucher_no = get_idx_text(self.combo_voucher_no)
        self._mapping.debit = get_idx_text(self.combo_debit)
        self._mapping.credit = get_idx_text(self.combo_credit)
        self._mapping.account_code = get_idx_text(self.combo_account_code)
        self._mapping.account_name = get_idx_text(self.combo_account_name)

        # 自动预览（如果两边都加载了）
        if self._journal_df is not None and self._balance_df is not None:
            self._refresh_preview()

    def _refresh_preview(self) -> None:
        try:
            result = self._engine.process(
                self._journal_df, self._mapping, self._hierarchy
            )
            self._result_df = result
            self._populate_preview(result)
            self.btn_save.setEnabled(True)

            # 显示对方科目空值诊断
            debug = self._engine.get_last_debug()
            if debug.get("empty_total", 0) > 0:
                reasons = "; ".join(
                    f"{k}×{v}" for k, v in debug["empty_reasons"].items()
                )
                self.status_message.emit(
                    f"⚠️ 对方科目空值 {debug['empty_total']} 行（{reasons}）"
                )
            else:
                self.status_message.emit(
                    f"处理完成: {len(result)} 行，{debug.get('voucher_count', 0)} 张凭证"
                )
        except Exception as e:
            QMessageBox.warning(self, "预览失败", str(e))
            self.btn_save.setEnabled(False)

    def _populate_preview(self, df: pd.DataFrame) -> None:
        preview = df.head(20)
        cols = list(preview.columns)
        self.preview_table.setColumnCount(len(cols))
        self.preview_table.setHorizontalHeaderLabels(cols)
        self.preview_table.setRowCount(len(preview))

        for r in range(len(preview)):
            for c, col in enumerate(cols):
                val = str(preview.iloc[r, c]) if pd.notna(preview.iloc[r, c]) else ""
                item = QTableWidgetItem(val)
                item.setForeground(get_text_color())
                self.preview_table.setItem(r, c, item)

        # 自动列宽
        self.preview_table.resizeColumnsToContents()
        # 限制最大列宽以避免长文本撑大界面
        for c in range(len(cols)):
            if self.preview_table.columnWidth(c) > 300:
                self.preview_table.setColumnWidth(c, 300)

    def _on_save(self) -> None:
        if not hasattr(self, "_result_df") or self._result_df is None:
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存处理结果", "序时帐处理结果.xlsx",
            "Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return

        try:
            self._result_df.to_excel(save_path, index=False)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            QMessageBox.information(
                self, "保存成功",
                f"已保存 {len(self._result_df)} 行到:\n{save_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")

    @staticmethod
    def _read_table(file_path: str) -> pd.DataFrame:
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".csv":
            for enc in ["utf-8", "gbk", "gb18030"]:
                try:
                    df = pd.read_csv(file_path, encoding=enc, dtype=str)
                    break
                except Exception:
                    continue
            else:
                df = pd.read_csv(file_path, dtype=str)
        elif ext in [".xlsx", ".xls"]:
            df = pd.read_excel(file_path, dtype=str)
        else:
            raise ValueError(f"不支持的文件格式: {ext}")

        # 处理多级表头（合并单元格）：合并为单层字符串
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [
                " / ".join(str(c) for c in col).strip(" /")
                for col in df.columns
            ]
        # 确保所有列名都是字符串
        df.columns = [str(c) for c in df.columns]
        # 去重列名（防止出现重复）
        seen = {}
        new_cols = []
        for c in df.columns:
            if c in seen:
                seen[c] += 1
                new_cols.append(f"{c}_{seen[c]}")
            else:
                seen[c] = 0
                new_cols.append(c)
        df.columns = new_cols
        return df

    def handle_dropped_file(self, path: str) -> None:
        """拖放：按当前已加载状态决定加载为余额表/序时帐"""
        if os.path.isdir(path):
            QMessageBox.information(self, "提示", "请拖入 Excel/CSV 文件（余额表或序时帐）")
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".xlsx", ".xls", ".csv"):
            QMessageBox.information(self, "提示", "仅支持 Excel/CSV 文件")
            return
        if self._balance_df is not None and self._journal_df is None:
            self._on_load_journal_at(path)
        else:
            self._on_load_balance_at(path)

    def _on_load_balance_at(self, path: str) -> None:
        try:
            preferred = find_best_sheet(path) if not path.lower().endswith('.csv') else None
            self.balance_sheet.set_file(path, preferred_sheet=preferred)
            sheet = self.balance_sheet.current_sheet() or None
            info = self._engine.detect_header_and_load(path, sheet_name=sheet)
            if info is None:
                QMessageBox.critical(self, "错误", "无法识别该文件的表头")
                return
            self._balance_df = info.df
            self._balance_info = info
            self.edit_balance.setText(path)
            title = info.title_summary()
            if title:
                title_preview = title[:60] + ("..." if len(title) > 60 else "")
                self.label_balance.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行 | 标题: {title_preview}"
                )
            else:
                self.label_balance.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行"
                )
            self.balance_form_widget.setVisible(True)
            self._populate_balance_combos()
            self._on_balance_changed()
            self.status_message.emit(f"已加载余额表: {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取余额表失败:\n{e}")

    def _on_load_journal_at(self, path: str) -> None:
        try:
            preferred = find_best_sheet(path) if not path.lower().endswith('.csv') else None
            self.journal_sheet.set_file(path, preferred_sheet=preferred)
            sheet = self.journal_sheet.current_sheet() or None
            info = self._engine.detect_header_and_load(path, sheet_name=sheet)
            if info is None:
                QMessageBox.critical(self, "错误", "无法识别该文件的表头")
                return
            self._journal_df = info.df
            self._journal_info = info
            self.edit_journal.setText(path)
            title = info.title_summary()
            if title:
                title_preview = title[:60] + ("..." if len(title) > 60 else "")
                self.label_journal.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {info.header_row + 1} 行 | 标题: {title_preview}"
                )
            else:
                self.label_journal.setText(
                    f"已加载 {len(info.df)} 行 | 表头: 第 {self._journal_info.header_row + 1} 行"
                )
            self.journal_form_widget.setVisible(True)
            self._populate_journal_combos()
            self._on_mapping_changed()
            self.status_message.emit(f"已加载序时帐: {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取序时帐失败:\n{e}")