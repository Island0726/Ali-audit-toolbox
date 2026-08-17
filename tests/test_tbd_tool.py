"""TBD 工具模块导入测试"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


class TestTBDModules:
    def test_tagger_import(self):
        from core.tbd_tagger import tag_tbd
        assert callable(tag_tbd)

    def test_splitter_import(self):
        from core.tbd_splitter import split_by_company
        assert callable(split_by_company)

    def test_config_import(self):
        from core.tbd_config import get_remembered, remember_table
        assert callable(remember_table)
        assert callable(get_remembered)

    def test_tool_widget(self, qapp):
        from ui.tbd_tool import TBDTool
        w = TBDTool()
        assert w is not None
        w.deleteLater()

class TestFourFeesFilter:
    """税务四费表数据筛选：BS/PL=PL 且 打标∈四费"""

    def _make_df(self):
        import pandas as pd
        return pd.DataFrame([
            # 行: BS/PL, 打标, 本币发生净额(借-贷)
            ["PL", "销售费用", 100],
            ["PL", "管理费用", 200],
            ["PL", "研发费用", 300],
            ["PL", "财务费用", 400],
            ["BS", "销售费用", 500],   # BS 应被排除
            ["PL", "营业成本", 600],   # 非四费 应被排除
            ["上年PL", "销售费用", 700],  # 上年PL 不等于 PL，应被排除
            ["PL", "销售费用", 800],
        ], columns=["BS/PL", "打标", "本币发生净额(借-贷)"])

    def test_filter_bs_pl_and_four_fees(self):
        from core.tbd_tagger import filter_four_fees
        df = self._make_df()
        out = filter_four_fees(df)
        # 只保留 PL + 四费：100,200,300,400,800
        assert len(out) == 5
        assert out["本币发生净额(借-贷)"].sum() == 100 + 200 + 300 + 400 + 800
        # BS/营业成本/上年PL 均被排除
        assert (out["BS/PL"] == "PL").all()
        assert set(out["打标"]) == {"销售费用", "管理费用", "研发费用", "财务费用"}
