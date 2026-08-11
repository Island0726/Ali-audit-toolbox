#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TBD 四费表打标工具 - 桌面应用（v0.0.2, PySide6）
=====================================================
功能：
  1. 上传 TBD 原始数据（xlsx，选文件夹或逐个添加）
  2. 上传/拖拽两张配比表（科目代码汇总表、法人公司名称索引表），支持"沿用上次"
  3. 输入行业名称、项目周期；可选按法人公司拆分
  4. 输出：打标后TBD、分月分项损益表、税务四费表（含公式）→ 处理后结果_行业_周期/

核心逻辑在 core/（tagger.py / splitter.py / config.py），零界面依赖。
"""
from __future__ import annotations

import sys
import traceback
import threading
from pathlib import Path

# ---- Qt（PySide6）----
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QListWidget, QCheckBox, QLineEdit, QFrame,
    QProgressBar, QTextEdit, QFileDialog, QMessageBox, QGroupBox,
    QAbstractItemView, QSizePolicy,
)
from PySide6.QtCore import Qt, Signal, QObject, QSize
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont

# ---- 核心模块 ----
from core.tbd_tagger import tag_tbd, TaggerError
from core.tbd_splitter import split_by_company
from core.tbd_config import remember_table, get_remembered

try:
    APP_VERSION = Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
except Exception:
    APP_VERSION = "0.0.2"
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
class DropZone(QFrame):
    """配比表上传区：可拖入 xlsx，或点击选择文件。"""

    def __init__(self, kind: str, app, hint: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.app = app
        self.setAcceptDrops(True)
        self.setObjectName("drop_zone")
        self.setMinimumHeight(56)
        self.setCursor(Qt.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        self._label = QLabel(hint)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setWordWrap(True)
        layout.addWidget(self._label)

        self._set_style(False)

    def set_hint(self, text: str) -> None:
        self._label.setText(text)

    def _set_style(self, active: bool) -> None:
        if active:
            self.setStyleSheet("""
                #drop_zone {
                    border: 2px dashed #2d6a4f;
                    background: rgba(0, 122, 255, 0.12);
                    border-radius: 6px;
                }
            """)
        else:
            self.setStyleSheet("""
                #drop_zone {
                    border: 1px dashed #999;
                    border-radius: 6px;
                    background: #fafafa;
                }
            """)

    # ---- 拖拽事件 ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_style(True)

    def dragLeaveEvent(self, event) -> None:
        self._set_style(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_style(False)
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.suffix.lower() in (".xlsx", ".xlsm"):
                self._use_file(path)
                return
        QMessageBox.warning(self, "文件格式", "请上传 .xlsx / .xlsm 文件")

    # ---- 点击选择 ----
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._browse()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, f"选择{KIND_LABELS[self.kind]}", "",
            "Excel 文件 (*.xlsx *.xlsm);;所有文件 (*)")
        if path:
            self._use_file(Path(path))

    def _use_file(self, path: Path):
        try:
            rec = remember_table(self.kind, path)  # 复制存档 + 写 config
        except Exception as e:
            QMessageBox.critical(self, "上传失败", f"保存配比表失败：{e}")
            return
        self.app.on_table_selected(self.kind, rec, source_path=path)


# ============================================================================
# 主窗口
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
        self.split_check = QCheckBox("按法人公司拆分文件（勾选后需提供法人公司名称索引表）")
        self.use_last = {"acct": QCheckBox("沿用上次"), "index": QCheckBox("沿用上次")}
        self.uploaded_path = {"acct": None, "index": None}
        self.remembered_path = {"acct": None, "index": None}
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
        outer.setSpacing(10)

        # ---- 标题 ----
        title = QLabel(APP_TITLE)
        f = QFont()
        f.setPointSize(18)
        f.setBold(True)
        title.setFont(f)
        outer.addWidget(title)

        # ---- ① 基本信息 ----
        info_box = QGroupBox("① 基本信息")
        info_layout = QHBoxLayout(info_box)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.addWidget(QLabel("行业名称："))
        info_layout.addWidget(self.sector_name, 1)
        info_layout.addSpacing(16)
        info_layout.addWidget(QLabel("项目周期（如 202513-4）："))
        info_layout.addWidget(self.project_period, 1)
        outer.addWidget(info_box)

        # ---- ② TBD 原始数据 ----
        data_box = QGroupBox("② TBD 原始数据（xlsx，支持选文件夹或逐个添加）")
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
        self.file_list.setMinimumHeight(90)
        data_layout.addWidget(self.file_list)

        self.file_count = QLabel("已选 0 个文件")
        self.file_count.setStyleSheet("color: #666;")
        data_layout.addWidget(self.file_count)
        outer.addWidget(data_box)

        # ---- ③ 配比表上传 ----
        ratio_box = QGroupBox("③ 配比表上传（可点击方框选择，也可直接将文件拖入方框）")
        ratio_layout = QVBoxLayout(ratio_box)
        ratio_layout.setContentsMargins(12, 10, 12, 10)

        self.drop_zone = {}
        for kind in ("acct", "index"):
            row = QHBoxLayout()
            row.addWidget(QLabel(f"{KIND_LABELS[kind]}："), 0)
            zone = DropZone(kind, self, f"点击或拖拽 {KIND_LABELS[kind]} 文件到此")
            self.drop_zone[kind] = zone
            row.addWidget(zone, 1)
            self.use_last[kind].toggled.connect(lambda checked, k=kind: self._on_use_last_toggle(k, checked))
            row.addWidget(self.use_last[kind], 0)
            ratio_layout.addLayout(row)
        outer.addWidget(ratio_box)

        # ---- ④ 输出选项 ----
        opt_box = QGroupBox("④ 输出选项")
        opt_layout = QVBoxLayout(opt_box)
        opt_layout.setContentsMargins(12, 10, 12, 10)
        opt_layout.addWidget(self.split_check)
        note = QLabel("结果自动保存到：数据所在文件夹 / 处理后结果_行业名称_项目周期 /")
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
    def _restore_remembered(self):
        for kind in ("acct", "index"):
            rec = get_remembered(kind)
            if rec:
                self.use_last[kind].setChecked(True)
                self.remembered_path[kind] = rec["saved_path"]
                self.drop_zone[kind].set_hint(f"上次使用：{rec['file_name']}（{rec['upload_time']}）")
            else:
                self.drop_zone[kind].set_hint("尚未上传过，点击选择或拖拽上传")

    def on_table_selected(self, kind, rec, source_path=None):
        self.use_last[kind].setChecked(False)
        self.uploaded_path[kind] = str(source_path) if source_path else rec["saved_path"]
        self.drop_zone[kind].set_hint(f"已选：{rec['file_name']}（{rec['upload_time']}）")

    def _on_use_last_toggle(self, kind, checked):
        if checked:
            rec = get_remembered(kind)
            if rec:
                self.remembered_path[kind] = rec["saved_path"]
                self.drop_zone[kind].set_hint(f"上次使用：{rec['file_name']}（{rec['upload_time']}）")
            else:
                self.use_last[kind].setChecked(False)
        else:
            self.remembered_path[kind] = None

    def _get_table_path(self, kind):
        if self.use_last[kind].isChecked():
            rec = get_remembered(kind)
            if rec:
                return Path(rec["saved_path"])
        return Path(self.uploaded_path[kind]) if self.uploaded_path[kind] else None

    # ------------------------------------------------------------------
    # 数据文件选择
    # ------------------------------------------------------------------
    def _browse_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择 TBD 数据文件夹")
        if not path:
            return
        files = [p for p in Path(path).rglob("*.xlsx") if not p.name.startswith("~$")]
        if not files:
            QMessageBox.warning(self, "未找到文件", "该文件夹（含子目录）下未找到 xlsx 文件")
            return
        self._add_paths(files)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 TBD 数据文件", "",
            "Excel 文件 (*.xlsx *.xlsm);;所有文件 (*)")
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
            errors.append("请输入行业名称")
        if not self.project_period.text().strip():
            errors.append("请输入项目周期")
        if self._get_table_path("acct") is None:
            errors.append("请上传科目代码汇总表（或勾选沿用上次）")
        if self.split_check.isChecked() and self._get_table_path("index") is None:
            errors.append("已勾选拆分，但未提供法人公司名称索引表（请上传或勾选沿用上次）")
        return errors

    def _make_output_dir(self):
        first = Path(self.file_list.item(0).text())
        sector = self.sector_name.text().strip()
        period = self.project_period.text().strip()
        out = first.parent / f"处理后结果_{sector}_{period}"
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
        self._append_log(f"  {APP_TITLE} 开始处理（行业：{self.sector_name.text().strip()}，"
                         f"周期：{self.project_period.text().strip()}）")
        self._append_log("=" * 56)

        out_dir = self._make_output_dir()
        acct = self._get_table_path("acct")
        index = self._get_table_path("index")
        files = [Path(self.file_list.item(i).text()) for i in range(self.file_list.count())]
        split_flag = self.split_check.isChecked()
        sector = self.sector_name.text().strip()
        period = self.project_period.text().strip()

        signals = WorkerSignals()
        signals.log.connect(self._append_log)
        signals.progress.connect(self._update_progress)
        signals.done.connect(self._on_done)
        signals.error.connect(self._on_error)
        signals.finished.connect(self._on_finished)

        def worker():
            try:
                res = tag_tbd(files, acct, sector, period, out_dir,
                              log=signals.log.emit, progress=signals.progress.emit,
                              stop_event=self.stop_event)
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


