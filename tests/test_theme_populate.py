"""P1-11：预览表格填充 populate_table 的回归测试。

背景：金额列含空串/非数值时，float() 曾抛 ValueError 导致预览崩溃
（docs/审计应对措施.md #19）。修复后一直没有回归测试，这里补上。
"""
from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtWidgets import QTableWidget

from core.theme import populate_table


@pytest.fixture
def table(qapp):
    t = QTableWidget()
    yield t
    t.deleteLater()


class TestPopulateTableAmountTolerance:
    def test_amount_with_empty_string(self, table):
        """金额列含空串不应崩溃"""
        df = pd.DataFrame({"金额": ["100", "", "200"], "摘要": ["a", "b", "c"]})
        populate_table(table, df, amount_col="金额")
        assert table.rowCount() == 3

    def test_amount_with_thousands_separator(self, table):
        """千分位金额能正常格式化"""
        df = pd.DataFrame({"金额": [1234.5]})
        populate_table(table, df, amount_col="金额")
        assert table.item(0, 0).text() == "1,234.50"

    def test_amount_with_none(self, table):
        """None/NaN 显示为空，不应崩溃"""
        df = pd.DataFrame({"金额": [None, 100]})
        populate_table(table, df, amount_col="金额")
        assert table.item(0, 0).text() == ""
        assert table.item(1, 0).text() == "100.00"

    def test_amount_with_non_numeric_text(self, table):
        """金额列混入非数值文本时回退为原文，不崩溃"""
        df = pd.DataFrame({"金额": ["无法识别", "100"]})
        populate_table(table, df, amount_col="金额")
        assert table.item(0, 0).text() == "无法识别"
        assert table.item(1, 0).text() == "100.00"

    def test_negative_amount_formatted(self, table):
        """负数金额保留负号"""
        df = pd.DataFrame({"金额": [-100.5]})
        populate_table(table, df, amount_col="金额")
        assert table.item(0, 0).text() == "-100.50"


class TestPopulateTableBasics:
    def test_max_rows_limit(self, table):
        """预览只显示前 max_rows 行"""
        df = pd.DataFrame({"x": range(100)})
        populate_table(table, df, max_rows=10)
        assert table.rowCount() == 10

    def test_headers_set(self, table):
        """表头应与 DataFrame 列名一致"""
        df = pd.DataFrame({"日期": ["2025-01-01"], "金额": [1]})
        populate_table(table, df)
        assert table.columnCount() == 2
        assert table.horizontalHeaderItem(0).text() == "日期"
        assert table.horizontalHeaderItem(1).text() == "金额"

    def test_empty_dataframe(self, table):
        """空 DataFrame 不应崩溃"""
        populate_table(table, pd.DataFrame({"x": []}))
        assert table.rowCount() == 0
