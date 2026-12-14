"""LinkTool 链接表格前景色回归测试。

背景：ui/link_tool.py 的 _populate_link_table() 曾把文字色写死成
setForeground(get_text_color())，切暗色主题后亮色文字残留在暗底上（看不清）。
修复方式是删掉这行、文字色交给 QSS 统一接管。

该函数此前零测试覆盖——把写死的那行加回来 pytest 仍然全绿，
任何人都可能无声改回（Task 6 会大改 link_tool，风险更高）。
这条测试就是看门狗：谁写回 setForeground，谁就把测试弄红。
"""
from __future__ import annotations

from PySide6.QtCore import Qt

from core.link_engine import LinkInfo


class TestLinkTableForeground:
    def test_link_item_foreground_not_hardcoded(self, qapp):
        """链接单元格不能写死前景色（NoBrush = 继承态，切主题自动跟随）"""
        from ui.link_tool import LinkTool

        tool = LinkTool()
        try:
            # 直接塞入扫描结果（不真扫 Excel 文件），构造两条链接数据
            tool._links = {
                "/报表/汇总.xlsx": LinkInfo(link="/报表/汇总.xlsx"),
                "/数据/明细.xlsx": LinkInfo(link="/数据/明细.xlsx"),
            }
            tool._populate_link_table()

            item = tool.link_table.item(0, 0)
            assert item is not None, "链接表格第一行第一列应有单元格"
            # NoBrush 表示「没写死前景色」：文字色由 QSS 的 QTableWidget{color}
            # 统一接管，切暗色主题后自动跟随，不会黑底黑字。
            # 如果有人把 setForeground(...) 写回来，brush 会变 SolidPattern，这里变红。
            assert item.foreground().style() == Qt.NoBrush, "链接单元格前景色被写死了"
        finally:
            tool.deleteLater()
