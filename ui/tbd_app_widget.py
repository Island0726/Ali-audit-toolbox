#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TBD 四费表打标工具 - 桌面应用（v0.0.2, PySide6）
=====================================================
功能：
  1. 上传 TBD 原始数据（xlsx/csv，选文件夹或逐个添加）
  2. 上传/拖拽两张配比表（科目代码汇总表、法人公司名称索引表），支持"沿用上次"
  3. 输入板块名称、TBD期间，选择报表科目口径；可选按法人公司拆分
  4. 输出：用户指定目录，文件命名「{口径}_{板块}_打标后TBD/税务四费表/分月分项损益表_{期间}」
  5. 打标完成后自动计算「对方科目」列（融入序时帐引擎，按公司代码+凭证分组）

核心逻辑在 core/（tagger.py / splitter.py / config.py），零界面依赖。
本文件为界面层（P2-10 由 core/tbd_app.py 迁来）：core/ 只留纯逻辑，界面统一放 ui/。
"""
from __future__ import annotations

import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QFont

# ---- Qt（PySide6）----
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.tbd_config import get_remembered, remember_table
from core.tbd_splitter import split_by_company

# ---- 核心模块 ----
from core.tbd_tagger import TaggerError, tag_tbd
from core.theme import make_card
from core.version import APP_VERSION  # 版本号统一由 core.version 读取 core/VERSION

APP_TITLE = "TBD 四费表打标工具"

KIND_LABELS = {
    "acct": "科目代码汇总表",
    "index": "法人公司名称索引表",
}


# ============================================================================
# 工作线程信号桥（跨线程安全地更新 UI）
# ============================================================================
class WorkerSignals(QObject):
    log = Signal(str)
    progress = Signal(int, str)
    done = Signal(str)
    error = Signal(str)
    finished = Signal()


# ============================================================================
# 拖拽上传区（支持拖入文件 + 点击选择）
# ============================================================================
# ============================================================================
class TBDMainWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.setMinimumSize(820, 720)
        self.resize(860, 740)

        # 状态
        self.sector_name = QLineEdit()
        self.project_period = QLineEdit()
        self.standard_combo = QComboBox()
        self.standard_combo.addItems(["新准则", "旧制度"])  # 报表科目口径
        self.split_check = QCheckBox("按法人公司拆分/合并文件（上传索引表可把分公司合并到法人公司；不传则按公司代码拆）")
        self.use_last = {"acct": QCheckBox("沿用上次"), "index": QCheckBox("沿用上次")}
        self.uploaded_path: dict[str, str | None] = {"acct": None, "index": None}
        self.remembered_path: dict[str, str | None] = {"acct": None, "index": None}
        self.stop_event = threading.Event()
        self.is_running = False

        self._build_ui()
        self._restore_remembered()

        self.setAcceptDrops(False)
        self._status_text = "v" + APP_VERSION

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 10)
        outer.setSpacing(6)


        # ---- ① 基本信息 ----
        info_box = make_card("① 基本信息")
        info_layout = QHBoxLayout(info_box)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.addWidget(QLabel("报表科目口径："))
        info_layout.addWidget(self.standard_combo)
        info_layout.addSpacing(16)
        info_layout.addWidget(QLabel("板块名称："))
        info_layout.addWidget(self.sector_name, 1)
        info_layout.addSpacing(16)
        info_layout.addWidget(QLabel("TBD期间（如 202513-4）："))
        info_layout.addWidget(self.project_period, 1)
        outer.addWidget(info_box)

        # ---- ② TBD 原始数据 ----
        data_box = make_card("② TBD 原始数据（xlsx/csv，支持选文件夹或逐个添加）")
        data_layout = QVBoxLayout(data_box)
        data_layout.setContentsMargins(12, 10, 12, 10)

        btn_row = QHBoxLayout()
        self.btn_folder = QPushButton("📁 选择文件夹（含子目录）")
        self.btn_add = QPushButton("➕ 添加文件")
        self.btn_remove = QPushButton("🗑 移除选中")
        self.btn_folder.clicked.connect(self._browse_folder)
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove.clicked.connect(self._remove_selected)
        btn_row.addWidget(self.btn_folder)
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_remove)
        btn_row.addStretch(1)
        data_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_list.setMinimumHeight(60)
        self.file_list.setStyleSheet("QListWidget::item { padding: 2px 4px; }")
        data_layout.addWidget(self.file_list)

        self.file_count = QLabel("已选 0 个文件")
        self.file_count.setStyleSheet("color: #888;")
        data_layout.addWidget(self.file_count)
        outer.addWidget(data_box)

        # ---- ③ 配比表上传 ----
        ratio_box = make_card("③ 配比表上传（可点击方框选择，也可直接将文件拖入方框）")
        ratio_layout = QVBoxLayout(ratio_box)
        ratio_layout.setContentsMargins(12, 10, 12, 10)

        self.upload_edit = {}  # {kind: (QLineEdit, QPushButton, QLabel)}
        for kind in ("acct", "index"):
            row = QHBoxLayout()
            row.addWidget(QLabel(f"{KIND_LABELS[kind]}："), 0)
            edit = QLineEdit()
            edit.setReadOnly(True)
            edit.setPlaceholderText(f"选择或拖拽 {KIND_LABELS[kind]} 文件到此")
            edit.setAcceptDrops(True)
            # 拖拽处理（Qt 实例级事件钩子覆写，类型检查器无法识别）
            edit.dragEnterEvent = lambda e, k=kind: self._on_upload_drag_enter(e, k)  # type: ignore[method-assign,misc]
            edit.dropEvent = lambda e, k=kind: self._on_upload_drop(e, k)  # type: ignore[method-assign,misc]
            btn = QPushButton("选择")
            btn.clicked.connect(lambda checked, k=kind: self._browse_ratio(k))
            label = QLabel("")
            label.setStyleSheet("color: gray;")
            self.upload_edit[kind] = (edit, btn, label)
            row.addWidget(edit, 1)
            row.addWidget(btn, 0)
            row.addWidget(label, 0)
            self.use_last[kind].toggled.connect(lambda checked, k=kind: self._on_use_last_toggle(k, checked))
            row.addWidget(self.use_last[kind], 0)
            ratio_layout.addLayout(row)
        outer.addWidget(ratio_box)

        # ---- ④ 输出选项 ----
        opt_box = make_card("④ 输出选项")
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setContentsMargins(12, 10, 12, 10)
        opt_layout.addWidget(self.split_check)
        # 输出目录选择行
        dir_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setReadOnly(True)
        self.output_dir_edit.setPlaceholderText("点击右侧按钮选择结果存放目录...")
        self.btn_output_dir = QPushButton("📂 选择输出目录")
        self.btn_output_dir.clicked.connect(self._browse_output_dir)
        dir_row.addWidget(QLabel("输出目录："))
        dir_row.addWidget(self.output_dir_edit, 1)
        dir_row.addWidget(self.btn_output_dir)
        opt_layout.addLayout(dir_row)
        note = QLabel("结果将按「{口径}_{板块}_文件类型_{期间}」命名保存到上述目录")
        note.setStyleSheet("color: #666;")
        opt_layout.addWidget(note)
        outer.addWidget(opt_box)

        # ---- ⑤ 按钮 + 进度 + 日志 ----
        btn_row2 = QHBoxLayout()
        self.btn_run = QPushButton("▶  开始处理")
        self.btn_run.setMinimumHeight(36)
        self.btn_stop = QPushButton("⏹  停止")
        self.btn_stop.setEnabled(False)
        self.btn_run.clicked.connect(self._run)
        self.btn_stop.clicked.connect(self._stop)
        btn_row2.addWidget(self.btn_run)
        btn_row2.addWidget(self.btn_stop)
        btn_row2.addStretch(1)
        outer.addLayout(btn_row2)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("就绪")
        outer.addWidget(self.progress_bar)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(180)
        mono = QFont("Menlo" if sys.platform == "darwin" else "Consolas")
        mono.setPointSize(11)
        self.log_text.setFont(mono)
        outer.addWidget(self.log_text, 1)

    # ------------------------------------------------------------------
    # 配比表记忆
    # ------------------------------------------------------------------
    def _display_path(self, kind, rec) -> str:
        """决定输入框里显示哪个路径。

        优先显示用户上传的**原文件路径**——这是用户认得出的那个路径，
        不会因为程序复制了带时间戳的副本而“路径变到别处”。
        老版本记忆里没有原路径，就退回显示副本路径。
        """
        src_path = rec.get("src_path", "")
        if src_path:
            return src_path
        return rec.get("saved_path", "")

    def _restore_remembered(self):
        for kind in ("acct", "index"):
            rec = get_remembered(kind)
            edit, _, label = self.upload_edit[kind]
            if rec:
                self.use_last[kind].setChecked(True)
                self.remembered_path[kind] = rec["saved_path"]
                edit.setText(self._display_path(kind, rec))
                # 小字里说明：沿用的是内存档副本，原文件在哪个位置
                label.setText(f"沿用：{rec['file_name']}（{rec['upload_time']}）")
            else:
                label.setText("")

    def on_table_selected(self, kind, rec, source_path=None):
        self.use_last[kind].setChecked(False)
        self.uploaded_path[kind] = str(source_path) if source_path else rec["saved_path"]
        edit, _, label = self.upload_edit[kind]
        # 刚上传完，原文件就是用户选的那个，直接显示原路径
        edit.setText(self.uploaded_path[kind])
        label.setText(f"已选：{rec['file_name']}（{rec['upload_time']}）")

    def _on_use_last_toggle(self, kind, checked):
        edit, _, label = self.upload_edit[kind]
        if checked:
            rec = get_remembered(kind)
            if rec:
                self.remembered_path[kind] = rec["saved_path"]
                # 输入框显示原文件路径（不是记忆副本的带时间戳路径）
                edit.setText(self._display_path(kind, rec))
                # 小字里说清楚：用的是存档副本，改了原文件需要重新上传
                label.setText(f"沿用：{rec['file_name']}（{rec['upload_time']}）")
            else:
                self.use_last[kind].setChecked(False)
        else:
            self.remembered_path[kind] = None

    def _browse_ratio(self, kind):
        from PySide6.QtWidgets import QFileDialog

        from core.tbd_config import get_last_dir, remember_last_dir
        # 用上次打开的目录作为起始位置；无记忆则从空（系统默认）开始
        start_dir = get_last_dir(kind) or ""
        path, _ = QFileDialog.getOpenFileName(
            self, f"选择{KIND_LABELS[kind]}", start_dir,
            "Excel 文件 (*.xlsx *.xlsm);;所有文件 (*)")
        if path:
            remember_last_dir(kind, str(Path(path).parent))
            self._load_ratio_file(kind, Path(path))

    def _on_upload_drag_enter(self, event, kind):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(('.xlsx', '.xlsm')):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def _on_upload_drop(self, event, kind):
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.suffix.lower() in (".xlsx", ".xlsm"):
                self._load_ratio_file(kind, path)
                return
        QMessageBox.warning(self, "文件格式", "请上传 .xlsx / .xlsm 文件")

    def _load_ratio_file(self, kind, path):
        try:
            rec = remember_table(kind, path)
        except Exception as e:
            QMessageBox.critical(self, "上传失败", f"保存配比表失败：{e}")
            return
        self.on_table_selected(kind, rec, source_path=path)

    def _get_table_path(self, kind):
        if self.use_last[kind].isChecked():
            rec = get_remembered(kind)
            if rec:
                return Path(rec["saved_path"])
        saved = self.uploaded_path[kind]
        return Path(saved) if saved else None

    # ------------------------------------------------------------------
    # 数据文件选择
    # ------------------------------------------------------------------
    def _browse_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择 TBD 数据文件夹")
        if not path:
            return
        files = [p for p in Path(path).rglob("*")
                 if p.suffix.lower() in (".xlsx", ".xlsm", ".csv")
                 and not p.name.startswith("~$")]
        if not files:
            QMessageBox.warning(self, "未找到文件", "该文件夹（含子目录）下未找到 xlsx/csv 文件")
            return
        self._add_paths(files)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 TBD 数据文件", "",
            "数据文件 (*.xlsx *.xlsm *.csv);;所有文件 (*)")
        if paths:
            self._add_paths([Path(p) for p in paths])

    def _add_paths(self, files):
        existing = {self.file_list.item(i).text() for i in range(self.file_list.count())}
        added = 0
        for f in files:
            if str(f) not in existing:
                self.file_list.addItem(str(f))
                added += 1
        self._update_file_count()
        if added:
            self._append_log(f"[信息] 已添加 {added} 个数据文件")

    def _remove_selected(self):
        for item in self.file_list.selectedItems():
            self.file_list.takeItem(self.file_list.row(item))
        self._update_file_count()

    def _update_file_count(self):
        self.file_count.setText(f"已选 {self.file_list.count()} 个文件")

    # ------------------------------------------------------------------
    # 校验与执行
    # ------------------------------------------------------------------
    def _validate(self):
        errors = []
        if self.file_list.count() == 0:
            errors.append("请先选择 TBD 数据文件（选择文件夹或逐个添加）")
        if not self.sector_name.text().strip():
            errors.append("请输入板块名称")
        if not self.project_period.text().strip():
            errors.append("请输入TBD期间")
        if not self.output_dir_edit.text().strip():
            errors.append("请选择输出目录")
        if self._get_table_path("acct") is None:
            errors.append("请上传科目代码汇总表（或勾选沿用上次）")
        # 法人公司名称索引表现在是可选的：
        # 勾选拆分时如果上传了索引表，就按「法人公司代码」把分公司合并成一份；
        # 没上传就按「公司代码」拆，不合并。所以这里不再报错。
        return errors

    def _browse_output_dir(self):
        """选择结果输出目录"""
        from PySide6.QtWidgets import QFileDialog
        start = self.output_dir_edit.text() or ""
        path = QFileDialog.getExistingDirectory(self, "选择结果输出目录", start)
        if path:
            self.output_dir_edit.setText(path)

    def _make_output_dir(self):
        """返回用户指定输出目录（不存在则自动创建）"""
        out = Path(self.output_dir_edit.text().strip())
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _run(self):
        if self.is_running:
            return
        errors = self._validate()
        if errors:
            QMessageBox.critical(self, "参数错误", "\n".join(errors))
            return

        self.stop_event.clear()
        self._set_running(True)
        self.log_text.clear()
        self._append_log("=" * 56)
        self._append_log(f"  {APP_TITLE} 开始处理（板块：{self.sector_name.text().strip()}，"
                         f"TBD期间：{self.project_period.text().strip()}，"
                         f"口径：{self.standard_combo.currentText()}）")
        self._append_log("=" * 56)

        out_dir = self._make_output_dir()
        acct = self._get_table_path("acct")
        index = self._get_table_path("index")
        files = [Path(self.file_list.item(i).text()) for i in range(self.file_list.count())]
        split_flag = self.split_check.isChecked()
        sector = self.sector_name.text().strip()
        period = self.project_period.text().strip()
        # 报表口径必须在主线程读取：worker 跑在子线程，跨线程读 QComboBox 是
        # 未定义行为；且主线程日志打印与用户随后切换下拉框之间会产生口径不一致
        standard = self.standard_combo.currentText()  # 新准则/旧制度

        # 挂上 parent 并保存为成员：避免局部变量被回收后出现悬垂 QObject
        signals = WorkerSignals(self)
        self._signals = signals
        signals.log.connect(self._append_log)
        signals.progress.connect(self._update_progress)
        signals.done.connect(self._on_done)
        signals.error.connect(self._on_error)
        signals.finished.connect(self._on_finished)

        def worker():
            try:
                # standard 已在主线程捕获，这里直接用闭包变量，不再触碰控件
                res = tag_tbd(files, acct, sector, period, out_dir,
                              log=signals.log.emit, progress=signals.progress.emit,
                              stop_event=self.stop_event, standard=standard)
                if split_flag:
                    signals.log.emit("[信息] 正在按法人公司拆分...")
                    split_by_company(res["tagged_csv"], index, period, out_dir,
                                     log=signals.log.emit, progress=signals.progress.emit,
                                     stop_event=self.stop_event)
                signals.done.emit(f"✅ 全部处理完成！\n结果保存在：\n{out_dir}")
            except TaggerError as e:
                signals.error.emit(str(e))
            except Exception as e:
                signals.error.emit(f"发生未预期错误：{e}\n{traceback.format_exc()}")
            finally:
                signals.finished.emit()

        threading.Thread(target=worker, daemon=True).start()

    def _stop(self):
        if self.is_running:
            self.stop_event.set()
            self._append_log("[警告] 已请求停止，正在结束当前步骤...")

    def _set_running(self, running):
        self.is_running = running
        self.btn_run.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.progress_bar.setFormat("处理中..." if running else "就绪")

    # ------------------------------------------------------------------
    # 信号处理（主线程）
    # ------------------------------------------------------------------
    def _append_log(self, msg):
        self.log_text.append(msg)
        sb = self.log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _update_progress(self, pct, msg):
        self.progress_bar.setValue(pct)
        self.progress_bar.setFormat(f"{pct}%  {msg}")

    def _on_done(self, msg):
        self._append_log(msg)
        QMessageBox.information(self, "完成", msg)

    def _on_error(self, msg):
        self._append_log(f"[错误] {msg}")
        QMessageBox.critical(self, "处理失败", msg[:2000])

    def _on_finished(self):
        self._set_running(False)
        self.progress_bar.setFormat("就绪")


