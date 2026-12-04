"""外部链接提取替换 — UI 组件"""
from __future__ import annotations

import os

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.link_engine import LinkEngine, LinkInfo
from core.theme import PRIMARY_BUTTON_STYLE, get_text_color
from ui._worker_base import WorkerThread


class RadioGroup(QWidget):
    """替换/断开 单选组"""

    value_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._group = QButtonGroup(self)
        self.radio_replace = QRadioButton("替换")
        self.radio_break = QRadioButton("断开")
        self._group.addButton(self.radio_replace, 0)
        self._group.addButton(self.radio_break, 1)
        self.radio_replace.setChecked(True)

        layout.addWidget(self.radio_replace)
        layout.addWidget(self.radio_break)

        self._group.idToggled.connect(self.value_changed.emit)

    def value(self) -> int:
        return self._group.checkedId()


class LinkTool(QWidget):
    """外部链接提取替换工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = LinkEngine()
        self._files: list[str] = []
        self._links: dict[str, LinkInfo] = {}
        self._worker: WorkerThread | None = None
        self._busy = False
        self._worker_handled = False
        self._worker_success = None
        self._worker_error = None
        self._worker_done = None
        self._execute_ok = False
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 文件夹选择 ──
        folder_group = QGroupBox("选择文件夹")
        folder_layout = QHBoxLayout(folder_group)

        self.edit_folder = QLineEdit()
        self.edit_folder.setReadOnly(True)
        self.edit_folder.setPlaceholderText("选择包含 Excel 文件的文件夹...")
        self.edit_folder.setMinimumHeight(32)

        self.btn_select = QPushButton("选择文件夹")
        self.btn_select.setMinimumHeight(32)
        self.btn_select.clicked.connect(self._on_select_folder)

        self.label_file_count = QLabel("")
        self.label_file_count.setStyleSheet("color: gray;")

        self.check_subfolders = QCheckBox("包含子文件夹")

        folder_layout.addWidget(self.edit_folder, 1)
        folder_layout.addWidget(self.btn_select)
        folder_layout.addWidget(self.label_file_count)
        folder_layout.addWidget(self.check_subfolders)

        layout.addWidget(folder_group)

        # ── 扫描按钮 ──
        scan_row = QHBoxLayout()
        self.btn_scan = QPushButton("🔍 扫描外部链接")
        self.btn_scan.setMinimumHeight(36)
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_scan.setEnabled(False)
        self.btn_scan.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.label_scan_result = QLabel("")
        self.label_scan_result.setStyleSheet("color: gray;")
        scan_row.addWidget(self.btn_scan)
        scan_row.addWidget(self.label_scan_result)
        scan_row.addStretch()
        layout.addLayout(scan_row)

        # ── 链接列表 ──
        list_label = QLabel("外部链接列表（去重），请选择操作并填写新链接：")
        list_label.setStyleSheet("font-weight: bold;")
        layout.addWidget(list_label)

        self.link_table = QTableWidget()
        self.link_table.setColumnCount(3)
        self.link_table.setHorizontalHeaderLabels(["原外部链接", "操作", "替换为"])
        self.link_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.link_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.link_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.link_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.link_table.setAlternatingRowColors(True)
        self.link_table.setMinimumHeight(200)
        # 关键：开启自动换行 + 自动行高，长路径才能完整显示
        self.link_table.setWordWrap(True)
        self.link_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.link_table, 1)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        self.btn_execute = QPushButton("▶ 执行替换")
        self.btn_execute.setMinimumHeight(36)
        self.btn_execute.setEnabled(False)
        self.btn_execute.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.btn_execute.clicked.connect(self._on_execute)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumHeight(20)

        btn_row.addStretch()
        btn_row.addWidget(self.btn_execute)
        layout.addLayout(btn_row)
        layout.addWidget(self.progress_bar)

    # ── 公共方法 ──

    def set_folder_path(self, path: str) -> None:
        if self._busy:
            return
        self.edit_folder.setText(path)
        self._scan_files()

    def handle_dropped_file(self, path: str) -> None:
        """拖放文件夹到 LinkTool"""
        if self._busy:
            return
        if os.path.isdir(path):
            self.set_folder_path(path)
            return
        # 如果是 .xlsx/.xlsm 文件，可能想作为目标文件之一（文件夹式处理）
        QMessageBox.information(self, "提示", "请拖入文件夹（包含 Excel 文件）")

    # ── 内部方法 ──

    def _on_select_folder(self) -> None:
        if self._busy:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self.edit_folder.setText(folder)
            self._scan_files()

    def _scan_files(self) -> None:
        """在后台扫描文件夹，避免大目录把界面卡住。"""
        if self._busy:
            return
        path = self.edit_folder.text()
        if not path:
            return
        include_subfolders = self.check_subfolders.isChecked()
        engine = self._engine
        self.status_message.emit("正在扫描文件夹...")

        def on_scanned(files: list[str]) -> None:
            self._files = files
            self.label_file_count.setText(f"📊 {len(self._files)} 个 Excel 文件")
            self._refresh_actions()
            self.status_message.emit(f"已找到 {len(self._files)} 个 Excel 文件")

        self._start_worker(
            lambda: engine.scan_folder(path, include_subfolders=include_subfolders),
            on_scanned,
            lambda message: QMessageBox.critical(self, "错误", f"扫描文件夹失败:\n{message}"),
        )

    def _on_scan(self) -> None:
        if self._busy or not self._files:
            return

        # 主线程先拍快照，worker 里不再碰任何控件。
        files = list(self._files)
        engine = self._engine
        self.btn_scan.setText("扫描中...")
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(0)
        self.status_message.emit("正在扫描外部链接...")

        def on_scanned(links: dict[str, LinkInfo]) -> None:
            self._links = links
            self._populate_link_table()

            total_links = len(self._links)
            total_occurrences = sum(len(li.occurrences) for li in self._links.values())
            self.label_scan_result.setText(
                f"找到 {total_links} 条唯外部链接，共 {total_occurrences} 处引用"
            )
            self._refresh_actions()
            self.status_message.emit(f"扫描完成: {total_links} 条链接, {total_occurrences} 处引用")

        def on_finished() -> None:
            self.btn_scan.setText("🔍 扫描外部链接")
            self.progress_bar.setVisible(False)
            self.progress_bar.setMaximum(100)
            self._refresh_actions()

        self._start_worker(
            lambda: engine.extract_links(files),
            on_scanned,
            lambda message: QMessageBox.critical(self, "错误", f"扫描失败:\n{message}"),
            on_finished,
        )

    def _populate_link_table(self) -> None:
        self.link_table.setRowCount(len(self._links))
        self._radio_groups: list[RadioGroup] = []
        self._edit_replacements: list[QLineEdit] = []

        for row, (link, _info) in enumerate(self._links.items()):
            # 原链接 — 显式设置文字颜色 + 允许换行
            item = QTableWidgetItem(link)
            item.setForeground(get_text_color())
            item.setToolTip(link)  # hover 查看完整路径
            self.link_table.setItem(row, 0, item)

            # 操作（替换/断开）
            rg = RadioGroup()
            rg.value_changed.connect(lambda v, r=row: self._on_operation_changed(r, v))
            self.link_table.setCellWidget(row, 1, rg)
            self._radio_groups.append(rg)

            # 替换为
            edit = QLineEdit()
            edit.setPlaceholderText("输入新链接...")
            self.link_table.setCellWidget(row, 2, edit)
            self._edit_replacements.append(edit)

        self.link_table.resizeRowsToContents()
        # 确保最小行高足够显示长路径
        min_height = 32
        for row in range(self.link_table.rowCount()):
            if self.link_table.rowHeight(row) < min_height:
                self.link_table.setRowHeight(row, min_height)

    def _on_operation_changed(self, row: int, value: int) -> None:
        edit = self._edit_replacements[row]
        if value == 1:  # 断开
            edit.setEnabled(False)
            edit.setPlaceholderText("断开模式，不需填写")
            edit.setStyleSheet("background-color: #f0f0f0; color: #999;")
        else:
            edit.setEnabled(True)
            edit.setPlaceholderText("输入新链接...")
            edit.setStyleSheet("")

    def _on_execute(self) -> None:
        if self._busy:
            return
        replacements: dict[str, str] = {}
        breaks: set[str] = set()

        link_keys = list(self._links.keys())
        for row, key in enumerate(link_keys):
            rg = self._radio_groups[row]
            if rg.value() == 0:
                new_val = self._edit_replacements[row].text().strip()
                if new_val:
                    replacements[key] = new_val
            else:
                breaks.add(key)

        if not replacements and not breaks:
            QMessageBox.warning(self, "提示", "请至少填写一条替换链接或选择断开链接")
            return

        msg_parts = []
        if replacements:
            msg_parts.append(f"替换 {len(replacements)} 条链接")
        if breaks:
            msg_parts.append(f"断开 {len(breaks)} 条链接")
        msg = "、".join(msg_parts)

        reply = QMessageBox.question(
            self, "确认执行",
            f"即将 {msg}。\n\n此操作将直接修改 Excel 文件，不可撤销。\n建议先备份文件夹。确定继续？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        # 文件列表、替换表和断开表都在主线程取好，worker 只做纯文件处理。
        files = list(self._files)
        engine = self._engine
        self._execute_ok = False
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(max(len(files), 1))
        self.progress_bar.setValue(0)
        self.status_message.emit("正在执行...")

        def on_executed(result) -> None:
            self._execute_ok = True
            self.progress_bar.setValue(len(files))
            summary = (
                f"执行完成:\n"
                f"  替换: {result.replaced} 处\n"
                f"  断开: {result.broken} 处\n"
                f"  失败: {result.failed}"
            )
            if result.errors:
                summary += "\n\n错误详情:\n" + "\n".join(result.errors[:10])
                if len(result.errors) > 10:
                    summary += f"\n... 共 {len(result.errors)} 条错误"

            QMessageBox.information(self, "执行结果", summary)
            self.status_message.emit(
                f"替换完成: {result.replaced} 替换, {result.broken} 断开, {result.failed} 失败"
            )

        def on_finished() -> None:
            self.progress_bar.setVisible(False)
            self.progress_bar.setMaximum(100)
            if self._execute_ok:
                self._execute_ok = False
                # 执行后重新扫描，保证列表展示的是文件当前状态。
                self._on_scan()

        self._start_worker(
            lambda: engine.execute(files, replacements, breaks),
            on_executed,
            lambda message: QMessageBox.critical(self, "错误", f"执行失败:\n{message}"),
            on_finished,
        )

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
        """按 busy 状态和数据情况统一刷新按钮，避免漏恢复。"""
        busy = self._busy
        self.btn_select.setEnabled(not busy)
        self.check_subfolders.setEnabled(not busy)
        self.btn_scan.setEnabled(not busy and bool(self._files))
        self.btn_execute.setEnabled(not busy and bool(self._links))
