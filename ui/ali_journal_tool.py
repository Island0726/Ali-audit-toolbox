"""阿里序时帐对方科目 — UI 组件

功能：加载序时帐 → 识别列（日期/凭证号/科目代码/科目名称/摘要/借方/贷方）
      → 计算对方科目 → 预览 + 保存
"""
from __future__ import annotations

import os

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from core.journal_engine import ColumnMapping, JournalEngine
from core.sheet_selector import SheetSelector
from core.tbd_tagger import add_counterpart_account
from core.theme import PRIMARY_BUTTON_STYLE, enable_table_copy
from core.utils import auto_map_columns, find_best_sheet, smart_header_row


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
        self.btn_run.setStyleSheet(PRIMARY_BUTTON_STYLE)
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
        enable_table_copy(self.preview_table)  # 支持选中复制（Ctrl+C / 右键）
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
        """按统一关键字索引表自动映射列（表在 core/utils.py，含阿里日记帐列名）

        阿里导出的列名（GL日期、单据编号、本币借项发生额、日记帐行说明等）
        已全部收录进统一关键字表，无需单独维护一份。
        """
        auto = auto_map_columns(df.columns, fields=[
            "日期", "凭证号", "科目代码", "科目名称",
            "摘要", "借方金额", "贷方金额",
        ])
        col_list = list(df.columns)
        for field, col in auto.items():
            # 下拉框第 0 项是「(未选择)」，真实列从下标 1 开始，所以 +1
            self.mappers[f"{field}列"].setCurrentIndex(col_list.index(col) + 1)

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

        log_lines: list[str] = []
        try:
            # 与打标流程共用同一口径：报表科目优先、按公司代码分组、金额子组等
            result_df = add_counterpart_account(self._df.copy(), log=log_lines.append, mapping=mapping)
        except Exception as e:
            QMessageBox.critical(self, "计算失败", str(e))
            return

        if "对方科目" not in result_df.columns:
            QMessageBox.warning(self, "无法计算", "\n".join(log_lines) or "数据缺少必要列")
            return

        self._result_df = result_df
        self._populate_preview(self._result_df)
        self.btn_save.setEnabled(True)

        empty = int((self._result_df["对方科目"] == "").sum())
        self.summary_view.setText(
            "\n".join(log_lines)
            + f"\n共 {len(self._result_df)} 行，其中对方科目为空 {empty} 行"
        )
        self.status_message.emit(
            f"对方科目计算完成: {len(self._result_df)} 行"
        )

    def _populate_preview(self, df: pd.DataFrame) -> None:
        from core.theme import populate_table
        populate_table(self.preview_table, df, max_rows=50)

    def _on_save(self) -> None:
        if not hasattr(self, "_result_df") or self._result_df is None:
            return
        save_path, selected_filter = QFileDialog.getSaveFileName(
            self, "保存结果", "序时帐_对方科目",
            "CSV 文件 (*.csv);;Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return
        # 用户未输入扩展名时，按所选过滤器补全
        if not os.path.splitext(save_path)[1]:
            save_path += ".csv" if "CSV" in selected_filter else ".xlsx"
        try:
            if save_path.lower().endswith(".csv"):
                # 数据量可能很大：CSV 保存更快、文件更小（utf-8-sig 兼容 Excel 中文）
                from core.utils import sanitize_csv_cells
                sanitize_csv_cells(self._result_df).to_csv(save_path, index=False, encoding="utf-8-sig")
            else:
                self._result_df.to_excel(save_path, index=False)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            QMessageBox.information(self, "保存成功", f"已保存 {len(self._result_df)} 行到:\n{save_path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")
