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


class TestPopulateTableForeground:
    def test_foreground_not_hardcoded(self, table):
        """单元格前景色不能写死，否则切暗色主题后黑字黑底看不见

        不设前景色时 Qt 的 brush style 是 NoBrush（继承态），
        文字颜色由 QSS 的 QTableWidget{color} 统一接管。
        """
        from PySide6.QtCore import Qt
        df = pd.DataFrame({"摘要": ["借：银行存款"], "金额": [100]})
        populate_table(table, df)
        item = table.item(0, 0)
        assert item.foreground().style() == Qt.NoBrush, "前景色被写死了"

    def test_foreground_survives_theme_switch(self, table):
        """亮色填充数据后切暗色，文字不能变成黑底黑字"""
        from PySide6.QtCore import Qt

        from core.theme import ThemeMode, theme_manager
        df = pd.DataFrame({"摘要": ["借：银行存款"], "金额": [100]})
        theme_manager.apply(ThemeMode.LIGHT)
        populate_table(table, df)
        theme_manager.apply(ThemeMode.DARK)
        item = table.item(0, 0)
        assert item.foreground().style() == Qt.NoBrush, "前景色被写死了"


class TestPopulateTableStateColors:
    def test_warn_bg_survives_stylesheet(self, table):
        """setBackground 的琥珀色不能被 QSS 的 item{background} 盖掉

        这是银行流水核对「未匹配行」标记的载体，
        如果被盖掉用户会误以为匹配成功，漏掉未匹配行。
        """
        from core.theme import LIGHT_PALETTE, get_stylesheet
        ss = get_stylesheet(LIGHT_PALETTE)
        assert "QTableWidget::item" not in ss.replace(" ", ""), \
            "QSS 里有 item 背景规则，会盖掉 setBackground"


class TestStylesheetDoesNotOverrideItemBackground:
    def test_item_background_visible(self, qapp):
        """像素级验证：setBackground 的底色在真实渲染中可见"""
        from collections import Counter

        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

        from core.theme import (
            LIGHT_PALETTE,
            ThemeMode,
            get_stylesheet,
            theme_manager,
        )

        theme_manager.apply(ThemeMode.LIGHT)
        app = qapp
        old = app.styleSheet()
        app.setStyleSheet(get_stylesheet(LIGHT_PALETTE))
        try:
            t = QTableWidget(1, 1)
            it = QTableWidgetItem("未匹配")
            it.setBackground(QColor("#fef3c7"))
            t.setItem(0, 0, it)
            t.resize(200, 80)
            t.show()
            app.processEvents()

            img = t.grab().toImage()
            cnt = Counter()
            for yy in range(t.horizontalHeader().height(), img.height()):
                for xx in range(t.columnWidth(0)):
                    c = QColor(img.pixel(xx, yy))
                    if c.lightness() > 245:
                        continue
                    cnt[c.name().lower()] += 1
            # 琥珀底 #fef3c7 必须是渲染图里实际出现的颜色；
            # 如果 QSS 加了 item{background} 把它盖掉，这个颜色就不会出现，测试变红。
            assert "#fef3c7" in cnt, \
                f"警告底色未渲染出来，实际颜色分布: {cnt.most_common(3)}"
        finally:
            app.setStyleSheet(old)
            t.deleteLater()
