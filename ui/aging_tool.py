"""账龄分析界面：复用文件读取和映射；金额计算留在core，后台计算与导出。"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QDate, QEvent, QStandardPaths, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.aging_engine import KEYWORDS, AgingEngine
from core.aging_export import export_result
from core.aging_types import (
    AgingConfig,
    AgingInterval,
    ColumnMapping,
    SampleConfig,
    preset_intervals,
)
from core.sheet_selector import SheetSelector
from core.theme import PRIMARY_BUTTON_STYLE, enable_table_copy
from core.utils import auto_map_columns, find_best_sheet, read_table_file, smart_header_row

LABELS = {
    "date": "凭证日期 *", "debit": "借方金额 *", "credit": "贷方金额 *",
    "account": "科目代码/科目 *", "account_name": "科目名称", "counterparty": "往来单位 *",
    "company": "公司", "currency": "币种", "voucher": "凭证号", "abstract": "摘要",
    "row_type": "行类型（期初/发生）", "origin_date": "期初原始日期", "related": "关联方标记",
}
RESULT_TABLES = {"明细": "detail", "汇总": "summary", "未结明细": "outstanding", "勾稽": "reconciliation",
                 "坏账测算": "bad_debt", "函证选样": "samples", "选样覆盖": "coverage"}


class AgingWorker(QThread):
    """只执行纯计算/文件写入；结果在主线程finished之后展示。"""

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation
        self.value = None
        self.error = ""

    def run(self):
        try:
            self.value = self.operation()
        except Exception as exc:
            self.error = str(exc)


class AgingTool(QWidget):
    """在现有工具箱中作为独立入口使用。"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._df: pd.DataFrame | None = None
        self._result = None
        self._worker: AgingWorker | None = None
        self._busy = False
        self._revision = 0
        self._source_row_start = 2
        self._setup_ui()

    def _setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        title = QLabel("往来款账龄分析")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        outer.addWidget(title)
        note = QLabel("按公司、科目、往来单位、币种分别计算。请提供完整历史，或期初余额+期间发生；单年度流水不足以确定以前年度账龄。")
        note.setWordWrap(True)
        outer.addWidget(note)
        self.config_tabs = QTabWidget()
        outer.addWidget(self.config_tabs)
        self._build_source()
        self._build_options()
        self._build_intervals()
        self._build_sampling()
        actions = QHBoxLayout()
        self.btn_run = QPushButton("生成账龄及审计辅助表")
        self.btn_run.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.btn_run.clicked.connect(self._on_run)
        self.btn_export = QPushButton("导出完整 Excel 底稿")
        self.btn_export.clicked.connect(self._on_export)
        self.btn_export.setEnabled(False)
        self.progress_label = QLabel("请加载数据并核对字段")
        self.progress_label.setWordWrap(True)
        actions.addWidget(self.btn_run)
        actions.addWidget(self.btn_export)
        outer.addLayout(actions)
        outer.addWidget(self.progress_label)
        self.result_tabs = QTabWidget()
        self.tables = {}
        for name in RESULT_TABLES:
            table = QTableWidget()
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.setSelectionMode(QAbstractItemView.ExtendedSelection)
            enable_table_copy(table)
            self.tables[name] = table
            self.result_tabs.addTab(table, name)
        outer.addWidget(self.result_tabs, 1)
        self.setAcceptDrops(True)
        self._apply_preset("通用")

    def _build_source(self):
        page, layout = QWidget(), QVBoxLayout()
        page.setLayout(layout)
        row = QHBoxLayout()
        self.file_path = QLineEdit()
        self.file_path.setReadOnly(True)
        self.file_path.setPlaceholderText("拖入Excel明细账，或点击选择文件")
        choose = QPushButton("选择 Excel")
        choose.clicked.connect(self._choose_file)
        row.addWidget(self.file_path, 1)
        row.addWidget(choose)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.sheet = SheetSelector()
        self.sheet.sheet_changed.connect(lambda _: self._load_sheet())
        self.header_row = QSpinBox()
        self.header_row.setRange(1, 10000)
        reload_button = QPushButton("按此表头重新读取")
        reload_button.clicked.connect(lambda: self._load_sheet(auto_header=False))
        row.addWidget(self.sheet)
        row.addWidget(QLabel("表头所在行："))
        row.addWidget(self.header_row)
        row.addWidget(reload_button)
        layout.addLayout(row)
        self.label_summary = QLabel("")
        layout.addWidget(self.label_summary)
        grid = QGridLayout()
        self.mapping_widgets = {}
        for i, (key, label) in enumerate(LABELS.items()):
            combo = QComboBox()
            combo.addItem("（不使用）", "")
            combo.currentIndexChanged.connect(self._invalidate_result)
            self.mapping_widgets[key] = combo
            grid.addWidget(QLabel(label), i//3, (i % 3)*2)
            grid.addWidget(combo, i//3, (i % 3)*2+1)
        layout.addLayout(grid)
        self.config_tabs.addTab(page, "数据与列映射")

    def _build_options(self):
        page, form = QWidget(), QFormLayout()
        page.setLayout(form)
        self.cutoff = QDateEdit()
        self.cutoff.setCalendarPopup(True)
        self.cutoff.setDisplayFormat("yyyy-MM-dd")
        self.cutoff.setDate(QDate.currentDate())
        self.cutoff.dateChanged.connect(self._invalidate_result)
        self.method = QComboBox()
        self.method.addItem("FIFO：按未结批次分档", "fifo")
        self.method.addItem("最早发生日：简化估算，可能高估账龄", "earliest")
        self.scope = QComboBox()
        self.scope.addItem("完整历史发生（不含重复期初）", "full")
        self.scope.addItem("期初余额 + 期间发生", "opening")
        self.direction = QComboBox()
        for text, value in [("按科目自动判断", "auto"), ("所选科目正常方向为借方", "debit"), ("所选科目正常方向为贷方", "credit")]:
            self.direction.addItem(text, value)
        for combo in (self.method, self.scope, self.direction):
            combo.currentIndexChanged.connect(self._invalidate_result)
        self.account_keywords = QLineEdit()
        self.account_keywords.setPlaceholderText("科目代码或名称，逗号分隔；空白表示全部")
        self.account_keywords.textChanged.connect(self._invalidate_result)
        form.addRow("截止日期", self.cutoff)
        form.addRow("算法", self.method)
        form.addRow("数据口径", self.scope)
        form.addRow("正常方向", self.direction)
        form.addRow("科目筛选", self.account_keywords)
        note = QLabel("应收类以借方增加，应付类以贷方增加。反向余额以负数分档并单独标注；期初没有原始日期时列入“账龄未知”。")
        note.setWordWrap(True)
        form.addRow(note)
        self.config_tabs.addTab(page, "计算参数")

    def _build_intervals(self):
        page, layout = QWidget(), QVBoxLayout()
        page.setLayout(layout)
        row = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(["通用", "短账龄", "长账龄"])
        self.preset_combo.currentTextChanged.connect(self._apply_preset)
        row.addWidget(QLabel("区间预设"))
        row.addWidget(self.preset_combo)
        for title, slot in [("添加末档", self._on_interval_add), ("删除选中档", self._on_interval_delete),
                            ("保存预设", self._save_default_preset), ("载入预设", self._load_default_preset)]:
            button = QPushButton(title)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        self.intervals_table = QTableWidget(0, 4)
        self.intervals_table.setHorizontalHeaderLabels(["区间名称", "起始天数（含）", "截止天数（含，空白不限）", "坏账率（%，空白未设置）"])
        self.intervals_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.intervals_table.setMinimumHeight(180)
        self.intervals_table.cellChanged.connect(self._invalidate_result)
        layout.addWidget(self.intervals_table)
        note = QLabel("起始为0，各档连续且不重叠，末档不限；这里按天数分档。坏账率由你确定，0代表明确的0%，空白为未设置。仅正常借方应收类自动测算。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.config_tabs.addTab(page, "区间与坏账率")

    def _build_sampling(self):
        page, form = QWidget(), QFormLayout()
        page.setLayout(form)
        self.sample_top = QSpinBox()
        self.sample_top.setRange(0, 100000)
        self.sample_top.setValue(20)
        self.sample_long = QSpinBox()
        self.sample_long.setRange(0, 100000)
        self.sample_long.setValue(730)
        self.sample_long.setSpecialValueText("不按长账龄选样")
        self.sample_random = QSpinBox()
        self.sample_random.setRange(0, 100000)
        self.sample_seed = QSpinBox()
        self.sample_seed.setRange(0, 2147483647)
        self.sample_seed.setValue(42)
        self.sample_related = QCheckBox("纳入明确标记的关联方")
        self.sample_related.setChecked(True)
        self.sample_abnormal = QCheckBox("纳入红冲/异常项目")
        self.sample_abnormal.setChecked(True)
        self.sample_keywords = QLineEdit()
        self.sample_keywords.setPlaceholderText("按单位名称关键词纳入，逗号分隔")
        for label, spin in [("每公司每币种大额前N项", self.sample_top), ("长期挂账天数阈值", self.sample_long),
                            ("剩余总体随机补选N项", self.sample_random), ("随机种子", self.sample_seed)]:
            form.addRow(label, spin)
            spin.valueChanged.connect(self._invalidate_result)
        for checkbox in (self.sample_related, self.sample_abnormal):
            form.addRow(checkbox)
            checkbox.toggled.connect(self._invalidate_result)
        self.sample_keywords.textChanged.connect(self._invalidate_result)
        form.addRow("指定关键词", self.sample_keywords)
        form.addRow(QLabel("规则选样供复核；覆盖率按公司、币种的绝对余额计算，不代表统计抽样结论。"))
        self.config_tabs.addTab(page, "函证选样规则")

    def _invalidate_result(self, *_):
        self._revision += 1
        self._result = None
        if hasattr(self, "btn_export"):
            self.btn_export.setEnabled(False)
        for table in getattr(self, "tables", {}).values():
            table.setRowCount(0)
        if hasattr(self, "progress_label") and not self._busy:
            self.progress_label.setText("参数或数据已变更，请重新生成")

    def _apply_preset(self, name):
        self._set_intervals(preset_intervals(name), {})

    def _set_intervals(self, intervals, rates):
        table = self.intervals_table
        table.blockSignals(True)
        table.setRowCount(len(intervals))
        for i, bucket in enumerate(intervals):
            rate = rates.get(bucket.name)
            for j, value in enumerate((bucket.name, str(bucket.lower), "" if bucket.upper is None else str(bucket.upper),
                                       "" if rate is None else str(Decimal(str(rate))*100))):
                table.setItem(i, j, QTableWidgetItem(value))
        table.blockSignals(False)
        self._invalidate_result()

    def _on_interval_add(self):
        try:
            cfg = self._collect_config()
            intervals = list(cfg.intervals)
            last = intervals.pop()
            end = last.lower + 364
            intervals.extend([AgingInterval(f"{last.lower}–{end}天", last.lower, end),
                              AgingInterval(f"{end+1}天及以上", end+1, None)])
            self._set_intervals(intervals, cfg.rates)
        except ValueError as exc:
            self._error(str(exc))

    def _on_interval_delete(self):
        try:
            cfg = self._collect_config()
            index = self.intervals_table.currentRow()
            if index < 0 or len(cfg.intervals) <= 1:
                raise ValueError("请选择区间，且至少保留一档")
            intervals = list(cfg.intervals)
            removed = intervals.pop(index)
            if index < len(intervals):
                old = intervals[index]
                intervals[index] = AgingInterval(old.name, removed.lower, old.upper)
            else:
                old = intervals[-1]
                intervals[-1] = AgingInterval(old.name, old.lower, None)
            self._set_intervals(intervals, cfg.rates)
        except ValueError as exc:
            self._error(str(exc))

    def _collect_config(self):
        intervals, rates = [], {}
        try:
            for row in range(self.intervals_table.rowCount()):
                values = [item.text().strip() if (item := self.intervals_table.item(row, c)) is not None else "" for c in range(4)]
                name, lower, upper, rate = values
                intervals.append(AgingInterval(name, int(lower), int(upper) if upper else None))
                rates[name] = Decimal(rate)/100 if rate else None
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"区间或坏账率格式有误：{exc}") from exc
        qdate = self.cutoff.date()
        mapping = ColumnMapping(**{key: combo.currentData() or "" for key, combo in self.mapping_widgets.items()})
        return AgingConfig(cutoff_date=date(qdate.year(), qdate.month(), qdate.day()),
                           method=self.method.currentData(), direction=self.direction.currentData(),
                           data_scope=self.scope.currentData(), mapping=mapping,
                           intervals=tuple(intervals), rates=rates,
                           account_keywords=self._words(self.account_keywords.text()),
                           sampling=SampleConfig(self.sample_top.value(), self.sample_long.value() or None,
                                                 self.sample_related.isChecked(), self.sample_abnormal.isChecked(),
                                                 self.sample_random.value(), self.sample_seed.value(), self._words(self.sample_keywords.text())),
                           source=f"{self.file_path.text()} / {self.sheet.current_sheet()}", source_row_start=self._source_row_start)

    @staticmethod
    def _words(value):
        return tuple(part.strip() for part in value.replace("，", ",").split(",") if part.strip())

    def save_preset(self, path):
        """只保存分析参数，不把财务数据、客户名称和文件路径写入预设。"""
        cfg = self._collect_config()
        content = {"version": 1, "intervals": [asdict(b) for b in cfg.intervals],
                   "rates": {k: str(v) if v is not None else None for k, v in cfg.rates.items()},
                   "sampling": asdict(cfg.sampling), "method": cfg.method, "direction": cfg.direction,
                   "data_scope": cfg.data_scope}
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_preset(self, path):
        """先验证完整配置，再替换界面，损坏文件不破坏已有输入。"""
        content = json.loads(Path(path).read_text(encoding="utf-8"))
        if content.get("version") != 1:
            raise ValueError("预设版本不支持")
        cfg = AgingConfig(intervals=tuple(AgingInterval(**v) for v in content["intervals"]), rates=content["rates"],
                           sampling=SampleConfig(**content["sampling"]), method=content["method"],
                           direction=content["direction"], data_scope=content["data_scope"])
        self._set_intervals(cfg.intervals, cfg.rates)
        self.method.setCurrentIndex(self.method.findData(str(cfg.method)))
        self.direction.setCurrentIndex(self.direction.findData(str(cfg.direction)))
        self.scope.setCurrentIndex(self.scope.findData(str(cfg.data_scope)))
        self.sample_top.setValue(int(cfg.sampling.top_n))
        self.sample_long.setValue(int(cfg.sampling.long_days or 0))
        self.sample_random.setValue(int(cfg.sampling.random_n))
        self.sample_seed.setValue(int(cfg.sampling.random_seed))
        self.sample_related.setChecked(cfg.sampling.include_related)
        self.sample_abnormal.setChecked(cfg.sampling.include_abnormal)
        self.sample_keywords.setText(",".join(cfg.sampling.keywords))
        self._invalidate_result()

    def _preset_path(self):
        return Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)) / "aging-preset.json"

    def _save_default_preset(self):
        try:
            self.save_preset(self._preset_path())
            self.progress_label.setText("已保存区间、坏账率和选样规则")
        except Exception as exc:
            self._error(str(exc))

    def _load_default_preset(self):
        try:
            self.load_preset(self._preset_path())
        except Exception as exc:
            self._error(f"载入预设失败：{exc}")

    def handle_dropped_file(self, path):
        if self._busy:
            self._error("正在计算或导出，请完成后再加载")
            return
        self._df = None
        self._invalidate_result()
        self.file_path.setText(str(path))
        try:
            if not Path(path).is_file():
                raise ValueError("文件不存在")
            if Path(path).suffix.lower() not in (".xlsx", ".xlsm", ".xls"):
                raise ValueError("请选择Excel文件（xlsx、xlsm；xls需已安装xlrd）")
            preferred = find_best_sheet(str(path), name_keywords=["序时账", "序时帐", "明细账", "TBD"])
            self.sheet.set_file(str(path), preferred_sheet=preferred)
            self._load_sheet()
        except Exception as exc:
            self._error(f"读取失败：{exc}")

    def _load_sheet(self, auto_header=True):
        self._df = None
        self._invalidate_result()
        try:
            path, sheet = self.file_path.text(), self.sheet.current_sheet() or None
            header = smart_header_row(path, sheet_name=sheet) if auto_header else self.header_row.value()-1
            frame = read_table_file(path, sheet=sheet, header_row=header)
            self.header_row.setValue(header+1)
            self._source_row_start = header+2
            self._df = frame
            inferred = auto_map_columns(frame.columns, keyword_table=KEYWORDS)
            if not inferred.get("account") and inferred.get("account_name"):
                inferred["account"] = inferred.pop("account_name")
            for key, combo in self.mapping_widgets.items():
                combo.blockSignals(True)
                combo.clear()
                combo.addItem("（不使用）", "")
                for column in frame.columns:
                    combo.addItem(str(column), str(column))
                combo.setCurrentIndex(max(0, combo.findData(inferred.get(key, ""))))
                combo.blockSignals(False)
            self.label_summary.setText(f"已加载{len(frame):,}行；表头第{header+1}行。请核对列映射后生成。")
        except Exception as exc:
            self._error(f"读取失败：{exc}；旧数据已清空")

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择往来明细账", "", "Excel (*.xlsx *.xlsm *.xls)")
        if path:
            self.handle_dropped_file(path)

    def dragEnterEvent(self, event):
        if not self._busy and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.handle_dropped_file(url.toLocalFile())
                event.acceptProposedAction()
                break

    def _start_job(self, operation, on_success):
        self._busy = True
        self.config_tabs.setEnabled(False)
        self.btn_run.setEnabled(False)
        self.btn_export.setEnabled(False)
        window = self.window()
        window.installEventFilter(self)
        revision = self._revision
        # 不设 parent，统一由 finish 中的 deleteLater 释放，避免双重删除
        worker = AgingWorker(operation)
        self._worker = worker

        def finish():
            window.removeEventFilter(self)
            self._busy = False
            self.config_tabs.setEnabled(True)
            self.btn_run.setEnabled(True)
            self._worker = None
            if worker.error:
                self._error(worker.error)
            elif revision == self._revision:
                on_success(worker.value)
            else:
                self.progress_label.setText("参数已变更，请重新生成")
            self.btn_export.setEnabled(self._result is not None)
            worker.deleteLater()

        worker.finished.connect(finish)
        worker.start()

    def _on_run(self):
        if self._busy:
            return
        self._invalidate_result()
        try:
            if self._df is None:
                raise ValueError("请先加载Excel明细账")
            engine = AgingEngine(self._df, self._collect_config())
            self.progress_label.setText("正在校验、计算账龄、坏账及函证选样…")
            self._start_job(engine.analyze, self._show_result)
        except Exception as exc:
            self._error(str(exc))

    def _show_result(self, result):
        self._result = result
        for name, attr in RESULT_TABLES.items():
            self._fill_table(self.tables[name], getattr(result, attr))
        message = f"完成：{len(result.detail):,}个往来项目，勾稽差额合计{result.reconciliation['差额'].sum()}；预览每表前1000行，导出包含全部数据。"
        self.progress_label.setText(message)
        self.status_message.emit(message)

    @staticmethod
    def _fill_table(table, frame):
        table.clear()
        table.setColumnCount(len(frame.columns))
        table.setHorizontalHeaderLabels(list(frame.columns))
        table.setRowCount(min(len(frame), 1000))
        for i, row in enumerate(frame.head(1000).itertuples(index=False, name=None)):
            for j, value in enumerate(row):
                text = "" if pd.isna(value) else f"{value:,.2f}" if isinstance(value, Decimal) else str(value)
                table.setItem(i, j, QTableWidgetItem(text))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.horizontalHeader().setDefaultSectionSize(125)

    def _on_export(self):
        if self._busy or self._result is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出账龄分析底稿", "账龄分析.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        if Path(path).resolve() == Path(self.file_path.text()).resolve():
            self._error("请使用新的导出文件名，避免覆盖原始明细账")
            return
        snapshot = self._result
        self.progress_label.setText("正在导出完整底稿…")
        self._start_job(lambda: export_result(snapshot, path), lambda p: self._export_done(p))

    def _export_done(self, path):
        message = f"已导出：{path}"
        self.progress_label.setText(message)
        self.status_message.emit(message)

    def _error(self, message):
        self.progress_label.setText(message)
        self.status_message.emit(message)

    def eventFilter(self, obj, event):
        if self._busy and event.type() == QEvent.Close:
            self._error("计算或导出尚未结束，请完成后关闭窗口")
            event.ignore()
            return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)
