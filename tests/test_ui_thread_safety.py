"""四个界面修复点的线程安全与查询回归测试。"""
from __future__ import annotations

import threading
import time

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox


def wait_until(predicate, timeout=5.0):
    """转动 Qt 事件循环并有限等待，避免后台信号一直留在队列里。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    QApplication.processEvents()
    assert predicate(), "等待后台任务超时"


def test_journal_combo_population_and_mapping_are_debounced(qapp, monkeypatch):
    """批量填充不重复重算，连续列变化只在防抖结束后预览一次。"""
    from ui.journal_tool import JournalTool

    refresh_calls = []
    monkeypatch.setattr(JournalTool, "_refresh_preview", lambda self: refresh_calls.append(1))
    tool = JournalTool()
    tool._journal_df = pd.DataFrame({
        "日期": ["2025-01-01"],
        "凭证号": ["记-1"],
        "科目代码": ["1001"],
        "科目名称": ["库存现金"],
        "借方金额": [1],
        "贷方金额": [0],
    })
    tool._balance_df = pd.DataFrame({"科目代码": ["1001"], "科目名称": ["库存现金"]})

    tool._populate_journal_combos()
    tool._on_mapping_changed()
    tool.combo_date.setCurrentIndex(0)
    tool.combo_date.setCurrentIndex(1)

    assert refresh_calls == [], "填充和连续修改期间不应立即全量重算"
    wait_until(lambda: len(refresh_calls) == 1, timeout=1.0)
    time.sleep(0.35)
    QApplication.processEvents()
    assert len(refresh_calls) == 1
    tool._mapping_debounce.stop()
    tool.deleteLater()


def test_merge_bridge_is_owned_and_uses_file_snapshot(qapp, monkeypatch):
    """合并桥由工具持有，不保存主线程回调，也不共享可变文件列表。"""
    from ui.tbd_merge_tool import TBDMergeTool, _MergeBridge

    monkeypatch.setattr(_MergeBridge, "start", lambda self: None)
    tool = TBDMergeTool()
    tool._tbd_files = ["a.xlsx", "b.xlsx"]

    tool._on_check_merge()

    bridge = tool._bridge
    assert bridge.parent() is tool
    assert not hasattr(bridge, "_log")
    assert bridge._files == ["a.xlsx", "b.xlsx"]
    assert bridge._files is not tool._tbd_files
    tool._tbd_files.pop()
    assert bridge._files == ["a.xlsx", "b.xlsx"]
    tool.deleteLater()


def test_aging_jobs_remove_event_filter_and_worker_has_no_parent(qapp, monkeypatch):
    """连续任务不会累积事件过滤器，worker 只由 finish 负责释放。"""
    import ui.aging_tool as aging_module

    created_parents = []
    original_worker = aging_module.AgingWorker

    class RecordingWorker(original_worker):
        def __init__(self, operation, parent=None):
            super().__init__(operation, parent)
            created_parents.append(self.parent())

    class TrackingAgingTool(aging_module.AgingTool):
        def __init__(self):
            self.filter_installs = 0
            self.filter_removals = 0
            super().__init__()

        def installEventFilter(self, obj):
            self.filter_installs += 1
            return super().installEventFilter(obj)

        def removeEventFilter(self, obj):
            self.filter_removals += 1
            return super().removeEventFilter(obj)

    monkeypatch.setattr(aging_module, "AgingWorker", RecordingWorker)
    tool = TrackingAgingTool()
    results = []
    for expected in ("第一次", "第二次"):
        tool._start_job(lambda value=expected: value, results.append)
        wait_until(lambda: not tool._busy)

    assert results == ["第一次", "第二次"]
    assert tool.filter_installs == 2
    assert tool.filter_removals == 2
    assert created_parents == [None, None]
    tool.deleteLater()


class RecordingDBConnector:
    """记录 SQL 和查询线程的数据库最小替身。"""

    def __init__(self):
        self.queries = []
        self.query_threads = []

    def query(self, sql):
        self.queries.append(sql)
        self.query_threads.append(threading.current_thread())
        # 模拟耗时查询，确认加载方法不会等待后台任务结束
        time.sleep(0.05)
        return pd.DataFrame({
            "日期": ["2025-01-01"],
            "凭证号": ["记-1"],
            "借方金额": ["100"],
            "贷方金额": ["0"],
        })


def make_sample_tool(connector):
    """构造带假数据库连接的抽查工具。"""
    from ui.sample_tool import SampleTool

    tool = SampleTool()
    tool._db_conn = connector
    tool.db_database.setText("审计库")
    tool.db_table.addItem("序时账")
    tool.db_table.setCurrentText("序时账")
    tool.btn_db_load.setEnabled(True)
    return tool


def test_database_load_selects_only_mapped_columns_in_worker(qapp):
    """数据库只读取已映射列，降低上限，并且查询不占用 GUI 线程。"""
    from ui.sample_tool import DB_LOAD_LIMIT

    connector = RecordingDBConnector()
    tool = make_sample_tool(connector)
    tool._populate_column_combos(pd.DataFrame(columns=[
        "日期", "凭证号", "科目代码", "科目名称", "摘要", "借方金额", "贷方金额",
    ]))
    tool.mappers["日期列"].setCurrentText("日期")
    tool.mappers["借方金额列"].setCurrentText("借方金额")

    tool._on_db_load()

    assert DB_LOAD_LIMIT == 20_000
    assert "可能耗时" in tool.label_db_status.text()
    wait_until(lambda: connector.queries)
    wait_until(lambda: tool._df is not None)
    assert connector.queries == [
        "SELECT `日期`, `借方金额` FROM `序时账` LIMIT 20000"
    ]
    assert connector.query_threads[0] is not threading.current_thread()
    assert tool.btn_db_load.isEnabled()
    assert tool._db_worker is None
    tool.deleteLater()


@pytest.mark.parametrize("table", ["bad`table", "bad;table", "bad--table", "bad/*table", "bad*/table"])
def test_database_table_name_blacklist_still_blocks_injection(qapp, monkeypatch, table):
    """危险表名必须在启动后台查询之前被拦截。"""
    connector = RecordingDBConnector()
    tool = make_sample_tool(connector)
    tool.db_table.addItem(table)
    tool.db_table.setCurrentText(table)
    warnings = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        lambda *args, **kwargs: warnings.append(args[2] if len(args) > 2 else ""),
    )

    tool._on_db_load()

    assert warnings
    assert connector.queries == []
    assert not hasattr(tool, "_db_worker") or tool._db_worker is None
    tool.deleteLater()
