"""银行流水核对 — UI 组件

基于 bank-flow-reconciliation skill 封装。
"""
from __future__ import annotations

import copy
import os

import pandas as pd
from PySide6.QtCore import Qt, QThread, Signal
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.bankflow_engine import (
    BankConfig,
    BankProcessor,
    GLConfig,
    GLProcessor,
    ReconciliationEngine,
    read_data_file,
)
from core.sheet_selector import SheetSelector
from core.theme import PRIMARY_BUTTON_STYLE
from core.utils import find_best_sheet, smart_header_row
from ui._worker_base import WorkerThread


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
        # 记录预览实际使用的 Sheet/表头，运行时 Processor 必须读取同一份数据。
        self._gl_sheet_name: str | None = None
        self._bank_sheet_name: str | None = None
        self._gl_header_row = 0
        self._bank_header_row = 0
        self._worker: WorkerThread | None = None
        self._busy = False
        self._worker_handled = False
        self._worker_success = None
        self._worker_error = None
        self._worker_done = None
        self._pending_run: tuple | None = None  # 暂存待执行的匹配参数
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
                       "借方金额列", "贷方金额列", "对方科目列", "交易对手列",
                       "客商辅助项列", "公司列", "账户列"]:
            row = FieldMapperRow(field + ":")
            self.gl_mappers[field] = row
            self.gl_form.addRow(row)
        # 银行存款科目代码（多值）
        self.gl_bank_subjects = QLineEdit()
        self.gl_bank_subjects.setPlaceholderText("如: 1002（多个用逗号分隔）")
        self.gl_form.addRow("银行存款代码:", self.gl_bank_subjects)
        self.gl_partner_helper_extra = QLineEdit()
        self.gl_partner_helper_extra.setPlaceholderText(
            "可选：其他客商辅助列名，多个用逗号分隔（如 客户,供应商）")
        self.gl_form.addRow("其他客商辅助列:", self.gl_partner_helper_extra)
        # 可选范围过滤（源自 skill：范围对齐是低匹配率首要原因）
        self.gl_date_range = QLineEdit()
        self.gl_date_range.setPlaceholderText("可选，如: 2025-01-01,2025-06-30（流水仅覆盖部分时段时用）")
        self.gl_form.addRow("日期范围:", self.gl_date_range)
        self.gl_entity_filter = QLineEdit()
        self.gl_entity_filter.setPlaceholderText("可选，格式: 列名,值1|值2（序时账多主体而流水单一时用）")
        self.gl_form.addRow("主体过滤:", self.gl_entity_filter)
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
        for field in ["日期列", "收入金额列", "支出金额列", "交易对手列", "摘要列",
                       "公司列", "账户列"]:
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
        self.btn_run.setStyleSheet(PRIMARY_BUTTON_STYLE)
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
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", "",
            "Excel 文件 (*.xlsx *.xls *.xlsm *.csv)"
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
        if self._busy:
            return
        header_row = smart_header_row(path, sheet_name=sheet)
        try:
            if path.lower().endswith(('.xlsx', '.xls', '.xlsm')):
                if sheet:
                    df = pd.read_excel(path, sheet_name=sheet, header=header_row, dtype=str)
                else:
                    df = pd.read_excel(path, header=header_row, dtype=str)
            else:
                df = read_data_file(path, header=header_row, dtype=str)
            df = df.dropna(how='all').dropna(axis=1, how='all')
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取失败:\n{e}")
            return

        cols = list(df.columns)
        sheet_text = f" | sheet: {sheet}" if sheet else ""
        if kind == "gl":
            self._df_gl = df
            self._gl_sheet_name = sheet
            self._gl_header_row = header_row
            self.gl_path.setText(path)
            self.gl_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行{sheet_text}")
            for row in self.gl_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "gl")
        else:
            self._df_bank = df
            self._bank_sheet_name = sheet
            self._bank_header_row = header_row
            self.bank_path.setText(path)
            self.bank_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行{sheet_text}")
            for row in self.bank_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "bank")
        self.status_message.emit(f"已加载 {os.path.basename(path)}")

    def _on_sheet_changed(self, kind: str) -> None:
        if self._busy:
            return
        path_edit = self.gl_path if kind == "gl" else self.bank_path
        sheet_widget = self.gl_sheet if kind == "gl" else self.bank_sheet
        path = path_edit.text()
        if path:
            self._load_at_sheet(path, kind, sheet=sheet_widget.current_sheet() or None)

    def _auto_map_columns(self, df: pd.DataFrame, kind: str) -> None:
        """根据列名关键词自动映射"""
        GL_KEYWORDS = {
            "日期列": ["凭证日期", "记账日期", "日期"],
            "凭证号列": ["凭证号", "凭证编号", "编号"],
            "科目代码列": ["科目代码", "科目编码", "科目编号"],
            "科目名称列": ["科目名称"],
            "摘要列": ["摘要", "说明", "备注"],
            "借方金额列": ["借方金额", "借方"],
            "贷方金额列": ["贷方金额", "贷方"],
            "对方科目列": ["对方科目"],
            # 直接列只匹配明确的银行行对手字段；泛化“客户/供应商”归入辅助项。
            "交易对手列": ["交易对手", "往来单位", "对方户名", "对手名称"],
            "客商辅助项列": ["客商辅助", "辅助核算", "供应商", "客户名称", "客户", "客商"],
            "公司列": ["公司名称", "核算主体", "法人主体", "公司", "主体", "组织"],
            "账户列": ["本方账号", "银行账户", "账户编号", "银行账号", "账号", "账户"],
        }
        BANK_KEYWORDS = {
            "日期列": ["交易日期", "交易时间", "日期"],
            "收入金额列": ["收入金额", "收入", "贷方", "转入", "进账"],
            "支出金额列": ["支出金额", "支出", "借方", "转出", "出账"],
            "交易对手列": ["对方户名", "对方单位", "交易对手", "对手", "客户名称"],
            "摘要列": ["摘要", "备注", "用途"],
            "公司列": ["公司名称", "核算主体", "法人主体", "公司", "主体", "组织"],
            "账户列": ["本方账号", "银行账号", "账户编号", "账号", "账户"],
        }
        keywords = GL_KEYWORDS if kind == "gl" else BANK_KEYWORDS
        mappers = self.gl_mappers if kind == "gl" else self.bank_mappers

        cols = list(df.columns)
        used_cols: set[str] = set()
        for field, kws in keywords.items():
            mapped = False
            # 先遍历关键词再遍历列，确保“本方账号”等专用词优先于通用“账号”。
            for kw in kws:
                for col in cols:
                    if col in used_cols:
                        continue
                    if kw in col:
                        mappers[field].set_value(col)
                        used_cols.add(col)
                        mapped = True
                        break
                if mapped:
                    break

        # “往来单位”等列可能在银行行上是直接对手，也可能只在对方科目行上
        # 是辅助客商；允许同一候选同时进入两种配置，由 Processor 按凭证实际值选择。
        if kind == "gl":
            direct_col = mappers["交易对手列"].value()
            if (not mappers["客商辅助项列"].value()
                    and direct_col
                    and any(k in direct_col for k in ["往来单位", "客户", "供应商", "客商"])):
                mappers["客商辅助项列"].set_value(direct_col)

    def _collect_config(self) -> None:
        """从 UI 收集配置"""
        self._gl_config.file_path = self.gl_path.text()
        self._gl_config.date_col = self.gl_mappers["日期列"].value()
        self._gl_config.voucher_col = self.gl_mappers["凭证号列"].value()
        self._gl_config.subject_code_col = self.gl_mappers["科目代码列"].value()
        self._gl_config.subject_name_col = self.gl_mappers["科目名称列"].value()
        self._gl_config.summary_col = self.gl_mappers["摘要列"].value()
        self._gl_config.opposing_subject_col = self.gl_mappers["对方科目列"].value()
        self._gl_config.debit_col = self.gl_mappers["借方金额列"].value()
        self._gl_config.credit_col = self.gl_mappers["贷方金额列"].value()
        self._gl_config.counterparty_col = self.gl_mappers["交易对手列"].value()
        self._gl_config.bank_subjects = [
            s.strip() for s in self.gl_bank_subjects.text().replace('，', ',').split(',')
            if s.strip()
        ]
        helper_cols = [self.gl_mappers["客商辅助项列"].value()]
        helper_cols.extend(
            s.strip() for s in self.gl_partner_helper_extra.text().replace('，', ',').split(',')
            if s.strip()
        )
        # 去重并保持顺序，底层支持按顺序检查多个辅助列。
        self._gl_config.partner_helper_col = ','.join(
            dict.fromkeys(c for c in helper_cols if c))
        self._gl_config.company_col = self.gl_mappers["公司列"].value()
        self._gl_config.account_col = self.gl_mappers["账户列"].value()
        self._gl_config.date_range = self.gl_date_range.text().strip()
        self._gl_config.entity_filter = self.gl_entity_filter.text().strip()
        self._gl_config.sheet_name = self._gl_sheet_name
        self._gl_config.header_row = self._gl_header_row
        # 银行流水配置同样在运行时从 UI 读取（用户可能在加载后手动改列）
        self._bank_config.file_path = self.bank_path.text()
        self._bank_config.date_col = self.bank_mappers["日期列"].value()
        self._bank_config.income_col = self.bank_mappers["收入金额列"].value()
        self._bank_config.expense_col = self.bank_mappers["支出金额列"].value()
        self._bank_config.counterparty_col = self.bank_mappers["交易对手列"].value()
        self._bank_config.summary_col = self.bank_mappers["摘要列"].value()
        self._bank_config.company_col = self.bank_mappers["公司列"].value()
        self._bank_config.account_col = self.bank_mappers["账户列"].value()
        self._bank_config.sheet_name = self._bank_sheet_name
        self._bank_config.header_row = self._bank_header_row

    def handle_dropped_file(self, path: str) -> None:
        """拖放：按当前已加载状态加载为序时帐或银行流水"""
        if self._busy:
            return
        if os.path.isdir(path):
            QMessageBox.information(self, "提示", "请拖入 Excel/CSV 文件")
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".xlsx", ".xls", ".xlsm", ".csv"):
            QMessageBox.information(self, "提示", "仅支持 Excel/CSV 文件")
            return
        # 序时帐已加载 → 加载为银行流水；否则优先作为序时帐
        if self._df_gl is not None and self._df_bank is None:
            self._load_at(path, "bank")
        else:
            self._load_at(path, "gl")

    def _load_at(self, path: str, kind: str) -> None:
        """从给定路径加载文件，复用 _load_file 逻辑但接受显式路径"""
        from core.utils import smart_header_row
        header_row = smart_header_row(path)
        try:
            import pandas as pd
            if path.lower().endswith(('.xlsx', '.xls', '.xlsm')):
                df = pd.read_excel(path, header=header_row, dtype=str)
            else:
                df = read_data_file(path, header=header_row, dtype=str)
            df = df.dropna(how='all').dropna(axis=1, how='all')
            df.columns = [str(c).strip() for c in df.columns]
        except Exception as e:
            QMessageBox.critical(self, "错误", f"读取失败:\n{e}")
            return

        cols = list(df.columns)
        if kind == "gl":
            self._df_gl = df
            self._gl_sheet_name = None
            self._gl_header_row = header_row
            self.gl_path.setText(path)
            self.gl_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行")
            for row in self.gl_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "gl")
            self.status_message.emit(f"已加载序时帐: {os.path.basename(path)}")
        else:
            self._df_bank = df
            self._bank_sheet_name = None
            self._bank_header_row = header_row
            self.bank_path.setText(path)
            self.bank_label.setText(f"已加载 {len(df)} 行 | 表头: 第 {header_row + 1} 行")
            for row in self.bank_mappers.values():
                row.set_columns(cols)
            self._auto_map_columns(df, "bank")
            self.status_message.emit(f"已加载银行流水: {os.path.basename(path)}")

    # ── 后台读取与核对 ──

    def _load_inputs(self, gl_config, bank_config) -> dict:
        """worker 线程：只读文件、清洗数据，不碰任何界面控件。"""
        gl_proc = GLProcessor(gl_config)
        df_gl = gl_proc.load()
        result = {
            "df_gl": df_gl,
            "df_bank": None,
            "gl_warnings": list(getattr(gl_proc, "warnings", [])),
            "bank_warnings": [],
        }
        # 序时账没数据时和原来的行为一样，不再读银行流水。
        if df_gl.empty:
            return result

        bank_proc = BankProcessor(bank_config)
        result["df_bank"] = bank_proc.load()
        result["bank_warnings"] = list(getattr(bank_proc, "warnings", []))
        return result

    def _on_run(self) -> None:
        if self._busy:
            return
        self._collect_config()

        if not self._gl_config.is_valid():
            QMessageBox.warning(self, "配置错误",
                "请检查序时账配置：\n- 必填：日期/凭证号/科目代码/借方/贷方列 + 银行存款代码")
            return
        if not self._bank_config.is_valid():
            QMessageBox.warning(self, "配置错误",
                "请检查银行流水配置：\n- 必填：日期/收入/支出列")
            return

        # 配置在主线程先复制一份，worker 运行期间用户改下拉框也不影响本次核对。
        gl_config = copy.deepcopy(self._gl_config)
        bank_config = copy.deepcopy(self._bank_config)
        load_inputs = self._load_inputs
        self._pending_run = None
        self.summary_view.setText("正在读取序时账和银行流水...")
        self.status_message.emit("正在读取序时账和银行流水...")

        self._start_worker(
            lambda: load_inputs(gl_config, bank_config),
            lambda data: self._on_inputs_loaded(data, gl_config, bank_config),
            lambda message: QMessageBox.critical(self, "核对失败", message),
            self._after_load_finished,
        )

    def _on_inputs_loaded(self, data: dict, gl_config, bank_config) -> None:
        """主线程：检查读取结果，并决定是否继续跑匹配。"""
        df_gl = data["df_gl"]
        df_bank = data["df_bank"]
        if df_gl.empty:
            QMessageBox.warning(self, "无数据", "序时账未找到银行存款行")
            return
        if df_bank is None or df_bank.empty:
            QMessageBox.warning(self, "无数据", "银行流水为空或读取失败")
            return

        # ⓾ 客商缺失确认：根据处理后的实际值判断，而不是只看是否映射了列。
        gl_has_partner = ('__partner__' in df_gl.columns
                          and df_gl['__partner__'].fillna('').astype(str).str.strip().ne('').any())
        bank_has_partner = ('__bank_partner__' in df_bank.columns
                            and df_bank['__bank_partner__'].fillna('').astype(str).str.strip().ne('').any())
        if not gl_has_partner and not bank_has_partner:
            ret = QMessageBox.question(
                self, "客商信息缺失",
                "序时账和银行流水中均未读取到有效交易对手/客商信息，\n"
                "仅用金额+日期匹配，匹配率预计仅 30-50%。\n\n"
                "建议先检查「交易对手列」或「客商辅助项列」。\n是否仍要继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return

        # 留到当前 worker 完全结束、busy 解除后再启动匹配任务。
        self._pending_run = (
            df_bank, df_gl, gl_config, bank_config,
            data["gl_warnings"], data["bank_warnings"],
        )
        self.summary_view.setText("正在核对流水...")
        self.status_message.emit("正在核对流水...")

    def _after_load_finished(self) -> None:
        """读取任务结束后，如果前面确认继续，就启动真正的匹配任务。"""
        pending = self._pending_run
        self._pending_run = None
        if pending is None:
            return
        df_bank, df_gl, gl_config, bank_config, gl_warnings, bank_warnings = pending

        def run_engine():
            # worker 线程：纯计算，返回结果给主线程展示。
            engine = ReconciliationEngine(
                df_bank, df_gl, gl_cfg=gl_config, bank_cfg=bank_config
            )
            df_summary, df_detail = engine.run()
            return engine, df_summary, df_detail

        self._start_worker(
            run_engine,
            lambda result: self._on_run_completed(result, gl_warnings, bank_warnings),
            lambda message: QMessageBox.critical(self, "核对失败", message),
        )

    def _on_run_completed(self, result, gl_warnings: list[str], bank_warnings: list[str]) -> None:
        """主线程：只负责把后台算出的结果画到界面。"""
        engine, df_summary, df_detail = result
        self._engine = engine

        # 显示摘要（按 [公司+账号] 分组）
        if not df_summary.empty:
            lines = []
            for _, row in df_summary.iterrows():
                company = str(row.get('公司', ''))
                acc = str(row.get('账号', ''))
                group_name = f"{company}/{acc}"
                group_disp = group_name if len(group_name) <= 30 else group_name[:28] + '…'
                lines.append(
                    f"[{group_disp}] 金额: 银行 {row['银行流水匹配率(金额)']:.1%} / "
                    f"序时账 {row['序时账匹配率(金额)']:.1%} | "
                    f"条数: 银行 {row['银行流水匹配率(条数)']:.1%} / "
                    f"序时账 {row['序时账匹配率(条数)']:.1%} | "
                    f"笔数: 银行 {row['银行流水匹配笔数']}/{row['银行流水总笔数']} | "
                    f"序时账 {row['序时账匹配笔数']}/{row['序时账总笔数']}"
                )
            layer_parts = [f"L{i}={engine.l_stats.get(f'L{i}', 0)}"
                           for i in range(1, 10)
                           if engine.l_stats.get(f'L{i}', 0) > 0]
            msg = "\n".join(lines)
            if layer_parts:
                msg += "\n分层命中: " + " ".join(layer_parts)
            msg += "\n（金额匹配率 ≥90% 即正常；条数低于金额多因汇总记账）"
            all_warnings = list(gl_warnings) + list(bank_warnings) \
                + list(getattr(engine, 'warnings', []))
            if all_warnings:
                msg += "\n⚠ " + "\n⚠ ".join(all_warnings)
            self.summary_view.setText(msg)
            bank_matched = int(df_summary['银行流水匹配笔数'].sum())
            bank_total = int(df_summary['银行流水总笔数'].sum())
            gl_matched = int(df_summary['序时账匹配笔数'].sum())
            gl_total = int(df_summary['序时账总笔数'].sum())
            self.status_message.emit(
                f"核对完成: 银行 {bank_matched}/{bank_total} | "
                f"序时账 {gl_matched}/{gl_total}"
                + (f" | {len(df_summary)} 个公司/账户组" if len(df_summary) > 1 else "")
            )

        # 显示明细
        self._detail_df = df_detail
        self._summary_df = df_summary
        self._populate_detail(df_detail)
        self._refresh_actions()

    def _populate_detail(self, df: pd.DataFrame) -> None:
        from core.theme import populate_table
        populate_table(self.detail_table, df, max_rows=500)
        # 标记未匹配行背景色
        if "核对状态" in df.columns:
            from core.theme import get_warning_bg_color
            bg = get_warning_bg_color()
            for r in range(min(len(df), 500)):
                status = str(df.iloc[r].get("核对状态", ""))
                if "未匹配" in status:
                    for c in range(self.detail_table.columnCount()):
                        item = self.detail_table.item(r, c)
                        if item:
                            item.setBackground(bg)

    def _on_save(self) -> None:
        if self._busy:
            return
        if not hasattr(self, "_detail_df") or self._detail_df is None:
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存核对底稿", "银行流水核对底稿.xlsx",
            "Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return
        try:
            # 多 sheet 导出统一走原子写 + 公式注入防护（P2-5）
            from core.utils import write_sheets_atomic
            sheets = {}
            if hasattr(self, "_summary_df") and self._summary_df is not None:
                sheets["核对摘要"] = self._summary_df
            sheets["核对明细"] = self._detail_df
            write_sheets_atomic(sheets, save_path)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            QMessageBox.information(self, "保存成功", f"已保存到:\n{save_path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")

    # ── 后台任务公共方法 ──

    def _start_worker(self, operation, on_success, on_error=None, on_finish=None) -> bool:
        """启动后台任务；同一时间只允许一个。"""
        if self._busy:
            return False
        self._busy = True
        self._worker_handled = False
        self._worker_success = on_success
        self._worker_error = on_error
        self._worker_done = on_finish
        self._refresh_actions()

        state: dict = {"done": False, "result": None, "error": None}  # value 混合 bool/None/str

        def operation_with_state():
            # 包一层记录结果，方便没有事件循环时同步取回。
            try:
                value = operation()
            except Exception as exc:
                state["done"] = True
                state["error"] = str(exc)
                raise
            state["done"] = True
            state["result"] = value
            return value

        worker = WorkerThread(operation_with_state)
        self._worker = worker
        worker.succeeded.connect(self._on_worker_succeeded)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

        # 正式界面有事件循环，这里不会等待；脚本/测试直接调用时最多等 20ms，
        # 让很快完成的任务能立刻拿到结果，慢任务仍然在后台继续跑。
        if QThread.currentThread().loopLevel() == 0 and worker.wait(20) and state["done"]:
            self._deliver_worker_result(worker, state)
        return True

    def _on_worker_succeeded(self, result) -> None:
        worker = self.sender()
        if worker is not self._worker or self._worker_handled:
            return
        self._worker_handled = True
        callback = self._worker_success
        if callback is not None:
            try:
                callback(result)
            except Exception as exc:
                QMessageBox.critical(self, "错误", f"处理结果失败:\n{exc}")
        self._finish_worker(worker)

    def _on_worker_failed(self, message: str) -> None:
        worker = self.sender()
        if worker is not self._worker or self._worker_handled:
            return
        self._worker_handled = True
        callback = self._worker_error
        if callback is not None:
            callback(message)
        else:
            QMessageBox.critical(self, "错误", message)
        self._finish_worker(worker)

    def _on_worker_finished(self) -> None:
        """兜底：成功/失败槽都没处理时，至少把界面恢复可操作。"""
        worker = self.sender()
        if worker is self._worker and not self._worker_handled:
            self._finish_worker(worker)

    def _deliver_worker_result(self, worker, state: dict) -> None:
        """没有事件循环时，在主线程手动交付已经完成的结果。"""
        if worker is not self._worker or self._worker_handled:
            return
        self._worker_handled = True
        if state["error"] is not None:
            callback = self._worker_error
            if callback is not None:
                callback(state["error"])
            else:
                QMessageBox.critical(self, "错误", state["error"])
        else:
            callback = self._worker_success
            if callback is not None:
                try:
                    callback(state["result"])
                except Exception as exc:
                    QMessageBox.critical(self, "错误", f"处理结果失败:\n{exc}")
        self._finish_worker(worker)

    def _finish_worker(self, worker) -> None:  # worker 来自 sender()，只需 is 比较，不调用其方法
        """只清理当前任务；回调里若又启动新任务，不能误清掉新任务。"""
        if worker is not self._worker:
            return
        finish = self._worker_done
        self._worker = None
        self._busy = False
        self._worker_handled = False
        self._worker_success = None
        self._worker_error = None
        self._worker_done = None
        self._refresh_actions()
        if finish is not None:
            finish()

    def _refresh_actions(self) -> None:
        """按 busy 状态统一刷新按钮，避免漏恢复。"""
        busy = self._busy
        has_result = getattr(self, "_detail_df", None) is not None
        self.btn_run.setEnabled(not busy)
        self.btn_save.setEnabled(not busy and has_result)
        self.gl_btn.setEnabled(not busy)
        self.bank_btn.setEnabled(not busy)
        self.gl_sheet.setEnabled(not busy)
        self.bank_sheet.setEnabled(not busy)
