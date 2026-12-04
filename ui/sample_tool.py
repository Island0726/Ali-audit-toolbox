"""凭证抽查 — UI 组件（支持文件上传 + MySQL 数据库直连）"""
from __future__ import annotations

import os
import re

import pandas as pd
from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.db_connector import DBConfig, DBConnector
from core.journal_engine import JournalEngine
from core.sample_engine import (
    SampleConfig,
    SubjectFilter,
    build_sample_rule,
    build_subject_filter,
    execute_sampling,
)
from core.sheet_selector import SheetSelector
from core.theme import PRIMARY_BUTTON_STYLE, enable_table_copy
from core.utils import auto_map_columns, find_best_sheet, smart_header_row
from ui._worker_base import WorkerThread

# 数据库预览加载的固定行数上限：无界 SELECT 可能拉爆内存，预览只需要列映射信息
DB_LOAD_LIMIT = 20_000


class SecurePasswordEdit(QLineEdit):
    """密码输入框：密码不可复制、不可查看"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEchoMode(QLineEdit.Password)

    def contextMenuEvent(self, event):
        pass  # 禁用右键菜单（阻止复制）

    def keyPressEvent(self, event):
        # 阻止 Ctrl+C/Cmd+C 复制、Ctrl+A/Cmd+A 全选
        ctrl = event.modifiers() & Qt.ControlModifier
        if ctrl and event.key() in (Qt.Key_C, Qt.Key_A):
            return
        super().keyPressEvent(event)


class SampleTool(QWidget):
    """凭证抽查工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = JournalEngine()
        self._df: pd.DataFrame | None = None
        self._db_worker: WorkerThread | None = None
        self._settings = QSettings("AuditToolbox", "SampleTool")
        self._setup_ui()
        self._load_db_config()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 左右分栏：左侧配置 + 右侧预览 ──
        self._config_widget = QWidget()
        left_inner = QVBoxLayout(self._config_widget)
        left_inner.setContentsMargins(0, 0, 0, 0)
        left_inner.setSpacing(12)

        # ── 1️⃣ 数据源 ──
        file_group = QGroupBox("1️⃣ 数据源")
        file_layout = QVBoxLayout(file_group)

        # 模式切换
        mode_row = QHBoxLayout()
        self.src_mode_group = QButtonGroup()
        self.rb_file = QRadioButton("📁 上传文件")
        self.rb_db = QRadioButton("🗄️ 连接数据库")
        self.src_mode_group.addButton(self.rb_file, 0)
        self.src_mode_group.addButton(self.rb_db, 1)
        self.rb_file.setChecked(True)
        self.src_mode_group.idClicked.connect(self._on_source_mode_changed)
        mode_row.addWidget(self.rb_file)
        mode_row.addWidget(self.rb_db)
        mode_row.addStretch()
        file_layout.addLayout(mode_row)

        # 数据源栈：0=文件, 1=数据库
        self.src_stack = QStackedWidget()

        # 页面 0：文件上传
        file_page = QWidget()
        file_page_layout = QVBoxLayout(file_page)
        file_page_layout.setContentsMargins(0, 0, 0, 0)

        file_row_inner = QHBoxLayout()
        self.file_path = QLineEdit()
        self.file_path.setReadOnly(True)
        self.file_path.setPlaceholderText("选择 Excel/CSV 序时帐...")
        self.btn_file = QPushButton("选择文件")
        self.btn_file.clicked.connect(self._on_load_file)
        self.file_sheet = SheetSelector()
        self.file_sheet.sheet_changed.connect(self._on_sheet_changed)
        self.label_file = QLabel("")
        self.label_file.setStyleSheet("color: gray;")
        file_row_inner.addWidget(self.file_path, 1)
        file_row_inner.addWidget(self.file_sheet, 0)
        file_row_inner.addWidget(self.btn_file)
        file_row_inner.addWidget(self.label_file)
        file_page_layout.addLayout(file_row_inner)
        self.src_stack.addWidget(file_page)

        # 页面 1：数据库连接
        db_page = QWidget()
        db_page_layout = QGridLayout(db_page)
        db_page_layout.setContentsMargins(0, 0, 0, 0)
        db_page_layout.setVerticalSpacing(4)

        self.db_host = QLineEdit("127.0.0.1")
        self.db_port = QLineEdit("3306")
        self.db_port.setFixedWidth(60)
        self.db_user = QLineEdit("root")
        self.db_password = SecurePasswordEdit()
        self.db_save_pwd = QCheckBox("保存密码")
        self.db_save_pwd.setToolTip("密码明文保存在本地配置中")
        # P2-2：勾选时弹出明文存储风险确认（tooltip 需悬停才可见，不够醒目）
        self.db_save_pwd.toggled.connect(self._on_save_pwd_toggled)
        # 「清除已存密码」按钮（应对措施 #6 可选项）：一键删除本地配置里保存的密码
        self.btn_clear_pwd = QPushButton("清除已存密码")
        self.btn_clear_pwd.clicked.connect(self._on_clear_saved_password)
        self.db_database = QLineEdit("")
        self.db_database.setPlaceholderText("输入数据库名后点 [连接]")
        self.db_table = QComboBox()
        self.db_table.setEnabled(False)
        self.db_where = QLineEdit("")
        self.db_where.setPlaceholderText("可选: WHERE 过滤条件（如 date >= '2025-01-01'）")
        # 风险提示（应对措施 #7）：WHERE 条件是「高级用户功能」，会原样拼进 SQL，
        # 仅限内网审计库使用，不做转义是为了保留审计人员自由过滤的灵活性
        self.db_where.setToolTip(
            "高级用户功能：条件会原样拼入 SQL，请仅输入自己能看懂的过滤条件\n"
            "本工具仅建议连接内网审计数据库"
        )
        self.btn_db_test = QPushButton("测试连接")
        self.btn_db_test.clicked.connect(self._on_db_test)
        self.btn_db_test.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.btn_db_load = QPushButton("连接并加载")
        self.btn_db_load.clicked.connect(self._on_db_load)
        self.btn_db_load.setEnabled(False)
        self.btn_db_load.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.label_db_status = QLabel("")
        self.label_db_status.setStyleSheet("color: gray;")

        db_page_layout.addWidget(QLabel("主机:"), 0, 0)
        db_page_layout.addWidget(self.db_host, 0, 1)
        db_page_layout.addWidget(QLabel("端口:"), 0, 2)
        db_page_layout.addWidget(self.db_port, 0, 3)
        db_page_layout.addWidget(QLabel("用户:"), 1, 0)
        db_page_layout.addWidget(self.db_user, 1, 1)
        db_page_layout.addWidget(QLabel("密码:"), 1, 2)
        db_page_layout.addWidget(self.db_password, 1, 3)
        db_page_layout.addWidget(self.db_save_pwd, 1, 4)
        db_page_layout.addWidget(self.btn_clear_pwd, 1, 5)
        db_page_layout.addWidget(QLabel("数据库:"), 2, 0)
        db_page_layout.addWidget(self.db_database, 2, 1)
        db_page_layout.addWidget(self.btn_db_test, 2, 2, 1, -1)
        db_page_layout.addWidget(QLabel("表名:"), 3, 0)
        db_page_layout.addWidget(self.db_table, 3, 1, 1, 3)
        db_page_layout.addWidget(QLabel("过滤:"), 4, 0)
        db_page_layout.addWidget(self.db_where, 4, 1, 1, 3)
        db_page_layout.addWidget(self.btn_db_load, 5, 0, 1, -1)
        db_page_layout.addWidget(self.label_db_status, 6, 0, 1, -1)
        self.src_stack.addWidget(db_page)

        file_layout.addWidget(self.src_stack)
        self._sheet_selector = self.file_sheet

        self.column_form = QFormLayout()
        self.mappers: dict[str, QComboBox] = {}
        for field in ["日期列", "凭证号列", "科目代码列", "科目名称列",
                       "一级科目列",
                       "摘要列", "借方金额列", "贷方金额列"]:
            combo = QComboBox()
            combo.addItem("(未选择)")
            self.mappers[field] = combo
            self.column_form.addRow(field + ":", combo)
        file_layout.addLayout(self.column_form)

        left_inner.addWidget(file_group)

        # ── 2️⃣ 科目过滤 ──
        subj_group = QGroupBox("2️⃣ 科目过滤")
        subj_layout = QVBoxLayout(subj_group)

        # 模式选择
        mode_row = QHBoxLayout()
        self.subj_mode_group = QButtonGroup()
        for mode_id, label in [("all", "全科目"),
                                  ("specific", "指定代码/名称"),
                                  ("toplevel", "一级科目"),
                                  ("fuzzy", "模糊匹配")]:
            rb = QRadioButton(label)
            self.subj_mode_group.addButton(rb, ["all", "specific", "toplevel", "fuzzy"].index(mode_id))
            mode_row.addWidget(rb)
        self.subj_mode_group.button(0).setChecked(True)
        self.subj_mode_group.idClicked.connect(self._on_subj_mode_changed)
        mode_row.addStretch()
        subj_layout.addLayout(mode_row)

        # 输入框
        self.subj_input = QLineEdit()
        self.subj_input.setPlaceholderText(
            "示例: 1002, 6601, 银行存款（多个用逗号或空格分隔）"
        )
        self.subj_input.textChanged.connect(self._on_subj_input_changed)
        subj_layout.addWidget(self.subj_input)
        # 默认全科目（第 0 个单选），隐藏输入框
        self.subj_input.setVisible(False)

        # 防抖计时器（300ms 后触发过滤预览）
        self._subj_debounce = QTimer()
        self._subj_debounce.setSingleShot(True)
        self._subj_debounce.setInterval(300)
        self._subj_debounce.timeout.connect(self._update_subj_preview)

        self.label_subj_preview = QLabel("")
        self.label_subj_preview.setStyleSheet("color: gray;")
        subj_layout.addWidget(self.label_subj_preview)

        left_inner.addWidget(subj_group)

        # ── 3️⃣ 抽样规则 ──
        rule_group = QGroupBox("3️⃣ 抽样规则")
        rule_layout = QVBoxLayout(rule_group)

        rule_mode_row = QHBoxLayout()
        self.rule_mode_group = QButtonGroup()
        for mode_id, label in [("amount", "按金额"),
                                  ("date", "按日期"),
                                  ("ratio", "按比例"),
                                  ("extreme", "两端抽样"),
                                  ("full", "全量"),
                                  ("cutoff", "截止测试"),
                                  ("stratified", "分层抽样")]:
            rb = QRadioButton(label)
            self.rule_mode_group.addButton(
                rb, ["amount", "date", "ratio", "extreme", "full", "cutoff", "stratified"].index(mode_id))
            rule_mode_row.addWidget(rb)
        self.rule_mode_group.button(0).setChecked(True)
        rule_mode_row.addStretch()
        rule_layout.addLayout(rule_mode_row)

        # 参数面板（用 stacked widget 切换不同规则的参数）
        self.rule_params_stack = QStackedWidget()

        # 按金额 (idx 0)
        amount_widget = QWidget()
        amount_layout = QFormLayout(amount_widget)
        self.amount_big = QLineEdit("50000")
        self.amount_small = QLineEdit("10")
        amount_layout.addRow("大额阈值 (≥):", self.amount_big)
        amount_layout.addRow("小额随机比例 (%):", self.amount_small)
        self.rule_params_stack.addWidget(amount_widget)

        # 按日期 (idx 1) — 凭证检查用，每月均匀抽 N 笔
        date_widget = QWidget()
        date_layout = QFormLayout(date_widget)
        self.date_per_month = QLineEdit("5")
        date_layout.addRow("每月抽样笔数:", self.date_per_month)
        self.rule_params_stack.addWidget(date_widget)

        # 按比例 (idx 2)
        ratio_widget = QWidget()
        ratio_layout = QFormLayout(ratio_widget)
        self.ratio_pct = QLineEdit("5")
        self.ratio_min = QLineEdit("1")
        ratio_layout.addRow("抽样比例 (%):", self.ratio_pct)
        ratio_layout.addRow("最少笔数:", self.ratio_min)
        self.rule_params_stack.addWidget(ratio_widget)

        # 两端抽样 (idx 3)
        extreme_widget = QWidget()
        extreme_layout = QFormLayout(extreme_widget)
        self.extreme_top = QLineEdit("10")
        self.extreme_bottom = QLineEdit("5")
        self.extreme_fill_pct = QLineEdit("10")
        self.extreme_fill_cnt = QLineEdit("20")
        self.extreme_fill_mode = QButtonGroup()
        self.rb_fill_ratio = QRadioButton("按比例 %")
        self.rb_fill_count = QRadioButton("按指定笔数")
        self.extreme_fill_mode.addButton(self.rb_fill_ratio, 0)
        self.extreme_fill_mode.addButton(self.rb_fill_count, 1)
        self.rb_fill_ratio.setChecked(True)
        fill_row = QHBoxLayout()
        fill_row.addWidget(self.rb_fill_ratio)
        fill_row.addWidget(self.extreme_fill_pct)
        fill_row.addWidget(self.rb_fill_count)
        fill_row.addWidget(self.extreme_fill_cnt)
        fill_row.addStretch()
        extreme_layout.addRow("最大N笔:", self.extreme_top)
        extreme_layout.addRow("最小N笔:", self.extreme_bottom)
        extreme_layout.addRow("剩余:", fill_row)
        self.extreme_value_group = QButtonGroup()
        self.rb_ext_abs = QRadioButton("按净额绝对值")
        self.rb_ext_signed = QRadioButton("正负分开取（正数最大N笔 + 负数最小N笔，不足全取）")
        self.extreme_value_group.addButton(self.rb_ext_abs, 0)
        self.extreme_value_group.addButton(self.rb_ext_signed, 1)
        self.rb_ext_abs.setChecked(True)
        value_row = QHBoxLayout()
        value_row.addWidget(self.rb_ext_abs)
        value_row.addWidget(self.rb_ext_signed)
        value_row.addStretch()
        extreme_layout.addRow("排序口径:", value_row)
        self.rule_params_stack.addWidget(extreme_widget)

        # 全量 (idx 4)
        full_widget = QWidget()
        self.rule_params_stack.addWidget(full_widget)

        # 截止测试 (idx 5) — 日期段 + 金额下限
        cutoff_widget = QWidget()
        cutoff_layout = QFormLayout(cutoff_widget)
        self.cutoff_start = QLineEdit("")
        self.cutoff_start.setPlaceholderText("YYYY-MM-DD，如 2025-12-26")
        self.cutoff_end = QLineEdit("")
        self.cutoff_end.setPlaceholderText("YYYY-MM-DD，如 2025-12-31")
        self.cutoff_amount = QLineEdit("")
        self.cutoff_amount.setPlaceholderText("如 100000，留空表示不限")
        cutoff_layout.addRow("开始日期:", self.cutoff_start)
        cutoff_layout.addRow("结束日期:", self.cutoff_end)
        cutoff_layout.addRow("金额大于:", self.cutoff_amount)
        cutoff_hint = QLabel("用于截止测试：筛选日期段内金额较大的交易，全部列出")
        cutoff_hint.setStyleSheet("color: #888;")
        cutoff_layout.addRow(cutoff_hint)
        self.rule_params_stack.addWidget(cutoff_widget)

        # 分层抽样 (idx 6) — 5 个金额层级，每层起止金额 + 抽样数量
        strat_widget = QWidget()
        strat_v = QVBoxLayout(strat_widget)
        strat_grid = QGridLayout()
        for j, h in enumerate(["层级", "起 (≥)", "止 (≤)", "抽样数量"]):
            strat_grid.addWidget(QLabel(h), 0, j)
        self.strat_starts: list[QLineEdit] = []
        self.strat_ends: list[QLineEdit] = []
        self.strat_counts: list[QLineEdit] = []
        for i in range(5):
            strat_grid.addWidget(QLabel(f"第{i + 1}层"), i + 1, 0)
            w_start, w_end, w_count = QLineEdit(), QLineEdit(), QLineEdit()
            w_start.setPlaceholderText("金额下限，如 1000")
            w_end.setPlaceholderText("金额上限，如 5000")
            w_count.setPlaceholderText("笔数，如 10")
            self.strat_starts.append(w_start)
            self.strat_ends.append(w_end)
            self.strat_counts.append(w_count)
            strat_grid.addWidget(w_start, i + 1, 1)
            strat_grid.addWidget(w_end, i + 1, 2)
            strat_grid.addWidget(w_count, i + 1, 3)
        strat_v.addLayout(strat_grid)
        self.strat_pick_group = QButtonGroup()
        self.rb_strat_random = QRadioButton("每层随机抽取（每次运行结果不同）")
        self.rb_strat_topn = QRadioButton("每层按金额从大到小取前 N 笔")
        self.strat_pick_group.addButton(self.rb_strat_random, 0)
        self.strat_pick_group.addButton(self.rb_strat_topn, 1)
        self.rb_strat_random.setChecked(True)
        strat_v.addWidget(self.rb_strat_random)
        strat_v.addWidget(self.rb_strat_topn)
        strat_hint = QLabel("金额按净额绝对值匹配（区间含起止）；起止留空的层跳过；层外凭证不抽")
        strat_hint.setStyleSheet("color: #888;")
        strat_v.addWidget(strat_hint)
        self.rule_params_stack.addWidget(strat_widget)

        self.rule_mode_group.idClicked.connect(self.rule_params_stack.setCurrentIndex)
        rule_layout.addWidget(self.rule_params_stack)
        left_inner.addWidget(rule_group)

        # ── 操作按钮 ──
        btn_row = QHBoxLayout()
        self.btn_run = QPushButton("🔍 执行抽样")
        self.btn_run.setMinimumHeight(36)
        self.btn_run.clicked.connect(self._on_run)
        self.btn_run.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.btn_save = QPushButton("💾 保存底稿")
        self.btn_save.setMinimumHeight(36)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_run)
        btn_row.addWidget(self.btn_save)
        btn_row.addStretch()
        left_inner.addLayout(btn_row)

        # ── 摘要 ──
        self.summary_view = QTextEdit()
        self.summary_view.setReadOnly(True)
        self.summary_view.setMaximumHeight(80)
        left_inner.addWidget(self.summary_view)

        # ── 预览（右侧面板） ──
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("抽查结果预览（前 50 行）:"))
        self.preview_table = QTableWidget()
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        enable_table_copy(self.preview_table)  # 支持选中复制（Ctrl+C / 右键）
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setWordWrap(True)
        self.preview_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        right_layout.addWidget(self.preview_table, 1)

        # ── 左右分栏 ──
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._config_widget)
        splitter.addWidget(right_panel)
        splitter.setSizes([400, 600])  # 初始宽度：左侧400px，右侧600px
        layout.addWidget(splitter, 1)

    # ── 文件加载 ──

    def _on_source_mode_changed(self, idx: int) -> None:
        """切换数据源：文件/数据库"""
        self.src_stack.setCurrentIndex(idx)

    def _load_db_config(self) -> None:
        """从 QSettings 恢复上次的数据库连接信息"""
        s = self._settings
        self.db_host.setText(str(s.value("db_host", "127.0.0.1")))
        self.db_port.setText(str(s.value("db_port", "3306")))
        self.db_user.setText(str(s.value("db_user", "root")))
        self.db_database.setText(str(s.value("db_database", "")))
        self.db_where.setText(str(s.value("db_where", "")))
        # 密码：仅当用户选择保存时才恢复
        save_pwd = str(s.value("db_save_pwd", "false"))
        # 恢复上次的勾选状态时不能触发确认弹窗（那是启动加载，不是用户主动勾选）
        self.db_save_pwd.blockSignals(True)
        self.db_save_pwd.setChecked(save_pwd == "true")
        self.db_save_pwd.blockSignals(False)
        if save_pwd == "true":
            self.db_password.setText(str(s.value("db_password", "")))

    def _save_db_config(self) -> None:
        """保存当前数据库连接信息到 QSettings"""
        s = self._settings
        s.setValue("db_host", self.db_host.text().strip())
        s.setValue("db_port", self.db_port.text().strip())
        s.setValue("db_user", self.db_user.text().strip())
        s.setValue("db_database", self.db_database.text().strip())
        s.setValue("db_where", self.db_where.text().strip())
        s.setValue("db_table", self.db_table.currentText())
        # 密码：仅在用户勾选「保存密码」时持久化
        if self.db_save_pwd.isChecked():
            s.setValue("db_password", self.db_password.text())
            s.setValue("db_save_pwd", "true")
        else:
            s.remove("db_password")
            s.setValue("db_save_pwd", "false")
        # 注意：上面 5 个非敏感字段已在前半段保存过，这里不再重复写一遍
        # （修复应对措施 #15：原代码在此处重复保存，属于死代码，已删除）

    def _on_clear_saved_password(self) -> None:
        """清除本地已保存的数据库密码（应对措施 #6 可选功能）"""
        # 从本地配置中删除密码，同时取消「保存密码」勾选并清空输入框，
        # 保证界面状态和本地配置保持一致，不会下次又被误存回去
        self._settings.remove("db_password")
        self.db_save_pwd.setChecked(False)
        self.db_password.clear()
        self.status_message.emit("已清除本地保存的数据库密码")

    def _on_save_pwd_toggled(self, checked: bool) -> None:
        """勾选「保存密码」时弹出明文存储风险确认（P2-2）。

        密码会以明文写进 QSettings（macOS 是 plist 文件，其他用户可读），
        光放在 tooltip 里不够醒目，所以勾选时明确让用户确认一次。
        """
        if not checked:
            return  # 取消勾选不需要确认
        ret = QMessageBox.warning(
            self, "明文存储风险",
            "密码将以明文保存在本机配置文件中（macOS 为 plist，其他用户可读）。\n\n"
            "建议仅在私人电脑上使用，或每次手动输入密码。\n\n确定要保存密码吗？",
            QMessageBox.Ok | QMessageBox.Cancel,
        )
        if ret != QMessageBox.Ok:
            # 用户取消：撤销勾选，且不再触发本槽（避免递归弹窗）
            self.db_save_pwd.blockSignals(True)
            self.db_save_pwd.setChecked(False)
            self.db_save_pwd.blockSignals(False)

    def _on_db_test(self) -> None:
        """测试数据库连接"""
        cfg = DBConfig(
            host=self.db_host.text().strip(),
            port=int(self.db_port.text() or 3306),
            user=self.db_user.text().strip(),
            password=self.db_password.text(),
            database=self.db_database.text().strip(),
        )
        self._db_conn = DBConnector(cfg)
        if self._db_conn.test():
            self._save_db_config()  # 连接成功 → 保存配置
            self.label_db_status.setText("✅ 连接成功！正在加载表列表...")
            tables = self._db_conn.list_tables()
            self.db_table.clear()
            self.db_table.addItems(tables)
            # 恢复上次选择的表
            last_table = str(self._settings.value("db_table", ""))
            if last_table and last_table in tables:
                self.db_table.setCurrentText(last_table)
            self.db_table.setEnabled(True)
            self.btn_db_load.setEnabled(True)
            self.label_db_status.setText(f"✅ 连接成功，{len(tables)} 张表可用")
            self.status_message.emit("数据库连接成功")
        else:
            self.label_db_status.setText("❌ 连接失败，请检查参数")
            self.btn_db_load.setEnabled(False)

    def _on_db_load(self) -> None:
        """后台加载数据库预览，只查询用户已经映射的列。"""
        if not hasattr(self, "_db_conn"):
            QMessageBox.warning(self, "提示", "请先测试连接")
            return
        if self._db_worker is not None:
            self.label_db_status.setText("数据库预览正在加载，请稍候...")
            return
        table = self.db_table.currentText()
        if not table:
            QMessageBox.warning(self, "提示", "请选择表名")
            return
        # 表名安全校验（应对措施 #7）：表名会直接拼进 SQL 的反引号里，
        # 禁止出现反引号、分号、SQL 注释符等可能「跳出」反引号、破坏 SQL 结构的字符。
        # 中文表名在 MySQL 里是合法的，所以只拦危险字符，不限制中英文。
        if re.search(r"[`;]|--|/\*|\*/", table):
            QMessageBox.warning(self, "提示", "表名包含不允许的字符（` ; -- /*），请重新选择")
            return

        # 只选择已映射的列；一个都没选时保留原行为，读取全部列供用户映射
        selected_columns = list(dict.fromkeys(
            combo.currentText()
            for combo in self.mappers.values()
            if combo.currentText() and combo.currentText() != "(未选择)"
        ))
        if selected_columns:
            # 列名来自下拉框；反引号翻倍可避免特殊列名破坏 SQL 结构
            projection = ", ".join(
                f"`{column.replace('`', '``')}`" for column in selected_columns
            )
        else:
            projection = "*"
        where = self.db_where.text().strip()
        # 说明（应对措施 #7）：表名已做危险字符校验；WHERE 条件原样透传，
        # 保留审计人员自由写过滤条件的灵活性（界面已有「高级用户功能」提示）
        sql = f"SELECT {projection} FROM `{table}`"
        if where:
            sql += f" WHERE {where}"
        sql += f" LIMIT {DB_LOAD_LIMIT}"

        # 主线程先捕获查询参数，后台线程只执行查询，不接触任何控件
        db_conn = self._db_conn
        database = self.db_database.text().strip()
        self.label_db_status.setText(
            f"⏳ 正在加载数据库预览（最多 {DB_LOAD_LIMIT:,} 行），可能耗时，请稍候..."
        )
        self.label_file.setText(
            f"正在加载数据库预览（现上限 {DB_LOAD_LIMIT:,} 行，原上限 100,000 行）"
        )
        self.btn_db_load.setEnabled(False)
        self.btn_db_test.setEnabled(False)
        worker = WorkerThread(lambda: (db_conn.query(sql), database, table))
        worker.succeeded.connect(self._on_db_load_done)
        worker.failed.connect(self._on_db_load_failed)
        worker.finished.connect(worker.deleteLater)
        self._db_worker = worker
        worker.start()
        # 快速查询最多等 20ms；慢查询立即交回界面线程，避免长时间假死
        worker.wait(20)

    def _on_db_load_done(self, payload) -> None:
        """在主线程接收查询结果并刷新控件。"""
        self._db_worker = None
        self.btn_db_test.setEnabled(True)
        self.btn_db_load.setEnabled(True)
        df, database, table = payload
        try:
            if df.empty:
                self.label_db_status.setText("查询结果为空")
                QMessageBox.warning(self, "提示", "查询结果为空")
                return
            self._df = df
            self.file_path.setText(f"{database}.{table}")
            self.label_file.setText(
                f"已加载 {len(df)} 行（现上限 {DB_LOAD_LIMIT:,} 行，原上限 100,000 行）"
            )

            self._populate_column_combos(df)
            self._auto_map_columns(df)
            self._update_subj_preview()
            self.label_db_status.setText(f"✅ 数据库预览已加载 {len(df)} 行")
            self.status_message.emit(f"数据库预览: {len(df)} 行")
        except Exception as e:
            self.label_db_status.setText("❌ 加载结果处理失败")
            QMessageBox.critical(self, "错误", f"加载失败:\n{e}")

    def _on_db_load_failed(self, message: str) -> None:
        """在主线程报告后台查询错误。"""
        self._db_worker = None
        self.btn_db_test.setEnabled(True)
        self.btn_db_load.setEnabled(True)
        self.label_db_status.setText("❌ 数据库加载失败")
        QMessageBox.critical(self, "错误", f"加载失败:\n{message}")

    def _populate_column_combos(self, df: pd.DataFrame) -> None:
        cols = list(df.columns)
        for combo in self.mappers.values():
            combo.clear()
            combo.addItem("(未选择)")
            combo.addItems(cols)

    def _on_load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择序时帐", "",
            "Excel 文件 (*.xlsx *.xls *.xlsm *.csv)"
        )
        if not path:
            return
        # 初始化 sheet 选择：xlsx 优先按工作表名关键词（序时账/TBD）选 sheet
        if not path.lower().endswith('.csv'):
            preferred = find_best_sheet(path, name_keywords=["序时账", "TBD"])
        else:
            preferred = None
        self.file_sheet.set_file(path, preferred_sheet=preferred)
        self._load_with_sheet(path, sheet=self.file_sheet.current_sheet() or None)

    def _on_sheet_changed(self, sheet_name: str) -> None:
        if self.file_path.text() and sheet_name:
            self._load_with_sheet(self.file_path.text(), sheet=sheet_name)

    def _load_with_sheet(self, path: str, sheet: str | None) -> None:
        self.load_file(path, sheet=sheet)

    def load_file(self, path: str, sheet: str | None = None) -> None:
        """加载序时帐文件"""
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

        self._populate_column_combos(df)
        self._auto_map_columns(df)
        self._update_subj_preview()
        self.status_message.emit(f"已加载: {os.path.basename(path)}")

    def handle_dropped_file(self, path: str) -> None:
        """拖放文件"""
        if os.path.isdir(path):
            QMessageBox.information(self, "提示", "请拖入 Excel/CSV 文件")
            return
        if not path.lower().endswith(('.xlsx', '.xls', '.xlsm', '.csv')):
            QMessageBox.information(self, "提示", "仅支持 Excel/CSV 文件")
            return
        self.load_file(path)

    def _auto_map_columns(self, df: pd.DataFrame) -> None:
        """按统一关键字索引表自动映射列（关键字精确度优先，表在 core/utils.py）

        比旧版「列顺序优先」更稳：像「科目代码」列不会再被笼统关键词
        「科目」错误地映射到科目名称列上。
        """
        auto = auto_map_columns(df.columns, fields=[
            "日期", "凭证号", "科目代码", "科目名称",
            "一级科目", "摘要", "借方金额", "贷方金额",
        ])
        col_list = list(df.columns)
        for field, col in auto.items():
            # 下拉框第 0 项是「(未选择)」，真实列从下标 1 开始，所以 +1
            self.mappers[f"{field}列"].setCurrentIndex(col_list.index(col) + 1)

    def _on_subj_input_changed(self) -> None:
        """打字时启动防抖计时器，避免每按键都查询"""
        self._subj_debounce.start()

    def _on_subj_mode_changed(self, idx: int) -> None:
        """科目过滤模式切换：全科目时隐藏输入框"""
        is_all = (idx == 0)  # 全科目在第 0 个
        self.subj_input.setVisible(not is_all)
        self.label_subj_preview.setVisible(not is_all)
        # 立即更新预览
        self._update_subj_preview()

    def _update_subj_preview(self) -> None:
        if self._df is None:
            return
        mode_id = self.subj_mode_group.checkedId()
        mode_map = {0: "all", 1: "specific", 2: "toplevel", 3: "fuzzy"}
        mode = mode_map[mode_id]
        if mode == "all":
            self.label_subj_preview.setText("全科目，不进行科目过滤")
            return
        try:
            f = build_subject_filter(mode, self.subj_input.text())
            code_col = self.mappers["科目代码列"].currentText()
            name_col = self.mappers["科目名称列"].currentText()
            if code_col == "(未选择)" or not code_col:
                self.label_subj_preview.setText("请先配置科目代码列")
                return
            name_col = name_col if name_col != "(未选择)" else code_col
            lv1 = self.mappers["一级科目列"].currentText()
            lv1 = "" if lv1 in ("", "(未选择)") else lv1
            mask = f.apply(self._df, code_col, name_col, level1_col=lv1)
            n = mask.sum()
            self.label_subj_preview.setText(f"命中 {n} 行（{len(self._df) - n} 行被排除）")
        except Exception as e:
            self.label_subj_preview.setText(f"过滤预览出错: {e}")

    # ── 执行抽样 ──

    def _on_run(self) -> None:
        if self._df is None:
            QMessageBox.warning(self, "提示", "请先加载序时帐文件")
            return

        cols = {k: v.currentText() for k, v in self.mappers.items()}
        if any(c == "(未选择)" for c in cols.values()):
            QMessageBox.warning(self, "提示", "请完成所有列映射")
            return

        # 构建科目过滤
        mode_id = self.subj_mode_group.checkedId()
        mode_map = {0: "all", 1: "specific", 2: "toplevel", 3: "fuzzy"}
        mode = mode_map[mode_id]
        if mode == "all":
            subj_filter = SubjectFilter(mode="all")
        else:
            subj_filter = build_subject_filter(mode, self.subj_input.text())

        # 构建抽样规则
        rule_mode_id = self.rule_mode_group.checkedId()
        rule_mode_map = {0: "amount", 1: "date", 2: "ratio",
                          3: "extreme", 4: "full", 5: "cutoff", 6: "stratified"}
        rule_mode = rule_mode_map[rule_mode_id]

        try:
            params: dict[str, object] = {}
            if rule_mode == "amount":
                params = {
                    "big_threshold": float(self.amount_big.text() or 0),
                    "small_ratio": float(self.amount_small.text() or 0) / 100.0,
                }
            elif rule_mode == "date":
                params = {"per_month_count": int(self.date_per_month.text() or 0)}
            elif rule_mode == "cutoff":
                params = {
                    "start_date": self.cutoff_start.text().strip(),
                    "end_date": self.cutoff_end.text().strip(),
                    "min_amount": float(self.cutoff_amount.text() or 0),
                }
            elif rule_mode == "ratio":
                params = {
                    "percentage": float(self.ratio_pct.text() or 0) / 100.0,
                    "min_count": int(self.ratio_min.text() or 1),
                }
            elif rule_mode == "extreme":
                fill_mode = "ratio" if self.rb_fill_ratio.isChecked() else "count"
                fill_val = (
                    float(self.extreme_fill_pct.text() or 0) / 100.0
                    if fill_mode == "ratio"
                    else int(self.extreme_fill_cnt.text() or 0)
                )
                params = {
                    "top_n": int(self.extreme_top.text() or 10),
                    "bottom_n": int(self.extreme_bottom.text() or 5),
                    "fill_mode": fill_mode,
                    "fill_value": fill_val,
                    "value_mode": "signed" if self.rb_ext_signed.isChecked() else "abs",
                }
            elif rule_mode == "stratified":
                tiers = []
                for i in range(5):
                    tiers.append({
                        "start": self.strat_starts[i].text().strip(),
                        "end": self.strat_ends[i].text().strip(),
                        "count": self.strat_counts[i].text().strip(),
                    })
                params = {
                    "tiers": tiers,
                    "pick_mode": "top_n" if self.rb_strat_topn.isChecked() else "random",
                }
            else:
                params = {}
            sample_rule = build_sample_rule(rule_mode, params)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"抽样参数错误: {e}")
            return

        level1 = cols.get("一级科目列", "")
        config = SampleConfig(
            subject_filter=subj_filter,
            sample_rule=sample_rule,
            date_col=cols["日期列"],
            voucher_col=cols["凭证号列"],
            summary_col=cols["摘要列"],
            account_code_col=cols["科目代码列"],
            account_name_col=cols["科目名称列"],
            level1_col=level1 if level1 != "(未选择)" else "",
            debit_col=cols["借方金额列"],
            credit_col=cols["贷方金额列"],
            abstract_col=cols["摘要列"],
        )

        try:
            result = execute_sampling(self._df, config, self._engine)
            self._result_df = result
            self._populate_preview(result)
            self.btn_save.setEnabled(True)

            lv1_run = cols.get("一级科目列", "")
            lv1_run = "" if lv1_run in ("", "(未选择)") else lv1_run
            summary = (
                f"科目过滤后: {len(self._df[subj_filter.apply(self._df, cols['科目代码列'], cols['科目名称列'], level1_col=lv1_run)])} 行\n"
                f"抽样规则: {rule_mode}\n"
                f"抽查结果: {len(result)} 行"
            )
            self.summary_view.setText(summary)
            self.status_message.emit(f"抽样完成: {len(result)} 行")

        except Exception as e:
            QMessageBox.critical(self, "抽样失败", str(e))
            import traceback
            traceback.print_exc()

    def _populate_preview(self, df: pd.DataFrame) -> None:
        from core.theme import populate_table
        populate_table(self.preview_table, df, max_rows=50, amount_col="金额")

    def _on_save(self) -> None:
        if not hasattr(self, "_result_df") or self._result_df is None:
            return
        save_path, _ = QFileDialog.getSaveFileName(
            self, "保存抽查底稿", "凭证抽查底稿.xlsx",
            "Excel 文件 (*.xlsx)"
        )
        if not save_path:
            return
        try:
            df = self._result_df
            # 按日期排序
            if "日期" in df.columns:
                df["_sort_dt_"] = pd.to_datetime(df["日期"], errors="coerce")
                df = df.sort_values("_sort_dt_").drop(columns=["_sort_dt_"])
            if "一级科目" in df.columns:
                # 按一级科目分 sheet 保存
                # 注意：sheet 名截断到 31 字符后可能重名（如两个一级科目前 31 字相同），
                # openpyxl 会静默覆盖同名 sheet 导致抽样数据丢失，必须去重
                from core.utils import unique_sheet_name, write_sheets_atomic
                # 「汇总」这个名字先预留，避免某个一级科目恰好也叫「汇总」被覆盖
                used_names: set[str] = {"汇总"}
                sheets = {}
                for name, group in df.groupby("一级科目"):
                    sheets[unique_sheet_name(str(name), used_names)] = group
                sheets["汇总"] = df  # 最后加一个汇总 sheet
                write_sheets_atomic(sheets, save_path)  # 原子写 + 公式注入防护
            else:
                df.to_excel(save_path, index=False)
            self.status_message.emit(f"已保存到: {os.path.basename(save_path)}")
            sheet_count = len(df["一级科目"].unique()) if "一级科目" in df.columns else 1
            QMessageBox.information(
                self, "保存成功",
                f"已保存 {len(df)} 行到 {sheet_count} 个 sheet:\n{save_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败:\n{e}")
