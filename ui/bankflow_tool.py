"""银行流水核对 — UI 组件

基于 bank-flow-reconciliation skill 封装。
"""
from __future__ import annotations

import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox,
    QGroupBox, QComboBox, QFormLayout, QTabWidget, QProgressBar, QSplitter,
    QTextEdit, QListWidget, QListWidgetItem,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor

from core.bankflow_engine import (
    GLConfig, BankConfig, GLProcessor, BankProcessor, ReconciliationEngine,
    format_date,
)
from core.utils import smart_header_row
from core.theme import get_text_color, get_warning_bg_color
from core.sheet_selector import SheetSelector
from core.utils import smart_header_row, find_best_sheet
import pandas as pd


class FieldMapperRow(QWidget):
    """单行字段映射：左侧字段名标签 + 右侧列名下拉框"""
    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(label))
        self.combo = QComboBox()
        self.combo.addItem("(未选择)")
        layout.addWidget(self.combo, 1)

    def set_columns(self, columns: list[str]) -> None:
        self.combo.clear()
        self.combo.addItem("(未选择)")
        self.combo.addItems(columns)

    def value(self) -> str:
        text = self.combo.currentText()
        return "" if text == "(未选择)" else text

    def set_value(self, col: str) -> None:
        if not col:
            return
        idx = self.combo.findText(col)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)


class BankflowTool(QWidget):
    """银行流水核对工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._df_gl: pd.DataFrame | None = None
        self._df_bank: pd.DataFrame | None = None
        self._gl_config = GLConfig()
        self._bank_config = BankConfig()
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        splitter = QSplitter(Qt.Vertical)

        # ── 1. 序时账 ──
        gl_group = QGroupBox("1️⃣ 序时账")
        gl_layout = QVBoxLayout(gl_group)

        gl_file_row = QHBoxLayout()
        self.gl_path = QLineEdit()
        self.gl_path.setReadOnly(True)
        self.gl_btn = QPushButton("选择文件")
        self.gl_btn.clicked.connect(lambda: self._load_file("gl"))
        self.gl_sheet = SheetSelector()
        self.gl_sheet.sheet_changed.connect(
            lambda _s: self._on_sheet_changed("gl")
        )
        self.gl_label = QLabel("")
        self.gl_label.setStyleSheet("color: gray;")
        gl_file_row.addWidget(self.gl_path, 1)
        gl_file_row.addWidget(self.gl_sheet, 0)
        gl_file_row.addWidget(self.gl_btn)
        gl_file_row.addWidget(self.gl_label)
        gl_layout.addLayout(gl_file_row)

        self.gl_form = QFormLayout()
        self.gl_mappers: dict[str, FieldMapperRow] = {}
        for field in ["日期列", "凭证号列", "科目代码列", "科目名称列", "摘要列",
                       "借方金额列", "贷方金额列", "对方科目列", "交易对手列"]:
            row = FieldMapperRow(field + ":")
            self.gl_mappers[field] = row
            self.gl_form.addRow(row)
        # 银行存款科目代码（多值）
        self.gl_bank_subjects = QLineEdit()
        self.gl_bank_subjects.setPlaceholderText("如: 1002（多个用逗号分隔）")
        self.gl_form.addRow("银行存款代码:", self.gl_bank_subjects)
        gl_layout.addLayout(self.gl_form)

        splitter.addWidget(gl_group)

        # ── 2. 银行流水 ──
        bank_group = QGroupBox("2️⃣ 银行流水")
        bank_layout = QVBoxLayout(bank_group)

        bank_file_row = QHBoxLayout()
        self.bank_path = QLineEdit()
        self.bank_path.setReadOnly(True)
        self.bank_btn = QPushButton("选择文件")
        self.bank_btn.clicked.connect(lambda: self._load_file("bank"))
        self.bank_sheet = SheetSelector()
        self.bank_sheet.sheet_changed.connect(
            lambda _s: self._on_sheet_changed("bank")
        )
        self.bank_label = QLabel("")
        self.bank_label.setStyleSheet("color: gray;")
        bank_file_row.addWidget(self.bank_path, 1)
        bank_file_row.addWidget(self.bank_sheet, 0)
        bank_file_row.addWidget(self.bank_btn)
        bank_file_row.addWidget(self.bank_label)
        bank_layout.addLayout(bank_file_row)

        self.bank_form = QFormLayout()
        self.bank_mappers: dict[str, FieldMapperRow] = {}
        for field in ["日期列", "收入金额列", "支出金额列", "交易对手列", "摘要列"]:
            row = FieldMapperRow(field + ":")
            self.bank_mappers[field] = row
            self.bank_form.addRow(row)
        bank_layout.addLayout(self.bank_form)

        splitter.addWidget(bank_group)
        splitter.setSizes([400, 300])
        layout.addWidget(splitter)

        # ── 操作按钮 ──
        btn_row = QHBoxLayout()
        self.btn_run = QPushButton("🚀 开始核对")
        self.btn_run.setMinimumHeight(36)
        self.btn_run.clicked.connect(self._on_run)
        self.btn_run.setStyleSheet("""
            QPushButton:enabled {
                background-color: #007AFF; color: white; font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:disabled {
                background-color: #ccc; color: #888;
                border-radius: 6px;
            }
        """)
        self.btn_save = QPushButton("💾 保存核对底稿")
        self.btn_save.setMinimumHeight(36)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_run)
        btn_row.addWidget(self.btn_save)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── 摘要 ──
        self.summary_view = QTextEdit()
        self.summary_view.setReadOnly(True)
        self.summary_view.setMaximumHeight(120)
        layout.addWidget(self.summary_view)

        # ── 明细表 ──
        layout.addWidget(QLabel("核对明细:"))
        self.detail_table = QTableWidget()
        self.detail_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.detail_table.setAlternatingRowColors(True)
        self.detail_table.setWordWrap(True)
        self.detail_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.detail_table, 1)

    def _load_file(self, kind: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", "",
            "Excel/CSV (*.xlsx *.xls *.csv)"
        )
        if not path:
            return
        # 初始化 sheet 选择
        if not path.lower().endswith('.csv'):
            preferred = find_best_sheet(path)
        else:
            preferred = None
        sheet_widget = self.gl_sheet if kind == "gl" else self.bank_sheet
        sheet_widget.set_file(path, preferred_sheet=preferred)
        sheet = sheet_widget.current_sheet() or None
        self._load_at_sheet(path, kind, sheet)

    def _load_at_sheet(self, path: str, kind: str, sheet: str | None) -> None:
        header_row = smart_header_row(path, sheet_name=sheet)
        try:
            if path.lower().endswith(('.xlsx', '.xls')):
                if sheet:
                    df = pd.read_excel(path, sheet_name=sheet, header=header_row, dtype=str)
                else:
                    df = pd.read_excel(path, header=header_row, dtype=str)
            else:
                df = pd.read_csv(path, header=header_row, dtype=str, encoding='utf-8', errors='replace')
            df = df.dropna(how='all').dropna(axis=1, how='all')
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取失败:\n{e}")
            return

        cols = list(df.columns)
        sheet_text = f" | sheet: {sheet}" if sheet else ""
        if kind == "gl":
            self._df_gl = df
            self.gl_path.setText(path)
            self.gl_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行{sheet_text}")
            for row in self.gl_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "gl")
        else:
            self._df_bank = df
            self.bank_path.setText(path)
            self.bank_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行")
            for row in self.bank_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "bank")
        self.status_message.emit(f"已加载 {os.path.basename(path)}")

    def _on_sheet_changed(self, kind: str) -> None:
        path_edit = self.gl_path if kind == "gl" else self.bank_path
        sheet_widget = self.gl_sheet if kind == "gl" else self.bank_sheet
        path = path_edit.text()
        if path:
            self._load_at_sheet(path, kind, sheet=sheet_widget.current_sheet() or None)

    def _auto_map_columns(self, df: pd.DataFrame, kind: str) -> None:
        """根据列名关键词自动映射"""
        GL_KEYWORDS = {
            "日期列": ["日期", "凭证日期", "记账日期"],
            "凭证号列": ["凭证号", "凭证编号", "编号"],
            "科目代码列": ["科目代码", "科目编码", "科目编号"],
            "科目名称列": ["科目名称"],
            "摘要列": ["摘要", "说明", "备注"],
            "借方金额列": ["借方", "借方金额"],
            "贷方金额列": ["贷方", "贷方金额"],
            "对方科目列": ["对方科目"],
            "交易对手列": ["交易对手", "往来单位", "客商", "客户"],
        }
        BANK_KEYWORDS = {
            "日期列": ["日期", "交易日期", "交易时间"],
            "收入金额列": ["收入", "贷方", "转入", "进账"],
            "支出金额列": ["支出", "借方", "转出", "出账"],
            "交易对手列": ["对方户名", "对方单位", "对手", "客户名称"],
            "摘要列": ["摘要", "备注", "用途"],
        }
        keywords = GL_KEYWORDS if kind == "gl" else BANK_KEYWORDS
        mappers = self.gl_mappers if kind == "gl" else self.bank_mappers

        cols = list(df.columns)
        for field, kws in keywords.items():
            for col in cols:
                if any(kw in col for kw in kws):
                    mappers[field].set_value(col)
                    break

    def _collect_config(self) -> None:
        """从 UI 收集配置"""
        self._gl_config.file_path = self.gl_path.text()
        self._gl_config.date_col = self.gl_mappers["日期列"].value()
        self._gl_config.voucher_col = self.gl_mappers["凭证号列"].value()
        self._gl_config.subject_code_col = self.gl_mappers["科目代码列"].value()
        self._gl_config.subject_name_col = self.gl_mappers["科目名称列"].value()
        self._gl_config.summary_col = self.gl_mappers["摘要列"].value()
        self._gl_config.debit_col = self.gl_mappers["借方金额列"].value()
        self._gl_config.credit_col = self.gl_mappers["贷方金额列"].value()
        self._gl_config.counterparty_col = self.gl_mappers["交易对手列"].value()
        self._gl_config.bank_subjects = [
            s.strip() for s in self.gl_bank_subjects.text().replace('，', ',').split(',')
            if s.strip()
        ]

    def handle_dropped_file(self, path: str) -> None:
        """拖放：按当前已加载状态加载为序时帐或银行流水"""
        if os.path.isdir(path):
            QMessageBox.information(self, "提示", "请拖入 Excel/CSV 文件")
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".xlsx", ".xls", ".csv"):
            QMessageBox.information(self, "提示", "仅支持 Excel/CSV 文件")
            return
        # 序时帐已加载 → 加载为银行流水；否则优先作为序时帐
        if self._df_gl is not None and self._df_bank is None:
            self._load_at(path, "bank")
        else:
            self._load_at(path, "gl")

    def _load_at(self, path: str, kind: str) -> None:
        """从给定路径加载文件（拖放用），先初始化 sheet 选择"""
        if not path.lower().endswith('.csv'):
            preferred = find_best_sheet(path)
        else:
            preferred = None
        sheet_widget = self.gl_sheet if kind == "gl" else self.bank_sheet
        sheet_widget.set_file(path, preferred_sheet=preferred)
        sheet = sheet_widget.current_sheet() or None
        self._load_at_sheet(path, kind, sheet)

    def _load_at(self, path: str, kind: str) -> None:
        """从给定路径加载文件，复用 _load_file 逻辑但接受显式路径"""
        from core.utils import smart_header_row
        header_row = smart_header_row(path)
        try:
            import pandas as pd
            if path.lower().endswith(('.xlsx', '.xls')):
                df = pd.read_excel(path, header=header_row, dtype=str)
            else:
                df = pd.read_csv(path, header=header_row, dtype=str, encoding='utf-8', errors='replace')
            df = df.dropna(how='all').dropna(axis=1, how='all')
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取失败:\n{e}")
            return

        cols = list(df.columns)
        if kind == "gl":
            self._df_gl = df
            self.gl_path.setText(path)
            self.gl_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行")
            for row in self.gl_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "gl")
            self.status_message.emit(f"已加载序时帐: {os.path.basename(path)}")
        else:
            self._df_bank = df
            self.bank_path.setText(path)
            self.bank_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行")
            for row in self.bank_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "bank")
            self.status_message.emit(f"已加载银行流水: {os.path.basename(path)}")

        self._bank_config.file_path = self.bank_path.text()
        self._bank_config.date_col = self.bank_mappers["日期列"].value()
        self._bank_config.income_col = self.bank_mappers["收入金额列"].value()
        self._bank_config.expense_col = self.bank_mappers["支出金额列"].value()
        self._bank_config.counterparty_col = self.bank_mappers["交易对手列"].value()
        self._bank_config.summary_col = self.bank_mappers["摘要列"].value()

    def _on_run(self) -> None:
        self._collect_config()

        if not self._gl_config.is_valid():
            QMessageBox.warning(self, "配置错误",
                "请检查序时账配置：\n- 必填：日期/凭证号/科目代码/借方/贷方列 + 银行存款代码")
            return
        if not self._bank_config.is_valid():
            QMessageBox.warning(self, "配置错误",
                "请检查银行流水配置：\n- 必填：日期/收入/支出列")
            return

        try:
            gl_proc = GLProcessor(self._gl_config)
            df_gl = gl_proc.load()
            if df_gl.empty:
                QMessageBox.warning(self, "无数据", "序时账未找到银行存款行")
                return

            bank_proc = BankProcessor(self._bank_config)
            df_bank = bank_proc.load()
            if df_bank.empty:
                QMessageBox.warning(self, "无数据", "银行流水为空或读取失败")
                return

            engine = ReconciliationEngine(df_bank, df_gl)
            df_summary, df_detail = engine.run()

            # 显示摘要
            if not df_summary.empty:
                row = df_summary.iloc[0]
                msg = (
                    f"匹配率（金额）: 银行 {row['银行流水匹配率(金额)']:.1%} / "
                    f"序时账 {row['序时账匹配率(金额)']:.1%}\n"
                    f"匹配率（条数）: 银行 {row['银行流水匹配率(条数)']:.1%} / "
                    f"序时账 {row['序时账匹配率(条数)']:.1%}\n"
                    f"匹配明细: 银行 {row['银行流水匹配笔数']}/{row['银行流水总笔数']} | "
                    f"序时账 {row['序时账匹配笔数']}/{row['序时账总笔数']}\n"
                    f"分层命中: L1={row['L1']} L2={row['L2']} L3={row['L3']} "
                    f"L6={row['L6']} L8={row['L8']} L9={row['L9']}"
                )
                self.summary_view.setText(msg)
                self.status_message.emit(
                    f"核对完成: 银行 {row['银行流水匹配笔数']}/{row['银行流水总笔数']} | "
                    f"序时账 {row['序时账匹配笔数']}/{row['序时账总笔数']}"
                )

            # 显示明细
            self._detail_df = df_detail
            self._summary_df = df_summary
            self._populate_detail(df_detail)
            self.btn_save.setEnabled(True)

        except Exception as e:
            QMessageBox.critical(self, "核对失败", str(e))
            import traceback
            traceback.print_exc()

    def _populate_detail(self, df: pd.DataFrame) -> None:
        if df.empty:
            self.detail_table.setRowCount(0)
            self.detail_table.setColumnCount(0)
            return

        # 限前 500 行展示
        df_show = df.head(500)
        cols = list(df_show.columns)
        self.detail_table.setColumnCount(len(cols))
        self.detail_table.setHorizontalHeaderLabels(cols)
        self.detail_table.setRowCount(len(df_show))

        for r in range(len(df_show)):
            for c, col in enumerate(cols):
                val = str(df_show.iloc[r, c]) if pd.notna(df_show.iloc[r, c]) else ""
                item = QTableWidgetItem(val)
                item.setForeground(get_text_color())
                # 已匹配行 vs 未匹配行用不同颜色
                status = str(df_show.iloc[r].get("核对状态", ""))
                if "未匹配" in status:
                    item.setBackground(get_warning_bg_color())
                self.detail_table.setItem(r, c, item)

        self.detail_table.resizeColumnsToContents()
        for c in range(len(cols)):
            if self.detail_table.columnWidth(c) > 200:
                self.detail_table.setColumnWidth(c, 200)

    def _on_save(self) -> None:
        if not hasattr(self, "_detail_df") or self._detail_df is None:
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存核对底稿", "银行流水核对底稿.xlsx",
            "Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return
        try:
            with pd.ExcelWriter(save_path, engine='openpyxl') as writer:
                if hasattr(self, "_summary_df") and self._summary_df is not None:
                    self._summary_df.to_excel(writer, sheet_name='核对摘要', index=False)
                self._detail_df.to_excel(writer, sheet_name='核对明细', index=False)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            QMessageBox.information(self, "保存成功", f"已保存到:\n{save_path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")