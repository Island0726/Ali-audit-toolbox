"""实际Qt事件循环验证：表头/工作表、参数失效、后台生命周期与Excel导出。"""
from __future__ import annotations

import time
from decimal import Decimal

import pandas as pd
import pytest
from PySide6.QtCore import QDate, QEventLoop
from PySide6.QtWidgets import QApplication, QTableWidgetItem


@pytest.fixture
def data_path(tmp_path):
    df = pd.DataFrame([
        {"日期": "2024-01-15", "会计科目代码": "1122.01", "科目名称": "应收账款",
         "往来单位": "客户A", "借方金额": "1000", "贷方金额": 0},
        {"日期": "2024-02-15", "会计科目代码": "1122.01", "科目名称": "应收账款",
         "往来单位": "客户A", "借方金额": 0, "贷方金额": 300},
        {"日期": "2025-12-31", "会计科目代码": "2202.01", "科目名称": "应付账款",
         "往来单位": "供应商B", "借方金额": 0, "贷方金额": 500},
    ])
    path = tmp_path / "sample.xlsx"
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame({"无关表": [1]}).to_excel(writer, sheet_name="说明", index=False)
        df.to_excel(writer, sheet_name="序时账", startrow=2, index=False)
        df.iloc[[2]].to_excel(writer, sheet_name="供应商", index=False)
    return str(path)


def wait_until(check):
    """让Qt投递后台信号，有限时等待，不阻塞主线程事件。"""
    end = time.monotonic()+5
    while time.monotonic() < end:
        QApplication.processEvents(QEventLoop.AllEvents, 20)
        if check():
            return
    pytest.fail("后台任务未在5秒内完成")


@pytest.fixture
def tool(qapp):
    from ui.aging_tool import AgingTool
    instance = AgingTool()
    yield instance
    if instance._worker is not None:
        wait_until(lambda: not instance._worker.isRunning())
    instance.close()
    instance.deleteLater()
    QApplication.processEvents()


def calculate(tool, data_path):
    tool.handle_dropped_file(data_path)
    tool.cutoff.setDate(QDate(2025, 12, 31))
    tool._on_run()
    wait_until(lambda: not tool._busy)
    assert tool._result is not None, tool.progress_label.text()


def test_smart_header_and_sheet_change_reloads(tool, data_path):
    tool.handle_dropped_file(data_path)
    assert tool.sheet.current_sheet() == "序时账"
    assert len(tool._df) == 3 and tool.header_row.value() == 3
    assert tool.mapping_widgets["counterparty"].currentText() == "往来单位"
    tool.sheet.combo.setCurrentText("供应商")
    assert len(tool._df) == 1
    assert tool._df.iloc[0]["往来单位"] == "供应商B"


def test_pipeline_payables_and_receivables_tables(tool, data_path):
    calculate(tool, data_path)
    result = tool._result
    totals = result.detail.set_index("往来单位")["期末余额"].to_dict()
    assert totals == {"客户A": Decimal("700.00"), "供应商B": Decimal("500.00")}
    assert result.reconciliation["差额"].sum() == 0
    assert set(result.samples["往来单位"]) == {"客户A", "供应商B"}
    assert tool.tables["坏账测算"].rowCount() > 0
    assert tool.tables["未结明细"].rowCount() == 2


def test_rate_and_interval_edit_invalidates_export(tool, data_path):
    calculate(tool, data_path)
    tool.intervals_table.setItem(0, 3, QTableWidgetItem("0"))
    assert tool._result is None and not tool.btn_export.isEnabled()
    assert tool._collect_config().rates["0–90天"] == 0
    tool.intervals_table.setItem(0, 3, QTableWidgetItem(""))
    assert tool._collect_config().rates["0–90天"] is None
    tool.intervals_table.setItem(0, 0, QTableWidgetItem("修改名称"))
    assert tool._result is None


def test_interval_add_remove_and_invalid_edit_checked_on_run(tool):
    tool._on_interval_add()
    cfg = tool._collect_config()
    assert len(cfg.intervals) == 7 and cfg.intervals[-1].upper is None
    tool.intervals_table.selectRow(1)
    tool._on_interval_delete()
    assert len(tool._collect_config().intervals) == 6
    tool.intervals_table.setItem(0, 0, QTableWidgetItem(""))
    with pytest.raises(ValueError, match="区间"):
        tool._collect_config()


def test_preset_roundtrip_preserves_explicit_zero_and_sampling(tool, tmp_path):
    target = tmp_path / "设置.json"
    tool.intervals_table.setItem(0, 3, QTableWidgetItem("0"))
    tool.sample_top.setValue(3)
    tool.sample_random.setValue(2)
    tool.sample_seed.setValue(8)
    tool.save_preset(target)
    tool.sample_top.setValue(10)
    tool.load_preset(target)
    cfg = tool._collect_config()
    assert cfg.rates["0–90天"] == 0
    assert cfg.rates["91–180天"] is None
    assert cfg.sampling.top_n == 3 and cfg.sampling.random_n == 2 and cfg.sampling.random_seed == 8


def test_failed_reload_cannot_reuse_stale_frame(tool, data_path, tmp_path):
    calculate(tool, data_path)
    tool.handle_dropped_file(str(tmp_path / "missing.xlsx"))
    assert tool._df is None and tool._result is None
    assert not tool.btn_export.isEnabled()


def test_bad_value_reports_error_without_stale_results(tool, data_path):
    calculate(tool, data_path)
    tool._df.loc[0, "借方金额"] = "abc"
    tool._on_run()
    wait_until(lambda: not tool._busy)
    assert tool._result is None
    assert "金额" in tool.progress_label.text() and not tool.btn_export.isEnabled()


def test_export_button_writes_full_result(tool, data_path, tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog
    calculate(tool, data_path)
    path = tmp_path / "完整.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    tool._on_export()
    wait_until(lambda: not tool._busy)
    wb = load_workbook(path)
    assert "参数" in wb.sheetnames and "未结明细" in wb.sheetnames
    assert wb["明细"].max_row == 3
    wb.close()


def test_stale_worker_result_not_published_after_change(tool, data_path):
    tool.handle_dropped_file(data_path)
    tool._on_run()
    tool.cutoff.setDate(QDate(2023, 12, 31))
    wait_until(lambda: not tool._busy)
    assert tool._result is None and not tool.btn_export.isEnabled()


def test_main_window_registers_tool(qapp):
    from ui.main_window import MainWindow
    window = MainWindow()
    assert sum(item["name"] == "账龄分析" for item in window._tools) == 1
    window.close()
    window.deleteLater()
