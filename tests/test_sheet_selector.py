"""工作表选择 + 智能 sheet 工具测试"""
from __future__ import annotations

import os
import tempfile
import pytest
import pandas as pd
from openpyxl import Workbook

from core.utils import (
    smart_header_row, list_excel_sheets, find_best_sheet,
)


@pytest.fixture
def multi_sheet_xlsx(tmp_path):
    """创建含 3 个 sheet 的 xlsx：数据、备注、空"""
    path = tmp_path / "multi.xlsx"
    wb = Workbook()

    # Sheet 1: 完整表头数据
    ws1 = wb.active
    ws1.title = "数据"
    ws1.append(["日期", "凭证号", "摘要", "借方金额", "贷方金额", "科目代码", "科目名称"])
    ws1.append(["2024-01-15", 1, "收到货款", 1000, 0, "1002", "银行存款"])
    ws1.append(["2024-01-20", 2, "付工资", 0, 500, "1002.01", "银行存款-工行"])

    # Sheet 2: 备注（无关键词）
    ws2 = wb.create_sheet("备注")
    ws2.append(["说明", "内容"])
    ws2.append(["随便写", "一些内容"])

    # Sheet 3: 标题+表头
    ws3 = wb.create_sheet("真表")
    ws3.append(["公司序时账"])
    ws3.append(["2024年度"])
    ws3.append([])
    ws3.append(["日期", "凭证号", "摘要", "金额", "科目代码"])
    ws3.append(["2024-02-01", 5, "采购", 2000, "6601"])

    wb.save(path)
    return str(path)


class TestListExcelSheets:
    def test_xlsx_returns_all_sheets(self, multi_sheet_xlsx):
        sheets = list_excel_sheets(multi_sheet_xlsx)
        assert sheets == ["数据", "备注", "真表"]

    def test_csv_returns_empty(self, tmp_path):
        path = tmp_path / "test.csv"
        path.write_text("a,b,c\n1,2,3")
        assert list_excel_sheets(str(path)) == []

    def test_nonexistent_file(self):
        assert list_excel_sheets("/nonexistent/path.xlsx") == []


class TestFindBestSheet:
    def test_picks_sheet_with_header_keywords(self, multi_sheet_xlsx):
        best = find_best_sheet(multi_sheet_xlsx)
        # "数据" 或 "真表" 都有 关键词；选首个
        assert best in ("数据", "真表")

    def test_single_sheet(self, tmp_path):
        path = tmp_path / "single.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "only"
        ws.append(["日期", "金额"])
        ws.append(["2024-01-15", 100])
        wb.save(str(path))

        assert find_best_sheet(str(path)) == "only"


class TestSmartHeaderRow:
    def test_detects_header_with_sheet_name(self, multi_sheet_xlsx):
        row = smart_header_row(multi_sheet_xlsx, sheet_name="数据")
        assert row == 0

    def test_detects_header_when_row1_is_title(self, multi_sheet_xlsx):
        # "真表" sheet 第 0 行是标题，第 3 行才是表头
        row = smart_header_row(multi_sheet_xlsx, sheet_name="真表")
        assert row == 3

    def test_csv_first_row(self, tmp_path):
        path = tmp_path / "test.csv"
        path.write_text("日期,凭证号\n2024-01-15,1", encoding="utf-8")
        assert smart_header_row(str(path)) == 0

    def test_xls_not_supported_silently_returns_0(self, tmp_path):
        path = tmp_path / "test.txt"
        path.write_text("日期,凭证号")
        # .txt 非 .csv/.xlsx/.xls；应该安全返回 0
        assert smart_header_row(str(path)) == 0


class TestSheetSelector:
    """测试 SheetSelector 小部件的行为（仅逻辑）"""

    def test_sheet_selector_import(self):
        from core.sheet_selector import SheetSelector
        assert SheetSelector is not None