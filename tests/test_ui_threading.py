"""P1-1：四个工具的耗时操作必须放到后台线程，界面不能假死。

这里不追求覆盖所有业务分支，只验证线程边界：
1. 调用耗时入口后立刻返回，主线程可以继续处理事件；
2. 任务运行期间触发按钮被禁用，结束后恢复；
3. 运行期间拖放/加载入口不会重复触发第二个任务。
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pandas as pd
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QLineEdit, QMessageBox


@pytest.fixture(autouse=True)
def silent_message_boxes(monkeypatch):
    """测试里不弹窗，避免 QMessageBox 卡住 pytest。"""
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.Yes)


def wait_until(predicate, timeout=5.0):
    """转动 Qt 事件循环，直到条件成立或超时。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def make_slow_function(delay=0.35, result=None, calls=None):
    """构造一个慢函数，用来模拟读大文件、扫描大目录。"""

    def slow(*args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        time.sleep(delay)
        return result

    return slow


class TestLinkToolThreading:
    def test_scan_returns_immediately_and_restores_button(self, qapp, monkeypatch):
        from ui.link_tool import LinkTool

        tool = LinkTool()
        tool._files = ["dummy.xlsx"]
        slow = make_slow_function(result={})
        monkeypatch.setattr(tool._engine, "extract_links", slow)

        started = time.monotonic()
        tool._on_scan()
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "扫描入口不应在主线程等扫描完成"
        assert not tool.btn_scan.isEnabled(), "扫描期间必须禁用扫描按钮"
        assert not tool.btn_execute.isEnabled(), "扫描期间不能执行替换"

        # busy 状态下拖入文件夹不应再启动一次扫描
        old_files = tool._files
        tool.handle_dropped_file("/tmp")
        assert tool._files is old_files

        assert wait_until(lambda: not tool._busy), "扫描任务应在超时前结束"
        assert tool.btn_scan.isEnabled()
        assert tool.btn_scan.text() == "🔍 扫描外部链接"

    def test_execute_returns_immediately_and_restores_button(self, qapp, monkeypatch):
        from core.link_engine import LinkInfo
        from ui.link_tool import LinkTool

        tool = LinkTool()
        # 直接构造一条“断开链接”的界面状态，绕开真实 Excel。
        tool._links = {"https://old.example.com/a.xlsx": LinkInfo("https://old.example.com/a.xlsx")}
        tool._radio_groups = [SimpleNamespace(value=lambda: 1)]
        tool._edit_replacements = [QLineEdit()]
        result = SimpleNamespace(replaced=0, broken=1, failed=0, errors=[])
        monkeypatch.setattr(tool._engine, "execute", make_slow_function(result=result))

        started = time.monotonic()
        tool._on_execute()
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "执行替换不应在主线程等文件写完"
        assert not tool.btn_execute.isEnabled(), "执行期间必须禁用执行按钮"
        assert not tool.btn_scan.isEnabled(), "执行期间不能重新扫描"

        assert wait_until(lambda: not tool._busy), "执行任务应在超时前结束"
        assert tool.btn_execute.isEnabled()


class TestRenameToolThreading:
    def test_scan_returns_immediately_and_blocks_duplicate_drop(self, qapp, tmp_path, monkeypatch):
        from core.rename_engine import FileInfo
        from ui.rename_tool import RenameTool

        tool = RenameTool()
        file_info = FileInfo(str(tmp_path / "a.txt"), "a.txt", False)
        monkeypatch.setattr(
            tool._engine, "scan_folder",
            make_slow_function(result=[file_info]),
        )

        started = time.monotonic()
        tool.set_folder_path(str(tmp_path))
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "扫描文件夹不应阻塞主线程"
        assert not tool.btn_select_folder.isEnabled()
        assert not tool.check_subfolders.isEnabled()
        assert not tool.btn_preview.isEnabled(), "扫描期间不能预览"

        other = tmp_path / "other"
        other.mkdir()
        old_folder = tool.edit_folder.text()
        tool.handle_dropped_file(str(other))
        assert tool.edit_folder.text() == old_folder, "busy 时拖放不能切换文件夹"

        assert wait_until(lambda: not tool._busy), "扫描任务应在超时前结束"
        assert "1" in tool.label_file_count.text()
        assert tool.btn_select_folder.isEnabled()
        assert tool.check_subfolders.isEnabled()
        assert tool.btn_preview.isEnabled()

    def test_mapping_load_returns_immediately_and_does_not_duplicate(
        self, qapp, tmp_path, monkeypatch
    ):
        import ui.rename_tool as rename_module
        from ui.rename_tool import RenameTool

        csv_path = tmp_path / "mapping.csv"
        csv_path.write_text("原文件名,新文件名\na.txt,b.txt\n", encoding="utf-8")
        calls = []
        frame = pd.DataFrame({"原文件名": ["a.txt"], "新文件名": ["b.txt"]})
        monkeypatch.setattr(
            rename_module.pd, "read_csv",
            make_slow_function(result=frame, calls=calls),
        )

        tool = RenameTool()
        started = time.monotonic()
        tool._load_mapping_file(str(csv_path))
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "读取对照表不应阻塞主线程"
        assert not tool.btn_load_mapping.isEnabled()
        assert wait_until(lambda: len(calls) == 1), "后台读取应已开始"
        # busy 时再拖入同一个文件，不能再发起一次读取
        tool.handle_dropped_file(str(csv_path))
        assert len(calls) == 1, "busy 状态下加载入口必须忽略重复请求"

        assert wait_until(lambda: not tool._busy), "对照表加载应在超时前结束"
        assert tool.combo_old_col.count() == 2
        assert tool.combo_new_col.count() == 2
        assert tool.btn_load_mapping.isEnabled()

    def test_execute_returns_immediately_and_restores_button(self, qapp, tmp_path, monkeypatch):
        from core.rename_engine import RenamePreviewItem, RenameResult
        from ui.rename_tool import RenameTool

        tool = RenameTool()
        old_path = tmp_path / "a.txt"
        old_path.write_text("x", encoding="utf-8")
        tool._preview_items = [
            RenamePreviewItem("ok", "a.txt", "b.txt", str(old_path), str(tmp_path / "b.txt"))
        ]
        # 执行结束后不真的再扫描目录
        monkeypatch.setattr(tool, "_scan_files", lambda: None)
        monkeypatch.setattr(
            tool._engine, "execute",
            make_slow_function(result=RenameResult(total=1, success=1)),
        )

        started = time.monotonic()
        tool._on_execute()
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "批量重命名不应阻塞主线程"
        assert not tool.btn_execute.isEnabled()
        assert wait_until(lambda: not tool._busy), "重命名任务应在超时前结束"
        assert tool.btn_execute.isEnabled()


class TestBankflowToolThreading:
    def test_run_loads_and_calculates_in_worker(self, qapp, monkeypatch):
        import ui.bankflow_tool as bankflow_module
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        # 把必填配置直接写到界面控件里，保证 _collect_config 能通过校验。
        gl_cols = ["日期", "凭证号", "科目代码", "借方金额", "贷方金额"]
        for field, col in zip(
            ["日期列", "凭证号列", "科目代码列", "借方金额列", "贷方金额列"], gl_cols
        ):
            tool.gl_mappers[field].set_columns(gl_cols)
            tool.gl_mappers[field].set_value(col)
        bank_cols = ["日期", "收入金额", "支出金额"]
        for field, col in zip(["日期列", "收入金额列", "支出金额列"], bank_cols):
            tool.bank_mappers[field].set_columns(bank_cols)
            tool.bank_mappers[field].set_value(col)
        tool.gl_path.setText("gl.xlsx")
        tool.bank_path.setText("bank.xlsx")
        tool.gl_bank_subjects.setText("1002")

        gl_calls, bank_calls, engine_calls = [], [], []

        class FakeGLProcessor:
            warnings: list[str] = []

            def __init__(self, _config):
                pass

            def load(self):
                gl_calls.append(True)
                time.sleep(0.35)
                return pd.DataFrame({"__partner__": ["客户甲"]})

        class FakeBankProcessor:
            warnings: list[str] = []

            def __init__(self, _config):
                pass

            def load(self):
                bank_calls.append(True)
                time.sleep(0.35)
                return pd.DataFrame({"__bank_partner__": ["客户甲"]})

        class FakeEngine:
            warnings: list[str] = []
            l_stats: dict = {}

            def __init__(self, _bank, _gl, gl_cfg=None, bank_cfg=None):
                pass

            def run(self):
                engine_calls.append(True)
                time.sleep(0.15)
                return (
                    pd.DataFrame(),
                    pd.DataFrame({"核对状态": ["已匹配"], "摘要": ["测试"]}),
                )

        monkeypatch.setattr(bankflow_module, "GLProcessor", FakeGLProcessor)
        monkeypatch.setattr(bankflow_module, "BankProcessor", FakeBankProcessor)
        monkeypatch.setattr(bankflow_module, "ReconciliationEngine", FakeEngine)

        started = time.monotonic()
        tool._on_run()
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "读取序时账/流水不应阻塞主线程"
        assert not tool.btn_run.isEnabled(), "核对期间必须禁用开始按钮"
        assert not tool.btn_save.isEnabled(), "核对期间不能保存"

        # busy 状态下拖放文件不能重新加载数据
        load_calls = []
        monkeypatch.setattr(tool, "_load_at", lambda *args: load_calls.append(args))
        tool.handle_dropped_file("another.xlsx")
        assert not load_calls, "busy 状态下拖放入口必须忽略请求"

        assert wait_until(lambda: not tool._busy), "核对任务应在超时前结束"
        assert gl_calls and bank_calls and engine_calls
        assert tool.btn_run.isEnabled()
        assert tool.btn_save.isEnabled(), "核对完成后应恢复保存按钮"


class TestAliJournalToolThreading:
    def test_counterpart_calculation_runs_in_worker(self, qapp, monkeypatch):
        import ui.ali_journal_tool as ali_module
        from ui.ali_journal_tool import AliCounterpartTool

        tool = AliCounterpartTool()
        tool._df = pd.DataFrame({"日期": ["2024-01-01"]})
        # 下拉框只要都有值即可，真正的匹配函数已被替换。
        for combo in tool.mappers.values():
            combo.clear()
            combo.addItem("日期")
            combo.setCurrentIndex(0)

        calls = []

        def fake_add_counterpart(df, log, mapping):
            calls.append(True)
            log("模拟计算日志")
            time.sleep(0.35)
            result = df.copy()
            result["对方科目"] = "管理费用"
            return result

        monkeypatch.setattr(ali_module, "add_counterpart_account", fake_add_counterpart)

        started = time.monotonic()
        tool._on_run()
        elapsed = time.monotonic() - started

        assert elapsed < 0.25, "计算对方科目不应阻塞主线程"
        assert not tool.btn_run.isEnabled(), "计算期间必须禁用开始按钮"
        assert not tool.btn_save.isEnabled(), "计算期间不能保存"

        # busy 状态下拖放文件不能覆盖当前数据
        old_df = tool._df
        tool.handle_dropped_file("/tmp/another.xlsx")
        assert tool._df is old_df

        assert wait_until(lambda: not tool._busy), "计算任务应在超时前结束"
        assert calls
        assert tool.btn_run.isEnabled()
        assert tool.btn_save.isEnabled()
        assert "对方科目" in tool._result_df.columns
