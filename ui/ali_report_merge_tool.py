"""阿里报表汇总 — UI 组件

功能：把一个目录下各 OU（公司）的财务报表横向汇总成一张总表。

用法：
  ① 选择存放各 OU 报表的文件夹（里面是 {OU编号}-{期间}.xlsx）
  ② 填合并后 OU 编号与会计期间（期间由用户自行输入）
  ③ 选择输出路径（默认文件名 {ou}_{期间}汇总报表.xlsx）
  ④ 点开始汇总

产出：一个 xlsx，含 BS 期末数 / BS 年初数 / PL 本年累计数 /
     销售费用 / 管理费用 / 研发费用（本年累计数）/ TB（上下汇总）。
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.ali_report_merge import (
    ReportMergeError,
    default_output_filename,
    merge_reports,
)
from core.theme import make_card


class _MergeBridge(QObject):
    """后台线程跑合并，信号桥回主线程（worker 线程不碰 UI 控件）"""
    log_line = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, folder: Path, output_path: Path, ou_name: str,
                 period: str = "", parent=None):
        super().__init__(parent)
        self._folder = folder
        self._output = output_path
        self._ou_name = ou_name
        self._period = period
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def request_stop(self):
        self._stop.set()

    def _run(self):
        try:
            def safe_log(msg):
                self.log_line.emit(msg)

            def safe_progress(pct, msg):
                self.log_line.emit(f"[进度 {pct}%] {msg}")

            stats = merge_reports(
                self._folder, self._output, self._ou_name, self._period,
                log=safe_log, progress=safe_progress, stop_event=self._stop,
            )
            self.done.emit(stats)
        except ReportMergeError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"发生未预期错误：{e}")


class AliReportMergeTool(QWidget):
    """阿里报表汇总"""

    status_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._bridge = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        # ① 源文件夹
        src_box = make_card("① 源数据文件夹（各 OU 的 {OU编号}-{期间}.xlsx）")
        src_layout = QVBoxLayout(src_box)
        self.src_edit = QLineEdit()
        self.src_edit.setPlaceholderText("选择存放各 OU 报表的文件夹...")
        self.src_edit.setReadOnly(True)
        btn_src = QPushButton("📂 选择文件夹")
        btn_src.clicked.connect(self._on_browse_src)
        row = QHBoxLayout()
        row.addWidget(self.src_edit, 1)
        row.addWidget(btn_src)
        src_layout.addLayout(row)
        self.src_count = QLabel("未选择")
        self.src_count.setStyleSheet("color:#888;")
        src_layout.addWidget(self.src_count)
        layout.addWidget(src_box)

        # ② 汇总后 OU 编号（用户输入，用于 sheet 命名）
        ou_box = make_card("② 汇总后 OU 编号（{ou}，用于 sheet 命名）")
        ou_layout = QVBoxLayout(ou_box)
        self.ou_edit = QLineEdit()
        self.ou_edit.setPlaceholderText("如：TT2汇总（输出 sheet 会叫 TT2汇总-BS、TT2汇总-PL、TT2汇总-TB 等）")
        ou_layout.addWidget(self.ou_edit)
        layout.addWidget(ou_box)

        # ③ 会计期间（用户自行输入，写进表头「本期：」和默认文件名）
        period_box = make_card("③ 会计期间（{期间}，用户自行输入）")
        period_layout = QVBoxLayout(period_box)
        self.period_edit = QLineEdit()
        self.period_edit.setPlaceholderText("如：202611（写入各表「本期：」行和默认文件名）")
        period_layout.addWidget(self.period_edit)
        layout.addWidget(period_box)

        # ④ 输出路径与文件名（默认 {ou}_{期间}汇总报表.xlsx）
        out_box = make_card("④ 输出文件（默认文件名 {ou}_{期间}汇总报表.xlsx）")
        out_layout = QVBoxLayout(out_box)
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("选择结果保存位置与文件名...")
        self.out_edit.setReadOnly(True)
        btn_out = QPushButton("💾 选择保存路径")
        btn_out.clicked.connect(self._on_browse_out)
        row2 = QHBoxLayout()
        row2.addWidget(self.out_edit, 1)
        row2.addWidget(btn_out)
        out_layout.addLayout(row2)
        layout.addWidget(out_box)

        # ⑤ 操作区
        act_box = make_card("⑤ 开始汇总")
        act_layout = QVBoxLayout(act_box)
        btn_row = QHBoxLayout()
        self.btn_run = QPushButton("▶ 开始汇总")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self._on_run)
        self.btn_stop = QPushButton("⏹ 停止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop)
        btn_row.addWidget(self.btn_run)
        btn_row.addWidget(self.btn_stop)
        btn_row.addStretch(1)
        act_layout.addLayout(btn_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        act_layout.addWidget(self.progress)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(200)
        act_layout.addWidget(self.log_text)
        layout.addWidget(act_box)

    def _on_browse_src(self):
        if self._busy:
            return
        path = QFileDialog.getExistingDirectory(self, "选择源数据文件夹")
        if path:
            self.src_edit.setText(path)
            n = len(list(Path(path).glob("*.xlsx")))
            self.src_count.setText(f"该目录下共有 {n} 个 xlsx 文件")

    def _default_filename(self) -> str:
        """默认导出文件名：{ou}_{期间}汇总报表.xlsx（ou/期间由用户填）"""
        return default_output_filename(
            self.ou_edit.text().strip(), self.period_edit.text().strip())

    def _on_browse_out(self):
        if self._busy:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "选择保存路径", self._default_filename(), "Excel 文件 (*.xlsx)")
        if path:
            if not path.lower().endswith(".xlsx"):
                path += ".xlsx"
            self.out_edit.setText(path)

    def _on_run(self):
        if self._busy:
            return
        src = self.src_edit.text().strip()
        ou_name = self.ou_edit.text().strip()
        period = self.period_edit.text().strip()
        out = self.out_edit.text().strip()
        if not src:
            QMessageBox.warning(self, "提示", "请先选择源数据文件夹")
            return
        if not ou_name:
            QMessageBox.warning(self, "提示", "请先填写汇总后 OU 编号（{ou}），用于 sheet 命名")
            return
        if not period:
            QMessageBox.warning(self, "提示", "请先填写会计期间（{期间}），如 202611")
            return
        if not out:
            QMessageBox.warning(self, "提示", "请先选择输出路径与文件名")
            return

        self._set_busy(True)
        self.log_text.clear()
        self.progress.setValue(0)
        self._append_log(f"[开始] 源目录：{src}")
        self._append_log(f"[开始] 汇总后 OU 编号：{ou_name}")
        self._append_log(f"[开始] 会计期间：{period}")
        self._append_log(f"[开始] 输出：{out}")

        self._bridge = _MergeBridge(Path(src), Path(out), ou_name, period, self)
        self._bridge.log_line.connect(self._append_log)
        self._bridge.done.connect(self._on_done)
        self._bridge.failed.connect(self._on_failed)
        self._bridge.start()

    def _on_stop(self):
        if self._bridge is not None:
            self._bridge.request_stop()
            self._append_log("[警告] 已请求停止，正在结束当前步骤...")

    def _on_done(self, stats):
        self._set_busy(False)
        self.progress.setValue(100)
        self._append_log(f"[完成] 共汇总 {stats.ou_count} 个 OU，已保存：{stats.output_path}")
        if stats.skipped_files:
            self._append_log(f"[提示] 跳过 {len(stats.skipped_files)} 个文件")
        if stats.warnings:
            self._append_log(f"[提示] 共 {len(stats.warnings)} 条警告，请查看上方日志")
        self.status_message.emit(f"汇总完成：{stats.ou_count} 个 OU")
        QMessageBox.information(self, "完成", f"汇总完成！\n\n结果保存在：\n{stats.output_path}")

    def _on_failed(self, msg):
        self._set_busy(False)
        self._append_log(f"[❌] {msg}")
        QMessageBox.critical(self, "汇总失败", msg)
        self.status_message.emit("汇总失败")

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.btn_run.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)

    def _append_log(self, msg: str):
        self.log_text.append(msg)
        sb = self.log_text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def handle_dropped_file(self, path: str) -> None:
        """支持拖入文件夹：直接当源目录"""
        p = Path(path)
        if p.is_dir():
            self.src_edit.setText(str(p))
            n = len(list(p.glob("*.xlsx")))
            self.src_count.setText(f"该目录下共有 {n} 个 xlsx 文件")
