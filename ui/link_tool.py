"""外部链接提取替换 — UI 组件"""
from __future__ import annotations

import os
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QFileDialog, QCheckBox, QProgressBar, QMessageBox,
    QGroupBox, QButtonGroup, QRadioButton, QSplitter, QFrame,
)
from PySide6.QtCore import Qt, Signal

from core.link_engine import LinkEngine, LinkInfo


class RadioGroup(QWidget):
    """替换/断开 单选组"""

    value_changed = Signal(int)  # 0=替换, 1=断开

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

    def set_value(self, v: int) -> None:
        btn = self._group.button(v)
        if btn:
            btn.setChecked(True)


class LinkTool(QWidget):
    """外部链接提取替换工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = LinkEngine()
        self._files: list[str] = []
        self._links: dict[str, LinkInfo] = {}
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
        self.btn_scan.setStyleSheet("""
            QPushButton:enabled {
                background-color: #007AFF; color: white; font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:disabled {
                background-color: #ccc; color: #888;
                border-radius: 6px;
            }
        """)
        self.label_scan_result = QLabel("")
        self.label_scan_result.setStyleSheet("color: gray;")
        scan_row.addWidget(self.btn_scan)
        scan_row.addWidget(self.label_scan_result)
        scan_row.addStretch()
        layout.addLayout(scan_row)

        # ── 上下分栏：链接列表 + 影响范围 ──
        splitter = QSplitter(Qt.Vertical)

        # 上部：链接列表
        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)

        top_label = QLabel("外部链接列表（去重），请选择操作并填写新链接：")
        top_label.setStyleSheet("font-weight: bold; color: #1d1d1f;")
        top_layout.addWidget(top_label)

        self.link_table = QTableWidget()
        self.link_table.setColumnCount(4)
        self.link_table.setHorizontalHeaderLabels(["原外部链接", "类型", "操作", "替换为"])
        self.link_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.link_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.link_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.link_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.link_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.link_table.setAlternatingRowColors(True)
        self.link_table.setMinimumHeight(150)
        top_layout.addWidget(self.link_table)

        splitter.addWidget(top_widget)

        # 下部：影响范围
        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(0, 0, 0, 0)

        impact_label = QLabel("影响范围预览（选中上方某条链接后显示）：")
        impact_label.setStyleSheet("font-weight: bold; color: #1d1d1f;")
        bottom_layout.addWidget(impact_label)

        self.impact_table = QTableWidget()
        self.impact_table.setColumnCount(4)
        self.impact_table.setHorizontalHeaderLabels(["文件", "工作表", "单元格", "类型"])
        self.impact_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.impact_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.impact_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.impact_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.impact_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.impact_table.setAlternatingRowColors(True)
        self.impact_table.setMinimumHeight(100)
        bottom_layout.addWidget(self.impact_table)

        splitter.addWidget(bottom_widget)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        # ── 底部按钮 ──
        btn_row = QHBoxLayout()
        self.btn_execute = QPushButton("▶ 执行替换")
        self.btn_execute.setMinimumHeight(36)
        self.btn_execute.setEnabled(False)
        self.btn_execute.setStyleSheet("""
            QPushButton:enabled {
                background-color: #007AFF; color: white; font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:disabled {
                background-color: #ccc; color: #888;
                border-radius: 6px;
            }
        """)
        self.btn_execute.clicked.connect(self._on_execute)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumHeight(20)

        btn_row.addStretch()
        btn_row.addWidget(self.btn_execute)
        layout.addLayout(btn_row)
        layout.addWidget(self.progress_bar)

        # 选中链接行时更新影响范围
        self.link_table.itemSelectionChanged.connect(self._on_link_selected)

    # ── 公共方法 ──

    def set_folder_path(self, path: str) -> None:
        self.edit_folder.setText(path)
        self._scan_files()

    # ── 内部方法 ──

    def _on_select_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self.edit_folder.setText(folder)
            self._scan_files()

    def _scan_files(self) -> None:
        path = self.edit_folder.text()
        if not path:
            return
        try:
            self._files = self._engine.scan_folder(
                path, include_subfolders=self.check_subfolders.isChecked()
            )
            self.label_file_count.setText(f"📊 {len(self._files)} 个 Excel 文件")
            self.btn_scan.setEnabled(len(self._files) > 0)
            self.status_message.emit(f"已找到 {len(self._files)} 个 Excel 文件")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"扫描文件夹失败:\n{e}")

    def _on_scan(self) -> None:
        if not self._files:
            return

        self.btn_scan.setEnabled(False)
        self.btn_scan.setText("扫描中...")
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(0)  # 不确定进度
        self.status_message.emit("正在扫描外部链接...")
        # 强制刷新 UI
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()

        try:
            self._links = self._engine.extract_links(self._files)
            self._populate_link_table()

            total_links = len(self._links)
            total_occurrences = sum(len(li.occurrences) for li in self._links.values())
            self.label_scan_result.setText(
                f"找到 {total_links} 条唯外部链接，共 {total_occurrences} 处引用"
            )
            self.btn_execute.setEnabled(total_links > 0)
            self.status_message.emit(f"扫描完成: {total_links} 条链接, {total_occurrences} 处引用")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"扫描失败:\n{e}")
        finally:
            self.btn_scan.setText("🔍 扫描外部链接")
            self.btn_scan.setEnabled(True)
            self.progress_bar.setVisible(False)
            self.progress_bar.setMaximum(100)

    def _populate_link_table(self) -> None:
        self.link_table.setRowCount(len(self._links))
        self._radio_groups: list[RadioGroup] = []
        self._edit_replacements: list[QLineEdit] = []

        for row, (link, info) in enumerate(self._links.items()):
            # 原链接
            self.link_table.setItem(row, 0, QTableWidgetItem(link))

            # 类型
            parts = []
            if info.formula_count:
                parts.append(f"公式×{info.formula_count}")
            if info.hyperlink_count:
                parts.append(f"超链接×{info.hyperlink_count}")
            self.link_table.setItem(row, 1, QTableWidgetItem(" + ".join(parts)))

            # 操作（替换/断开）
            rg = RadioGroup()
            rg.value_changed.connect(lambda v, r=row: self._on_operation_changed(r, v))
            self.link_table.setCellWidget(row, 2, rg)
            self._radio_groups.append(rg)

            # 替换为
            edit = QLineEdit()
            edit.setPlaceholderText("输入新链接...")
            self.link_table.setCellWidget(row, 3, edit)
            self._edit_replacements.append(edit)

        self.link_table.resizeRowsToContents()

    def _on_operation_changed(self, row: int, value: int) -> None:
        """切换替换/断开时，启用/禁用输入框"""
        edit = self._edit_replacements[row]
        if value == 1:  # 断开
            edit.setEnabled(False)
            edit.setPlaceholderText("断开模式，不需填写")
            edit.setStyleSheet("background-color: #f0f0f0; color: #999;")
        else:  # 替换
            edit.setEnabled(True)
            edit.setPlaceholderText("输入新链接...")
            edit.setStyleSheet("")

    def _on_link_selected(self) -> None:
        """选中链接时更新影响范围表"""
        rows = set(item.row() for item in self.link_table.selectedItems())
        if not rows:
            self.impact_table.setRowCount(0)
            return

        link_keys = list(self._links.keys())
        total = 0
        for row in rows:
            if row < len(link_keys):
                total += len(self._links[link_keys[row]].occurrences)

        self.impact_table.setRowCount(total)
        idx = 0
        for row in sorted(rows):
            if row >= len(link_keys):
                continue
            info = self._links[link_keys[row]]
            for occ in info.occurrences:
                self.impact_table.setItem(idx, 0,
                    QTableWidgetItem(os.path.basename(occ.file_path)))
                self.impact_table.setItem(idx, 1,
                    QTableWidgetItem(occ.sheet_name))
                self.impact_table.setItem(idx, 2,
                    QTableWidgetItem(occ.cell_ref))
                self.impact_table.setItem(idx, 3,
                    QTableWidgetItem(occ.link_type))
                idx += 1

    def _on_execute(self) -> None:
        replacements: dict[str, str] = {}
        breaks: set[str] = set()

        link_keys = list(self._links.keys())
        for row, key in enumerate(link_keys):
            rg = self._radio_groups[row]
            if rg.value() == 0:  # 替换
                new_val = self._edit_replacements[row].text().strip()
                if new_val:
                    replacements[key] = new_val
            else:  # 断开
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

        self.btn_execute.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(len(self._files))
        self.progress_bar.setValue(0)
        self.status_message.emit("正在执行...")

        result = self._engine.execute(self._files, replacements, breaks)

        self.progress_bar.setValue(len(self._files))
        self.progress_bar.setVisible(False)
        self.btn_execute.setEnabled(True)

        summary = (
            f"执行完成:\n"
            f"  替换: {result.replaced} 处\n"
            f"  断开: {result.broken} 处\n"
            f"  失败: {result.failed}"
        )
        if result.errors:
            summary += f"\n\n错误详情:\n" + "\n".join(result.errors[:10])
            if len(result.errors) > 10:
                summary += f"\n... 共 {len(result.errors)} 条错误"

        QMessageBox.information(self, "执行结果", summary)
        self.status_message.emit(
            f"替换完成: {result.replaced} 替换, {result.broken} 断开, {result.failed} 失败"
        )

        # 重新扫描以刷新
        self._on_scan()
