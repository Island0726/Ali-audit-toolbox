"""批量修改文件名 — UI 组件"""
from __future__ import annotations

import os

import pandas as pd
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.rename_engine import RenameEngine, RenamePreviewItem
from core.sheet_selector import SheetSelector
from core.theme import PRIMARY_BUTTON_STYLE, ThemeMode, get_state_colors, theme_manager
from ui._worker_base import WorkerThread


class RenameTool(QWidget):
    """批量修改文件名工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = RenameEngine()
        self._files: list = []
        self._preview_items: list[RenamePreviewItem] = []
        self._mapping_data: dict[str, str] = {}
        self._worker: WorkerThread | None = None
        self._busy = False
        self._worker_handled = False
        self._worker_success = None
        self._worker_error = None
        self._worker_done = None
        self._execute_ok = False

        self._setup_ui()

        # 语义红（冲突行）是「写进单元格的固定色」，不像普通文字那样由 QSS
        # 的 QTableWidget{color} 统一接管。不订阅主题变化的话，亮色时渲出来
        # 的深红（#b42318）会一直留在单元格里，切到暗色后暗底（#1a1a1d）上
        # 对比度只有约 2.64:1，看不清——所以切主题时必须手动重刷。
        theme_manager.on_change(self._on_theme_changed)

        # 退订主题回调：控件销毁时如果不退订，回调列表会一直累积
        # （每次打开工具都追加一个），造成内存泄漏。
        # 用 destroyed 信号而不是 closeEvent：destroyed 对 deleteLater()
        # 和父控件销毁都生效，而 closeEvent 只在窗口关闭时触发。
        # 注意 destroyed 触发时控件已部分销毁，回调里不能访问控件成员，
        # 所以这里只做退订这一步。
        self.destroyed.connect(
            lambda: theme_manager.off_change(self._on_theme_changed)
        )

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 顶部：文件夹选择 ──
        folder_group = QGroupBox("选择文件夹")
        folder_layout = QHBoxLayout(folder_group)

        self.edit_folder = QLineEdit()
        self.edit_folder.setReadOnly(True)
        self.edit_folder.setPlaceholderText("请选择需要批量修改文件名的文件夹...")
        self.edit_folder.setMinimumHeight(32)

        self.btn_select_folder = QPushButton("选择文件夹")
        self.btn_select_folder.setMinimumHeight(32)
        self.btn_select_folder.clicked.connect(self._on_select_folder)

        self.label_file_count = QLabel("")
        self.label_file_count.setStyleSheet("color: gray;")

        self.check_subfolders = QCheckBox("包含子文件夹")
        self.check_subfolders.toggled.connect(self._on_folder_changed)

        folder_layout.addWidget(self.edit_folder, 1)
        folder_layout.addWidget(self.btn_select_folder)
        folder_layout.addWidget(self.label_file_count)
        folder_layout.addWidget(self.check_subfolders)

        layout.addWidget(folder_group)

        # ── 中部：模式切换 ──
        self.tab_widget = QTabWidget()

        # 标签页 A：关键字替换
        tab_keyword = QWidget()
        kw_layout = QGridLayout(tab_keyword)
        kw_layout.setContentsMargins(12, 12, 12, 12)
        kw_layout.setVerticalSpacing(8)

        kw_layout.addWidget(QLabel("查找:"), 0, 0)
        self.edit_find = QLineEdit()
        self.edit_find.setPlaceholderText("输入需要替换的关键字")
        self.edit_find.textChanged.connect(self._on_keyword_changed)
        kw_layout.addWidget(self.edit_find, 0, 1)

        kw_layout.addWidget(QLabel("替换为:"), 1, 0)
        self.edit_replace = QLineEdit()
        self.edit_replace.setPlaceholderText("输入替换后的文字")
        kw_layout.addWidget(self.edit_replace, 1, 1)

        self.check_first_only = QCheckBox("仅替换首次出现")
        kw_layout.addWidget(self.check_first_only, 2, 0, 1, 2)

        self.label_kw_match = QLabel("")
        self.label_kw_match.setStyleSheet("color: gray;")
        kw_layout.addWidget(self.label_kw_match, 3, 0, 1, 2)

        self.tab_widget.addTab(tab_keyword, "关键字替换")

        # 标签页 B：对照表导入
        tab_table = QWidget()
        tb_layout = QVBoxLayout(tab_table)
        tb_layout.setContentsMargins(12, 12, 12, 12)
        tb_layout.setSpacing(8)

        file_row = QHBoxLayout()
        self.edit_mapping_file = QLineEdit()
        self.edit_mapping_file.setReadOnly(True)
        self.edit_mapping_file.setPlaceholderText("选择对照表文件 (.xlsx / .csv)")
        self.btn_load_mapping = QPushButton("导入对照表")
        self.btn_load_mapping.clicked.connect(self._on_load_mapping)
        self.btn_export_names = QPushButton("导出文件名")
        self.btn_export_names.clicked.connect(self._on_export_names)
        self.sheet_selector = SheetSelector()
        self.sheet_selector.sheet_changed.connect(self._on_sheet_changed)
        file_row.addWidget(self.edit_mapping_file, 1)
        file_row.addWidget(self.sheet_selector, 0)
        file_row.addWidget(self.btn_load_mapping)
        file_row.addWidget(self.btn_export_names)
        tb_layout.addLayout(file_row)

        col_row = QHBoxLayout()
        col_row.addWidget(QLabel("原文件名列:"))
        self.combo_old_col = QComboBox()
        self.combo_old_col.currentTextChanged.connect(self._on_mapping_col_changed)
        col_row.addWidget(self.combo_old_col, 1)
        col_row.addWidget(QLabel("新文件名列:"))
        self.combo_new_col = QComboBox()
        self.combo_new_col.currentTextChanged.connect(self._on_mapping_col_changed)
        col_row.addWidget(self.combo_new_col, 1)
        tb_layout.addLayout(col_row)

        self.label_tb_match = QLabel("")
        self.label_tb_match.setStyleSheet("color: gray;")
        tb_layout.addWidget(self.label_tb_match)

        tb_layout.addStretch()
        self.tab_widget.addTab(tab_table, "对照表导入")

        layout.addWidget(self.tab_widget)

        # ── 底部：预览表格 + 执行按钮 ──
        preview_group = QGroupBox("预览")
        preview_layout = QVBoxLayout(preview_group)

        self.preview_table = QTableWidget()
        self.preview_table.setColumnCount(3)
        self.preview_table.setHorizontalHeaderLabels(["状态", "原文件名", "新文件名"])
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.preview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setMinimumHeight(200)
        preview_layout.addWidget(self.preview_table)

        btn_row = QHBoxLayout()
        self.btn_preview = QPushButton("🔄 预览")
        self.btn_preview.setMinimumHeight(36)
        self.btn_preview.clicked.connect(self._on_preview)

        self.btn_execute = QPushButton("▶ 执行重命名")
        self.btn_execute.setMinimumHeight(36)
        self.btn_execute.setEnabled(False)
        self.btn_execute.setStyleSheet(PRIMARY_BUTTON_STYLE)
        self.btn_execute.clicked.connect(self._on_execute)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumHeight(20)

        btn_row.addWidget(self.btn_preview)
        btn_row.addWidget(self.btn_execute)
        btn_row.addStretch()
        preview_layout.addLayout(btn_row)
        preview_layout.addWidget(self.progress_bar)

        layout.addWidget(preview_group, 1)

    # ── 公共方法 ──

    def set_folder_path(self, path: str) -> None:
        """由外部（测试）设置文件夹路径"""
        if self._busy:
            return
        self.edit_folder.setText(path)
        self._scan_files()

    # ── 内部方法 ──

    def _on_select_folder(self) -> None:
        if self._busy:
            return
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self.edit_folder.setText(folder)
            self._scan_files()

    def _scan_files(self) -> None:
        """在后台扫描文件，避免大文件夹卡住界面。"""
        if self._busy:
            return
        path = self.edit_folder.text()
        if not path:
            return
        include_subfolders = self.check_subfolders.isChecked()
        engine = self._engine
        self.status_message.emit("正在扫描文件夹...")

        def on_scanned(files: list) -> None:
            self._files = files
            self.label_file_count.setText(f"📊 {len(self._files)} 个文件")
            self._refresh_actions()
            self.status_message.emit(f"已扫描 {len(self._files)} 个文件")

        self._start_worker(
            lambda: engine.scan_folder(path, include_subfolders=include_subfolders),
            on_scanned,
            lambda message: QMessageBox.critical(self, "错误", f"扫描文件夹失败:\n{message}"),
        )

    def _on_folder_changed(self) -> None:
        if self._busy:
            return
        if self.edit_folder.text():
            self._scan_files()

    def _on_keyword_changed(self) -> None:
        find = self.edit_find.text()
        if find and self._files:
            count = sum(1 for f in self._files if find in f.filename)
            self.label_kw_match.setText(f"匹配到 {count} 个文件包含该关键字")
        else:
            self.label_kw_match.setText("")

    def _on_load_mapping(self) -> None:
        if self._busy:
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择对照表", "",
            "Excel/CSV 文件 (*.xlsx *.xls *.xlsm *.csv);;所有文件 (*)"
        )
        if file_path:
            self._load_mapping_file(file_path)

    def handle_dropped_file(self, path: str) -> None:
        """拖放文件:Excel/CSV 视为对照表；文件夹视为目标文件夹"""
        if self._busy:
            return
        if os.path.isdir(path):
            # 文件夹 → 目标文件夹
            self.edit_folder.setText(path)
            self._scan_files()
            return
        ext = os.path.splitext(path)[1].lower()
        if ext in (".xlsx", ".csv", ".xls", ".xlsm"):
            # 对照表
            self._load_mapping_file(path)
            return
        QMessageBox.information(self, "提示", "请拖入 Excel/CSV 对照表，或文件夹")

    def _load_mapping_file(self, file_path: str) -> None:
        """在后台读取对照表，主线程只负责刷新下拉框。"""
        if self._busy:
            return
        try:
            # sheet 选择控件必须在主线程操作，先把 sheet 名取好。
            from core.utils import find_best_sheet
            preferred = find_best_sheet(file_path)
            self.sheet_selector.set_file(file_path, preferred_sheet=preferred)
            sheet = self.sheet_selector.current_sheet() or None
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法读取对照表:\n{e}")
            return

        ext = os.path.splitext(file_path)[1].lower()

        def read_table():
            # worker 里只读文件，不碰下拉框。
            if ext == ".csv":
                return pd.read_csv(file_path, dtype=str)
            if sheet:
                return pd.read_excel(file_path, sheet_name=sheet, dtype=str)
            return pd.read_excel(file_path, dtype=str)

        self.status_message.emit(f"正在读取对照表: {os.path.basename(file_path)}")
        self._start_worker(
            read_table,
            lambda df: self._apply_mapping_table(file_path, df),
            lambda message: QMessageBox.critical(self, "错误", f"无法读取对照表:\n{message}"),
        )

    def _apply_mapping_table(self, file_path: str, df: pd.DataFrame) -> None:
        """主线程里把读到的对照表填进界面。"""
        self.edit_mapping_file.setText(file_path)
        self._mapping_df = df

        self.combo_old_col.clear()
        self.combo_new_col.clear()
        self.combo_old_col.addItems(df.columns.tolist())
        self.combo_new_col.addItems(df.columns.tolist())

        # 自动检测：含"原"的列作为原文件名列，含"新"的作为新文件名列
        for i, col in enumerate(df.columns):
            if "原" in str(col):
                self.combo_old_col.setCurrentIndex(i)
            if "新" in str(col):
                self.combo_new_col.setCurrentIndex(i)

        self.label_tb_match.setText(
            f"已加载 {len(df)} 条对照记录，请确认列映射"
        )
        self.status_message.emit(f"已加载对照表: {os.path.basename(file_path)}")
        self._refresh_actions()

    def _on_sheet_changed(self, sheet_name: str) -> None:
        """sheet 切换后重新加载数据"""
        if self._busy:
            return
        file_path = self.edit_mapping_file.text()
        if file_path and sheet_name:
            self._load_mapping_file(file_path)

    def _on_export_names(self) -> None:
        """导出当前文件夹中的文件名到 Excel 对照表模板"""
        if self._busy:
            return
        if not self._files:
            QMessageBox.warning(self, "提示", "请先选择文件夹")
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self, "导出文件名", "文件重命名对照表.xlsx",
            "Excel 文件 (*.xlsx *.xlsm)"
        )
        if not save_path:
            return

        try:
            df = pd.DataFrame({
                "原文件名": [f.filename for f in self._files],
                "新文件名": "",
            })
            df.to_excel(save_path, index=False)
            self.status_message.emit(f"已导出 {len(self._files)} 个文件名到: {os.path.basename(save_path)}")
            QMessageBox.information(
                self, "导出成功",
                f"已导出 {len(self._files)} 个文件名。\n\n"
                f"请在 Excel 中填写「新文件名」列，完成后重新导入。"
            )
        except Exception as e:
            QMessageBox.critical(self, "错误", f"导出失败:\n{e}")

    def _on_mapping_col_changed(self) -> None:
        if hasattr(self, "_mapping_df") and self.combo_old_col.currentText() and self.combo_new_col.currentText():
            old_col = self.combo_old_col.currentText()
            new_col = self.combo_new_col.currentText()
            df = self._mapping_df

            self._mapping_data = {}
            skipped = 0
            for _, row in df.iterrows():
                old_val = str(row[old_col]).strip() if pd.notna(row[old_col]) else ""
                new_val = str(row[new_col]).strip() if pd.notna(row[new_col]) else ""
                if old_val and new_val:
                    self._mapping_data[old_val] = new_val
                else:
                    skipped += 1

            total = len(self._mapping_data)
            msg = f"有效映射 {total} 条"
            if skipped > 0:
                msg += f"，跳过 {skipped} 条空值"
            self.label_tb_match.setText(msg)

    def _on_preview(self) -> None:
        if self._busy:
            return
        if not self._files:
            QMessageBox.warning(self, "提示", "请先选择文件夹")
            return

        current_tab = self.tab_widget.currentIndex()

        if current_tab == 0:
            find = self.edit_find.text()
            replace = self.edit_replace.text()
            if not find:
                QMessageBox.warning(self, "提示", "请输入查找关键字")
                return
            self._preview_items = self._engine.preview_keyword_replace(
                self._files, find, replace, self.check_first_only.isChecked()
            )
        else:
            if not self._mapping_data:
                QMessageBox.warning(self, "提示", "请先导入对照表并选择列映射")
                return
            self._preview_items = self._engine.preview_table_replace(
                self._files, self._mapping_data
            )

        self._populate_preview_table()
        self._refresh_actions()

        counts = self._count_statuses()
        self.status_message.emit(
            f"预览完成: ✅{counts['ok']} ⚠️{counts['unmatched']} "
            f"❌{counts['conflict']} ➖{counts['unchanged']}"
        )

    def _populate_preview_table(self) -> None:
        self.preview_table.setRowCount(len(self._preview_items))

        status_icons = {
            "ok": "✅",
            "unmatched": "⚠️",
            "conflict": "❌",
            "unchanged": "➖",
        }

        # 冲突行的语义红在循环外取一次色板即可：get_state_colors() 每次调用
        # 都会重新判断主题并构造新字典，放在循环里会随行数被重复调用 N 次。
        danger_fg = QColor(get_state_colors()["danger"][1])
        for row, item in enumerate(self._preview_items):
            icon = status_icons.get(item.status, "?")
            self.preview_table.setItem(row, 0, QTableWidgetItem(f"{icon} {item.status}"))
            self.preview_table.setItem(row, 1, QTableWidgetItem(item.old_name))
            self.preview_table.setItem(row, 2, QTableWidgetItem(item.new_name))

            if item.status == "conflict":
                # 语义红：标出匹配失败项。颜色取当前主题的 danger 字色，
                # 切主题后由 _on_theme_changed 重刷（见 __init__ 的订阅）。
                for col in range(3):
                    cell = self.preview_table.item(row, col)
                    if cell:
                        cell.setForeground(danger_fg)

    def _on_theme_changed(self, mode: ThemeMode) -> None:
        """主题切换后重新给冲突行上色。

        冲突行的语义红是「写进单元格的固定色」，切主题后不会自动跟随，
        所以这里按新主题的 danger 字色把已有冲突行整行 3 列重新刷一遍，
        否则暗色主题下会残留亮色的深红（对比度不够，看不清）。
        """
        danger_fg = QColor(get_state_colors()["danger"][1])
        for row, item in enumerate(self._preview_items):
            if item.status != "conflict":
                continue
            for col in range(self.preview_table.columnCount()):
                cell = self.preview_table.item(row, col)
                if cell is not None:
                    cell.setForeground(danger_fg)

    def _count_statuses(self) -> dict[str, int]:
        counts = {"ok": 0, "unmatched": 0, "conflict": 0, "unchanged": 0}
        for item in self._preview_items:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts

    def _on_execute(self) -> None:
        if self._busy or not self._preview_items:
            return

        counts = self._count_statuses()
        ok_count = counts["ok"]
        if ok_count == 0:
            QMessageBox.information(self, "提示", "没有可执行的重命名操作")
            return

        reply = QMessageBox.question(
            self, "确认执行",
            f"即将重命名 {ok_count} 个文件，确定执行？\n\n"
            f"此操作不可撤销，建议先备份文件夹。",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        # 预览项先复制一份，worker 里不再读界面。
        items = list(self._preview_items)
        engine = self._engine
        self._execute_ok = False
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(max(len(items), 1))
        self.progress_bar.setValue(0)

        def on_executed(result) -> None:
            self._execute_ok = True
            self.progress_bar.setValue(result.total)
            summary = (
                f"执行完成:\n"
                f"  成功: {result.success}\n"
                f"  失败: {result.failed}\n"
                f"  跳过: {result.skipped}"
            )
            if result.errors:
                summary += "\n\n错误详情:\n" + "\n".join(result.errors[:10])
                if len(result.errors) > 10:
                    summary += f"\n... 共 {len(result.errors)} 条错误"

            QMessageBox.information(self, "执行结果", summary)
            self.status_message.emit(
                f"重命名完成: {result.success} 成功, {result.failed} 失败, {result.skipped} 跳过"
            )

        def on_finished() -> None:
            self.progress_bar.setVisible(False)
            self.progress_bar.setMaximum(100)
            if self._execute_ok:
                self._execute_ok = False
                # 执行后重新扫描，更新文件数量。
                self._scan_files()

        self._start_worker(
            lambda: engine.execute(items, on_conflict="skip"),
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
        """按 busy 状态统一刷新按钮，避免漏恢复。"""
        busy = self._busy
        self.btn_select_folder.setEnabled(not busy)
        self.check_subfolders.setEnabled(not busy)
        self.btn_preview.setEnabled(not busy)
        self.btn_execute.setEnabled(not busy and bool(self._preview_items))
        self.btn_load_mapping.setEnabled(not busy)
        self.btn_export_names.setEnabled(not busy)
        self.combo_old_col.setEnabled(not busy)
        self.combo_new_col.setEnabled(not busy)
        self.sheet_selector.setEnabled(not busy)
