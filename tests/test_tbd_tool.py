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


class TestTaxFeeReport:
    """税务四费表公共函数 build_tax_fee_report / save_tax_fee_report"""

    def _make_df(self):
        import pandas as pd
        return pd.DataFrame([
            ["PL", "销售费用", "无据支出", 100, "甲公司", "C01", "6601", "费用-销售", "A", "B", "C"],
            ["PL", "管理费用", "", 50, "甲公司", "C01", "6602", "费用-管理", "A", "B", "C"],
            ["BS", "销售费用", "", 999, "甲公司", "C01", "6601", "费用-销售", "A", "B", "C"],
            ["PL", "营业成本", "", 999, "甲公司", "C01", "6401", "成本", "A", "B", "C"],
        ], columns=["BS/PL", "打标", "专账段描述", "本币发生净额(借-贷)",
                    "法人公司名称", "公司代码", "会计科目代码", "会计科目描述",
                    "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])

    def test_build_filters_and_subtotals(self):
        from core.tbd_tagger import build_tax_fee_report
        pivot = build_tax_fee_report(self._make_df())
        # BS 行与营业成本被排除，剩 2 行
        assert len(pivot) == 2
        assert pivot["销售费用_小计"].sum() == 100
        assert pivot["管理费用_小计"].sum() == 50
        # 固定列序完整
        for c in ("销售费用_小计", "销售费用_无据支出", "管理费用_审定数",
                  "研发费用_调整数", "财务费用_审定数"):
            assert c in pivot.columns

    def test_save_writes_formula(self, tmp_path):
        from core.tbd_tagger import build_tax_fee_report, save_tax_fee_report
        from openpyxl import load_workbook
        from openpyxl.utils import get_column_letter
        pivot = build_tax_fee_report(self._make_df())
        out = tmp_path / "四费表.xlsx"
        save_tax_fee_report(pivot, out)
        wb = load_workbook(out)
        ws = wb.active
        headers = [c.value for c in ws[1]]
        idx = headers.index("销售费用_审定数")
        letter = get_column_letter(idx + 1)
        assert str(ws[f"{letter}2"].value).startswith("=")
        wb.close()


class TestTBDConfigLastDir:
    """配比表打开目录记忆"""

    def test_remember_and_get_last_dir(self, tmp_path, monkeypatch):
        import json
        from pathlib import Path
        import core.tbd_config as cfg

        # 把记忆根目录指到临时目录，避免污染真实用户目录
        fake_root = tmp_path / "memory"
        monkeypatch.setattr(cfg, "_MEMORY_ROOT", fake_root)

        # 无记忆时返回空串
        assert cfg.get_last_dir("acct") == ""
        # 记忆后取回
        cfg.remember_last_dir("acct", "/Users/me/桌面/项目A")
        assert cfg.get_last_dir("acct") == "/Users/me/桌面/项目A"
        # 不同类型的记忆互不影响
        assert cfg.get_last_dir("index") == ""
        cfg.remember_last_dir("index", "/Users/me/Documents")
        assert cfg.get_last_dir("index") == "/Users/me/Documents"
        assert cfg.get_last_dir("acct") == "/Users/me/桌面/项目A"
