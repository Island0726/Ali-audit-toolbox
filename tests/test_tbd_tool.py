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


class TestAccountingStandard:
    """报表科目口径（新准则/旧制度）选择"""

    def _make_acct_table(self, tmp_path):
        """构造科目代码汇总表：含新准则/旧制度两列 + 旧格式表场景"""
        import pandas as pd
        from openpyxl import Workbook
        path = tmp_path / "科目代码汇总.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目-新准则", "报表科目-旧制度"])
        ws.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "补贴收入"])
        ws.append(["6601010000", "销售费用-职工薪酬", "销售费用", "销售费用"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "", ""])
        ws2.append(["6601010000", "销售费用-职工薪酬", "销售费用", "", ""])
        wb.save(path)
        return path

    def _make_tbd(self, tmp_path):
        """一行 TBD 数据：科目代码 1002050103（两口径不同）"""
        import pandas as pd
        path = tmp_path / "tbd.xlsx"
        pd.DataFrame([
            ["2024-01-05", "T-001", "6041010000", "补贴收入- 增值税返还", "收到补贴", "202401",
             "甲公司", "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "", "补贴-增值税返还", ""],
        ], columns=["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述", "公司代码",
                    "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
                    "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述",
                    "项目描述", "数据来源文件"]).to_excel(path, index=False)
        return path

    def test_new_standard_uses_c_column(self, tmp_path):
        """新准则 → 报表科目=交易性金融资产（C列）"""
        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = self._make_tbd(tmp_path)
        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="新准则")
        import pandas as pd
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert df["打标"].iloc[0] == "其他收益"

    def test_old_standard_uses_d_column(self, tmp_path):
        """旧制度 → 报表科目=补贴收入（D列）"""
        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = self._make_tbd(tmp_path)
        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="旧制度")
        import pandas as pd
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert df["打标"].iloc[0] == "补贴收入"

    def test_legacy_table_fallback(self, tmp_path):
        """旧格式表（只有'报表科目'列）自动回退"""
        import pandas as pd
        from openpyxl import Workbook
        acct = tmp_path / "旧格式.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目"])
        ws.append(["6601010000", "销售费用-职工薪酬", "销售费用"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6601010000", "销售费用-职工薪酬", "销售费用", "", ""])
        wb.save(acct)

        from core.tbd_tagger import tag_tbd
        tbd = self._make_tbd(tmp_path)
        tbd2 = tmp_path / "tbd2.xlsx"
        pd.DataFrame([
            ["2024-01-05", "T-001", "6601010000", "销售费用-职工薪酬", "发工资", "202401",
             "甲公司", "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "", "销售费用-工资", ""],
        ], columns=["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述", "公司代码",
                    "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
                    "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述",
                    "项目描述", "数据来源文件"]).to_excel(tbd2, index=False)
        out = tmp_path / "out_legacy"
        res = tag_tbd([tbd2], acct, "测试行业", "202513-4", out, standard="新准则")
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert df["打标"].iloc[0] == "销售费用"

    def test_missing_column_raises(self, tmp_path):
        """两种口径列都缺失时报中文错误"""
        import pandas as pd
        from openpyxl import Workbook
        acct = tmp_path / "缺列.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述"])
        ws.append(["1001010000", "现金-人民币-默认"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6601010000", "销售费用-职工薪酬", "销售费用", "", ""])
        wb.save(acct)

        from core.tbd_tagger import tag_tbd, TaggerError
        with pytest.raises(TaggerError, match="报表科目"):
            tag_tbd([], acct, "测试行业", "202513-4", tmp_path / "o", standard="新准则")


class TestOutputNaming:
    """输出文件命名：{口径}_{板块}_文件类型_{期间}"""

    def test_new_standard_naming(self, tmp_path):
        """新准则 → 文件前缀 新准则_测试行业_"""
        import pandas as pd
        from core.tbd_tagger import tag_tbd

        # 构造科目代码表
        from openpyxl import Workbook
        acct = tmp_path / "acct.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目-新准则", "报表科目-旧制度"])
        ws.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "补贴收入"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "", ""])
        wb.save(acct)

        tbd = tmp_path / "tbd.xlsx"
        pd.DataFrame([
            ["2024-01-05", "T-001", "6041010000", "补贴收入- 增值税返还", "收到补贴", "202401",
             "甲公司", "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "", "补贴-增值税返还", ""],
        ], columns=["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述",
                    "公司代码", "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
                    "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述", "项目描述", "数据来源文件"]
        ).to_excel(tbd, index=False)

        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="新准则")
        names = sorted(p.name for p in out.iterdir())
        print("输出文件:", names)
        # 三个文件都带 新准则_测试行业_ 前缀和 _202513-4 后缀
        assert any(n.startswith("新准则_测试行业_打标后TBD_202513-4") for n in names)
        assert any(n.startswith("新准则_测试行业_税务四费表_202513-4") for n in names)
        assert any(n.startswith("新准则_测试行业_分月分项损益表_202513-4") for n in names)

    def test_old_standard_naming(self, tmp_path):
        """旧制度 → 文件前缀 旧制度_测试行业_"""
        import pandas as pd
        from core.tbd_tagger import tag_tbd
        # 复用上一个测试的构造逻辑，直接验证前缀
        from openpyxl import Workbook
        acct = tmp_path / "acct.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目-新准则", "报表科目-旧制度"])
        ws.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "补贴收入"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6041010000", "补贴收入- 增值税返还", "其他收益", "", ""])
        wb.save(acct)

        tbd = tmp_path / "tbd.xlsx"
        pd.DataFrame([
            ["2024-01-05", "T-001", "6041010000", "补贴收入- 增值税返还", "收到补贴", "202401",
             "甲公司", "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "", "补贴-增值税返还", ""],
        ], columns=["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述",
                    "公司代码", "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
                    "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述", "项目描述", "数据来源文件"]
        ).to_excel(tbd, index=False)

        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="旧制度")
        names = sorted(p.name for p in out.iterdir())
        assert any(n.startswith("旧制度_测试行业_打标后TBD_202513-4") for n in names)


class TestTaggedXlsxTextFormat:
    """打标后TBD xlsx 的代码列必须保持文本格式"""

    def test_code_cols_are_text_format(self, tmp_path):
        import pandas as pd
        from openpyxl import load_workbook
        from core.tbd_tagger import save_tagged_xlsx, TEXT_CODE_COLS

        df = pd.DataFrame({
            "会计科目代码": ["00123", "6041010000"],
            "受益部门代码": ["001", "DEPT1"],
            "金额": [100.5, -3.14],  # 非代码列保持数值
        })
        out = tmp_path / "打标后TBD.xlsx"
        save_tagged_xlsx(df, out)

        wb = load_workbook(out)
        ws = wb.active
        header = {c.value: idx for idx, c in enumerate(ws[1], start=1)}
        # 代码列：文本格式 + 前导零保留
        for col in ("会计科目代码", "受益部门代码"):
            idx = header[col]
            cell = ws.cell(row=2, column=idx)
            assert cell.number_format == "@", f"{col} 应为文本格式"
            assert cell.value == "00123" or cell.value == "001"
        # 非代码列：保留数值
        amt_idx = header["金额"]
        assert ws.cell(row=2, column=amt_idx).value == 100.5
        wb.close()
        assert "会计科目代码" in TEXT_CODE_COLS

    def test_all_required_code_cols_covered(self):
        """11 个指定代码列都在 TEXT_CODE_COLS 中"""
        from core.tbd_tagger import TEXT_CODE_COLS
        required = [
            "预算部门代码", "受益部门代码", "区域代码", "会计科目代码", "明细代码",
            "往来代码", "项目代码", "产品代码", "行业代码", "专账段代码", "备用2代码",
        ]
        assert set(required) <= set(TEXT_CODE_COLS)
