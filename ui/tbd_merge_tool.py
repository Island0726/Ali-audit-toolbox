"""TBD合并汇总 — UI 组件

功能：上传历次 TBD（已完成打标，支持 xlsx/csv）→ 检查表头/单据编号重复
     → 合并汇总 → 保存为 Excel 或 CSV
"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.tbd_merge_engine import TBDMergeEngine
from core.theme import make_card


class _MergeBridge(QObject):
    """后台线程合并，信号桥回主线程（worker 线程不触碰 UI 控件）"""
    log_line = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, engine, files, parent=None):
        super().__init__(parent)
        self._engine = engine
        self._files = files

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            # worker 线程收集日志字符串，通过信号回主线程
            def safe_log(msg):
                self.log_line.emit(msg)
            result = self._engine.check_and_merge(self._files, log=safe_log)
            self.done.emit(result)
        except Exception as e:
            self.failed.emit(str(e))


class TBDMergeTool(QWidget):
    """TBD合并汇总"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._engine = TBDMergeEngine()
        self._result = None
        self._tbd_files: list[str] = []
        self._bridge: _MergeBridge | None = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(8)

        # ── ① TBD 文件 ──
        file_box = make_card("① 历次 TBD 文件（已完成打标，支持 xlsx / csv）")
        file_layout = QVBoxLayout(file_box)
        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("➕ 添加 TBD 文件")
        self.btn_add.clicked.connect(self._add_files)
        self.btn_remove = QPushButton("🗑 移除选中")
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self._clear_files)
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_remove)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        file_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_list.setMinimumHeight(90)
        file_layout.addWidget(self.file_list)
        self.file_count = QLabel("已选 0 个文件")
        self.file_count.setStyleSheet("color: #888;")
        file_layout.addWidget(self.file_count)
        layout.addWidget(file_box)

        # ── ② 操作 ──
        btn_box = make_card("② 操作")
        btn_layout = QHBoxLayout(btn_box)
        self.btn_check = QPushButton("🔍 检查并合并")
        self.btn_check.clicked.connect(self._on_check_merge)
        self.btn_save_merged = QPushButton("💾 保存汇总文件")
        self.btn_save_merged.setEnabled(False)
        self.btn_save_merged.clicked.connect(self._on_save_merged)
        self.btn_export_tax = QPushButton("📊 导出税务四费表")
        self.btn_export_tax.setEnabled(False)
        self.btn_export_tax.clicked.connect(self._on_export_tax_fee)
        btn_layout.addWidget(self.btn_check)
        btn_layout.addWidget(self.btn_save_merged)
        btn_layout.addWidget(self.btn_export_tax)
        btn_layout.addStretch()
        layout.addWidget(btn_box)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        # ── ③ 日志 ──
        log_box = make_card("处理日志")
        log_layout = QVBoxLayout(log_box)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(150)
        log_layout.addWidget(self.log_text)
        layout.addWidget(log_box, 1)

    def handle_dropped_file(self, path: str) -> None:
        if path.lower().endswith(('.xlsx', '.xlsm', '.xls', '.csv')):
            if path not in self._tbd_files:
                self._tbd_files.append(path)
                self.file_list.addItem(path)
                self._update_count()
        else:
            QMessageBox.information(self, "提示", "请拖入 xlsx / csv 文件")

    # ── 内部方法 ──

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 TBD 文件", "",
            "Excel/CSV (*.xlsx *.xlsm *.xls *.csv);;所有文件 (*)")
        for p in paths:
            if p not in self._tbd_files:
                self._tbd_files.append(p)
                self.file_list.addItem(p)
        self._update_count()

    def _remove_selected(self):
        for item in self.file_list.selectedItems():
            row = self.file_list.row(item)
            self._tbd_files.pop(row)
            self.file_list.takeItem(row)
        self._update_count()

    def _clear_files(self):
        self._tbd_files.clear()
        self.file_list.clear()
        self._update_count()

    def _update_count(self):
        self.file_count.setText(f"已选 {len(self._tbd_files)} 个文件")

    def _append_log(self, msg):
        self.log_text.append(msg)
        self.log_text.verticalScrollBar().setValue(
            self.log_text.verticalScrollBar().maximum())

    def _on_check_merge(self):
        if not self._tbd_files:
            QMessageBox.warning(self, "提示", "请先添加 TBD 文件")
            return
        self.btn_check.setEnabled(False)
        self.btn_save_merged.setEnabled(False)
        self.btn_export_tax.setEnabled(False)
        self._result = None
        self.log_text.clear()
        self._append_log("正在检查并合并...")
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)

        # 用信号桥把结果带回主线程（弹窗必须在主线程）
        # 保存成员引用并传入文件快照，避免任务运行期间列表被界面修改
        bridge = _MergeBridge(self._engine, list(self._tbd_files), parent=self)
        self._bridge = bridge
        bridge.log_line.connect(self._append_log)
        bridge.done.connect(self._on_merge_done)
        bridge.failed.connect(self._on_merge_failed)
        bridge.start()

    def _on_merge_done(self, result):
        self.progress.setVisible(False)
        self.btn_check.setEnabled(True)
        self._result = result

        # 有异常（表头不一致/单据编号重复）→ 弹窗要求复核确认
        header_issues = [i for i in result.issues if i.issue_type == "header"]
        dup_nums = result.duplicated_numbers
        if header_issues or dup_nums:
            sections = []
            if header_issues:
                h_lines = "\n".join(f"• {i.file}: {i.detail}" for i in header_issues[:5])
                if len(header_issues) > 5:
                    h_lines += f"\n... 共 {len(header_issues)} 个文件表头不一致"
                sections.append(f"【表头不一致】\n{h_lines}")
            if dup_nums:
                shown = "、".join(dup_nums[:30])
                if len(dup_nums) > 30:
                    shown += f" 等共 {len(dup_nums)} 个"
                sections.append(f"【单据编号重复】共 {len(dup_nums)} 个:\n{shown}")

            reply = QMessageBox.warning(
                self, "需要复核确认",
                "检查发现以下问题:\n\n" + "\n\n".join(sections)
                + f"\n\n是否确认继续合并？（共 {result.total_rows} 行）",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                self._append_log("[❌] 用户取消合并")
                self._result = None
                self.btn_save_merged.setEnabled(False)
                self.btn_export_tax.setEnabled(False)
                self.status_message.emit("已取消合并")
                return

        self.btn_save_merged.setEnabled(True)
        self.btn_export_tax.setEnabled(True)
        self.status_message.emit(f"合并完成: {result.total_rows} 行")

    def _on_merge_failed(self, msg):
        self.progress.setVisible(False)
        self.btn_check.setEnabled(True)
        self.btn_save_merged.setEnabled(False)
        self.btn_export_tax.setEnabled(False)
        self._append_log(f"[❌] {msg}")
        QMessageBox.critical(self, "错误", msg)
        self.status_message.emit("合并失败")

    def _on_export_tax_fee(self):
        """从汇总后数据生成税务四费表（复用 tag_tbd 的公共函数）"""
        if self._result is None or self._result.merged_df is None:
            QMessageBox.warning(self, "提示", "请先执行检查并合并")
            return

        df = self._result.merged_df
        # 校验必需列：报表科目（旧名「打标」）、BS/PL、本币发生净额(借-贷)
        # 打标结果现在只有「报表科目」列，旧文件里是「打标」，两个都认
        tag_col = None
        for cand in ("报表科目", "打标"):
            if cand in df.columns:
                tag_col = cand
                break
        required = [c for c in (tag_col, "BS/PL", "本币发生净额(借-贷)") if c]
        missing = [c for c in required if c not in df.columns]
        if missing or not tag_col:
            missing = missing + (["报表科目"] if not tag_col else [])
            QMessageBox.warning(self, "提示", f"汇总数据缺少必需列 {missing}，无法生成税务四费表\n（请确认 TBD 文件已完成打标，需含「报表科目」列）")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "保存税务四费表", "税务四费表.xlsx", "Excel 文件 (*.xlsx)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".xlsx"

        try:
            from core.tbd_tagger import build_tax_fee_report, save_tax_fee_report
            pivot = build_tax_fee_report(df)
            if pivot.empty:
                QMessageBox.warning(self, "提示", "筛选后无数据（无 BS/PL=PL 且 报表科目∈四费的行）")
                return
            save_tax_fee_report(pivot, path, log=self._append_log)
            self._append_log(f"[✅] 税务四费表已保存: {path}")
            QMessageBox.information(self, "完成", f"税务四费表已保存:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"生成税务四费表失败:\n{e}")

    def _on_save_merged(self):
        if self._result is None or self._result.merged_df is None:
            QMessageBox.warning(self, "提示", "请先执行检查并合并")
            return

        # 先让用户输入文件名
        name, ok = QInputDialog.getText(
            self, "输入文件名",
            "汇总文件名（不含扩展名）:",
            text="TBD汇总"
        )
        if not ok or not name.strip():
            return
        filename = name.strip()

        path, selected_filter = QFileDialog.getSaveFileName(
            self, "保存汇总文件", f"{filename}.xlsx",
            "Excel 文件 (*.xlsx);;CSV 文件 (*.csv)")
        if not path:
            return
        # 用户没写扩展名时，按选择的过滤类型补全
        if not os.path.splitext(path)[1]:
            if "CSV" in selected_filter:
                path += ".csv"
            else:
                path += ".xlsx"
        try:
            self._engine.merge_to_file(self._result, path)
            self._append_log(f"[✅] 汇总文件已保存: {path}")
            QMessageBox.information(self, "完成", f"已保存 {self._result.total_rows} 行到:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "错误", str(e))
