"""主题相关的表格回归测试。

包含三块内容：
1. P1-11：预览表格填充 populate_table 的回归测试
   （背景：金额列含空串/非数值时，float() 曾抛 ValueError 导致预览崩溃，
   docs/审计应对措施.md #19，修复后一直没有回归测试，这里补上）；
2. 单元格前景色不得写死（交给 QSS 统一接管，切暗色后自动跟随）；
3. 像素级验证警告底色不被 QSS 盖掉 + RenameTool 冲突行语义红跟随主题刷新。
"""
from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidget

from core.theme import ThemeMode, populate_table, theme_manager


@pytest.fixture(autouse=True)
def _restore_theme_state(qapp):
    """每个测试结束后把主题模式与全局样式表复原，避免测试间相互污染。

    本文件的测试会把全局单例 theme_manager 切到 DARK、或临时替换
    app 的全局样式表——两者都是全局状态，不复原会泄漏给后面的测试。
    """
    old_mode = theme_manager.current_mode()
    old_ss = qapp.styleSheet()
    yield
    # 旧模式是 AUTO 时不走 apply(AUTO)：那会启动系统主题轮询定时器，
    # 在测试进程里留下每 2 秒一跳的 QTimer，可能在后续测试的
    # processEvents 里触发并突然切换全局主题（暗色系统的机器上会翻车）。
    # 退而求其次回到亮色，与本套件其余测试的默认观感一致。
    theme_manager.apply(old_mode if old_mode != ThemeMode.AUTO else ThemeMode.LIGHT)
    qapp.setStyleSheet(old_ss)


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


class TestStylesheetDoesNotOverrideItemBackground:
    def test_item_background_visible(self, qapp):
        """像素级验证：setBackground 的底色在真实渲染中可见"""
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

        from core.theme import LIGHT_PALETTE, get_stylesheet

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
            # 用「逐通道色距 + 命中数」判定，不要求精确等于某个色值：
            # 离屏渲染（offscreen，CI/无显示器环境常用）会做颜色插值，
            # 实际渲出的底色是 #fef2c8 / #feedbc 这类近似值，
            # 精确匹配 "#fef3c7" 在离屏平台下一个像素都对不上，必然误报。
            target = QColor("#fef3c7")
            matched = 0
            # 从表头下方开始，只扫第一列的单元格区域，避开表头/边框干扰
            for yy in range(t.horizontalHeader().height(), img.height()):
                for xx in range(t.columnWidth(0)):
                    c = QColor(img.pixel(xx, yy))
                    # 三个通道各允许 ±6 的偏差（容忍渲染插值带来的轻微偏色）
                    if (abs(c.red() - target.red()) <= 6
                            and abs(c.green() - target.green()) <= 6
                            and abs(c.blue() - target.blue()) <= 6):
                        matched += 1
            # 命中像素要足够多才算「底色真的渲出来了」：若 QSS 加了
            # item{background} 把底色盖掉，命中数会趋近 0，测试变红。
            assert matched > 100, f"警告底色未渲染出来（命中 {matched} 个像素）"
        finally:
            app.setStyleSheet(old)
            t.deleteLater()


class TestRenameConflictColorFollowsTheme:
    """RenameTool 冲突行语义红必须跟随主题切换刷新

    冲突行的红是写进单元格的固定色（不像普通文字由 QSS 接管），
    RenameTool 必须订阅 theme_manager.on_change，切主题后重刷，
    否则亮色的深红（#b42318）留在暗色卡片上，对比度只有约 2.64:1。
    """

    def test_conflict_fg_refreshed_on_theme_switch(self, qapp):
        """亮色下填充出冲突行 → 切暗色 → 冲突行前景色应变暗色的 #f87171"""
        from core.rename_engine import RenamePreviewItem
        from ui.rename_tool import RenameTool

        theme_manager.apply(ThemeMode.LIGHT)
        tool = RenameTool()
        try:
            # 直接塞两行预览数据（不真扫文件夹）：1 行冲突 + 1 行正常
            tool._preview_items = [
                RenamePreviewItem(
                    status="conflict", old_name="a.txt", new_name="b.txt",
                    old_path="x/a.txt", new_path="x/b.txt",
                ),
                RenamePreviewItem(
                    status="ok", old_name="c.txt", new_name="d.txt",
                    old_path="x/c.txt", new_path="x/d.txt",
                ),
            ]
            tool._populate_preview_table()

            # 亮色下冲突行应是深红 #b42318（亮色主题的 danger 字色）
            light_fg = tool.preview_table.item(0, 0).foreground().color().name().lower()
            assert light_fg == "#b42318", f"亮色下冲突行应为 #b42318，实际 {light_fg}"

            # 切暗色：on_change 订阅的回调应把冲突行刷成暗色的亮红 #f87171；
            # 如果订阅被去掉（或回调没重刷），这里仍会是亮色的 #b42318，测试变红
            theme_manager.apply(ThemeMode.DARK)
            dark_fg = tool.preview_table.item(0, 0).foreground().color().name().lower()
            assert dark_fg == "#f87171", \
                f"切暗色后冲突行应变成 #f87171，实际仍是 {dark_fg}（语义红没跟随主题刷新）"

            # 整行 3 列都要刷到（抽查最后一列），正常行不受影响（保持继承态）
            assert tool.preview_table.item(0, 2).foreground().color().name().lower() == "#f87171"
            assert tool.preview_table.item(1, 0).foreground().style() == Qt.NoBrush
        finally:
            tool.deleteLater()
