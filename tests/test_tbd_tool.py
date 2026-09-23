"""TBD 工具模块导入测试"""
from __future__ import annotations

from pathlib import Path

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
        from openpyxl import load_workbook
        from openpyxl.utils import get_column_letter

        from core.tbd_tagger import build_tax_fee_report, save_tax_fee_report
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
        assert df["报表科目"].iloc[0] == "其他收益"

    def test_old_standard_uses_d_column(self, tmp_path):
        """旧制度 → 报表科目=补贴收入（D列）"""
        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = self._make_tbd(tmp_path)
        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="旧制度")
        import pandas as pd
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert df["报表科目"].iloc[0] == "补贴收入"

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
        assert df["报表科目"].iloc[0] == "销售费用"

    def test_missing_column_raises(self, tmp_path):
        """两种口径列都缺失时报中文错误"""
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

        from core.tbd_tagger import TaggerError, tag_tbd
        with pytest.raises(TaggerError, match="报表科目"):
            tag_tbd([], acct, "测试行业", "202513-4", tmp_path / "o", standard="新准则")


class TestCsvInput:
    """TBD 原始数据支持 csv 文件：编码自适应 + 与 xlsx 混用"""

    def _make_acct_table(self, tmp_path):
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

    CSV_COLS = ["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述", "公司代码",
                "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
                "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述",
                "项目描述"]

    def _csv_row(self, code="6041010000", fee_tag="其他收益"):
        return ["2024-01-05", "T-001", code, "补贴收入- 增值税返还" if fee_tag == "其他收益"
                else "销售费用-职工薪酬", "收到补贴", "202401",
                "甲公司", "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "",
                "补贴-增值税返还"]

    @pytest.mark.parametrize("encoding", ["utf-8-sig", "gbk"])
    def test_tag_tbd_accepts_csv(self, tmp_path, encoding):
        """csv 输入：utf-8-sig / gbk 编码均能正常打标"""
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = tmp_path / "tbd.csv"
        pd.DataFrame([self._csv_row()], columns=self.CSV_COLS).to_csv(
            tbd, index=False, encoding=encoding)
        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="新准则")
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert len(df) == 1
        assert df["报表科目"].iloc[0] == "其他收益"
        assert "数据来源文件" not in df.columns

    def test_mixed_xlsx_and_csv(self, tmp_path):
        """xlsx 与 csv 混合输入：两文件数据均被合并打标"""
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        xlsx = tmp_path / "a.xlsx"
        pd.DataFrame([self._csv_row()], columns=self.CSV_COLS).to_excel(xlsx, index=False)
        csv_file = tmp_path / "b.csv"
        pd.DataFrame([self._csv_row(code="6601010000", fee_tag="销售费用")],
                     columns=self.CSV_COLS).to_csv(csv_file, index=False, encoding="gbk")
        out = tmp_path / "out"
        res = tag_tbd([xlsx, csv_file], acct, "测试行业", "202513-4", out, standard="新准则")
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert len(df) == 2
        assert "数据来源文件" not in df.columns
        assert sorted(df["报表科目"]) == ["其他收益", "销售费用"]


    def test_csv_control_chars_stripped(self, tmp_path):
        """csv 数据含 Excel 非法控制字符（\x0b/\x0c）时：正常打标且输出已清洗"""
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = tmp_path / "tbd.csv"
        pd.DataFrame([self._csv_row()], columns=self.CSV_COLS).assign(
            摘要=["费用\x0b明细\x0c"]
        ).to_csv(tbd, index=False, encoding="utf-8-sig")
        out = tmp_path / "out"
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", out, standard="新准则")
        df = pd.read_csv(res["tagged_csv"], dtype=str)
        assert df["摘要"].iloc[0] == "费用明细"
        assert Path(res["tagged_xlsx"]).exists()

    def test_text_overrides_do_not_emit_future_warning(self, tmp_path):
        """文本规则写入空映射列时，不应触发 pandas 类型兼容警告。"""
        import warnings

        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        row = self._csv_row(code="6601010000", fee_tag="销售费用")
        row[3] = "费用-员工福利费用-工作餐"
        row[16] = "无据支出"
        row[17] = "普通项目"
        tbd = tmp_path / "tbd.xlsx"
        pd.DataFrame([row], columns=self.CSV_COLS).to_excel(tbd, index=False)

        with warnings.catch_warnings():
            warnings.simplefilter("error", FutureWarning)
            tag_tbd([tbd], acct, "测试行业", "202513-4", tmp_path / "out")


class TestExcelRowLimit:
    """超过 Excel 单表行上限时的降级策略（避免 "At least one sheet must be visible"）"""

    def _make_acct_table(self, tmp_path):
        from openpyxl import Workbook
        path = tmp_path / "科目代码汇总.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目-新准则"])
        ws.append(["6601010000", "销售费用-职工薪酬", "销售费用"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6601010000", "销售费用-职工薪酬", "销售费用", "", ""])
        wb.save(path)
        return path

    COLS = ["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述", "公司代码",
            "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
            "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述", "项目描述"]

    def _tag(self, tmp_path, monkeypatch, company_name="甲公司有限公司", input_format="xlsx"):
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = tmp_path / f"tbd.{input_format}"
        input_df = pd.DataFrame([[
            "2024-01-05", "T-001", "6601010000", "销售费用-职工薪酬", "收到", "202401",
            company_name, "C01", "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "", "常规项目",
        ]], columns=self.COLS)
        if input_format == "csv":
            input_df.to_csv(tbd, index=False, encoding="utf-8-sig")
        else:
            input_df.to_excel(tbd, index=False)
        return tag_tbd([tbd], acct, "测试行业", "202513-4", tmp_path / "out", standard="新准则")

    def test_save_tagged_xlsx_over_limit_raises(self, tmp_path, monkeypatch):
        """save_tagged_xlsx 超限时报中文错误而非 IndexError"""
        import pandas as pd

        from core.tbd_tagger import EXCEL_MAX_ROWS, TaggerError, save_tagged_xlsx
        df = pd.DataFrame({"A": ["x"]})
        monkeypatch.setattr("core.tbd_tagger.EXCEL_MAX_ROWS", 1)
        with pytest.raises(TaggerError, match="超出 Excel 单表上限"):
            save_tagged_xlsx(df, tmp_path / "o.xlsx")
        assert EXCEL_MAX_ROWS == 1_048_576

    def test_tag_tbd_over_limit_degrades_to_csv(self, tmp_path, monkeypatch):
        """超限时：打标后TBD跳过xlsx、两张汇总表降级为CSV，流程不报错"""
        monkeypatch.setattr("core.tbd_tagger.EXCEL_MAX_ROWS", 1)
        res = self._tag(tmp_path, monkeypatch)
        out = tmp_path / "out"
        assert res["tagged_xlsx"] is None
        names = {p.name for p in out.iterdir()}
        assert any(n.startswith("新准则_测试行业_打标后TBD") and n.endswith(".csv") for n in names)
        assert not any(n.startswith("新准则_测试行业_打标后TBD") and n.endswith(".xlsx") for n in names)
        assert any(n.startswith("新准则_测试行业_分月分项损益表") and n.endswith(".csv") for n in names)
        assert any(n.startswith("新准则_测试行业_税务四费表") and n.endswith(".csv") for n in names)

    def test_tag_tbd_under_limit_writes_xlsx(self, tmp_path, monkeypatch):
        """未超限时照常输出三张 xlsx（回归保护）"""
        monkeypatch.setattr("core.tbd_tagger.EXCEL_MAX_ROWS", 100)
        res = self._tag(tmp_path, monkeypatch)
        assert res["tagged_xlsx"] is not None and Path(res["tagged_xlsx"]).exists()
        assert Path(res["pl_report"]).suffix == ".xlsx" and Path(res["pl_report"]).exists()
        assert Path(res["tax_fee_report"]).suffix == ".xlsx" and Path(res["tax_fee_report"]).exists()

    def test_over_limit_reports_sanitize_formula_prefixes(self, tmp_path, monkeypatch):
        """超限降级的两份汇总 CSV 都应消毒来源数据中的公式前缀。"""
        monkeypatch.setattr("core.tbd_tagger.EXCEL_MAX_ROWS", 1)
        res = self._tag(
            tmp_path, monkeypatch, company_name="=危险公司", input_format="csv")

        for report_name in ("pl_report", "tax_fee_report"):
            content = Path(res[report_name]).read_text(encoding="utf-8-sig")
            assert "'=危险公司" in content


class TestCounterpartIntegration:
    """打标后自动计算对方科目（融入序时帐引擎，按公司代码隔离）"""

    def _make_acct_table(self, tmp_path):
        from openpyxl import Workbook
        path = tmp_path / "科目代码汇总.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "科目代码汇总"
        ws.append(["会计科目代码", "会计科目描述", "报表科目-新准则"])
        ws.append(["6601010000", "销售费用-职工薪酬", "销售费用"])
        ws.append(["1002050103", "现金-人民币", "货币资金"])
        ws.append(["1002050104", "银行存款-人民币", "银行存款"])
        ws.append(["6601020000", "管理费用-办公费", "管理费用"])
        ws2 = wb.create_sheet("税审披露表")
        ws2.append(["会计科目代码", "会计科目描述", "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"])
        ws2.append(["6601010000", "销售费用-职工薪酬", "销售费用", "", ""])
        wb.save(path)
        return path

    COLS = ["日期", "凭证号", "会计科目代码", "会计科目描述", "摘要", "期间", "公司描述", "公司代码",
            "明细代码", "受益部门代码", "日记帐行号", "原币借项发生额", "原币贷项发生额",
            "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)", "专账段描述", "项目描述"]

    def _row(self, voucher="T-001", company="C01", code="6601010000"):
        desc = {"6601010000": "销售费用-职工薪酬",
                "1002050103": "现金-人民币",
                "1002050104": "银行存款-人民币"}.get(code, "其他")
        return ["2024-01-05", voucher, code, desc, "收到", "202401",
                "甲公司有限公司", company, "TEST01", "DEPT1", "1", "100", "0", "100", "0", "100", "",
                "常规项目"]

    def _tag(self, tmp_path, rows):
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = tmp_path / "tbd.xlsx"
        pd.DataFrame(rows, columns=self.COLS).to_excel(tbd, index=False)
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", tmp_path / "out", standard="新准则")
        return pd.read_csv(res["tagged_csv"], dtype=str)

    def test_counterpart_computed(self, tmp_path):
        """同凭证内两行不同科目：对方科目 = 其他行次的报表科目（非会计科目描述）"""
        df = self._tag(tmp_path, [
            self._row(code="6601010000"),
            self._row(code="1002050103"),
        ])
        assert "对方科目" in df.columns
        assert df.columns[-1] == "对方科目"  # 对方科目固定在最后一列
        got = dict(zip(df["会计科目代码"], df["对方科目"]))
        # 取值是报表科目，而不是会计科目描述
        assert got["6601010000"] == "货币资金"
        assert got["1002050103"] == "销售费用"

    def test_counterpart_isolated_by_company(self, tmp_path):
        """不同公司的同号凭证互不污染：对方科目仅取本公司组内报表科目"""
        df = self._tag(tmp_path, [
            self._row(company="C01", code="6601010000"),
            self._row(company="C01", code="1002050103"),
            self._row(company="C02", code="6601010000"),
            self._row(company="C02", code="1002050104"),
        ])
        got = dict(zip(df["报表科目"] + "|" + df["公司代码"], df["对方科目"]))
        assert got["销售费用|C01"] == "货币资金"
        assert got["货币资金|C01"] == "销售费用"
        assert got["销售费用|C02"] == "银行存款"
        assert got["银行存款|C02"] == "销售费用"

    def test_counterpart_skipped_without_voucher(self, tmp_path):
        """缺凭证号列时：警告跳过，不出对方科目列，打标流程不中断"""
        import pandas as pd

        from core.tbd_tagger import tag_tbd
        acct = self._make_acct_table(tmp_path)
        tbd = tmp_path / "tbd.xlsx"
        pd.DataFrame([self._row()], columns=self.COLS).drop(columns=["凭证号"]).to_excel(tbd, index=False)
        res = tag_tbd([tbd], acct, "测试行业", "202513-4", tmp_path / "out", standard="新准则")
        out = pd.read_csv(res["tagged_csv"], dtype=str)
        assert "对方科目" not in out.columns
        assert "报表科目" in out.columns


    def test_counterpart_prefers_report_subject_with_manual_mapping(self, tmp_path):
        """独立工具路径：手动传映射且文件带报表科目列时，优先取报表科目（与打标口径一致）"""
        import pandas as pd

        from core.journal_engine import ColumnMapping
        from core.tbd_tagger import add_counterpart_account
        df = pd.DataFrame({
            "单据编号": ["V1", "V1"],
            "本币借项发生额": ["100", "0"],
            "本币贷项发生额": ["0", "100"],
            "会计科目描述": ["应付雇员成本-工资", "应付雇员成本-工资"],
            "报表科目": ["应付职工薪酬", "应付职工薪酬"],
            "摘要": ["x", "x"],
            "公司代码": ["Y91", "Y91"],
        })
        mapping = ColumnMapping(voucher_no="单据编号", debit="本币借项发生额",
                                credit="本币贷项发生额", account_code="会计科目描述",
                                account_name="会计科目描述", abstract="摘要")
        out = add_counterpart_account(df, log=lambda m: None, mapping=mapping)
        assert out["对方科目"].tolist() == ["应付职工薪酬", "应付职工薪酬"]


class TestOutputNaming:
    """输出文件命名：{口径}_{板块}_文件类型_{期间}"""

    def test_new_standard_naming(self, tmp_path):
        """新准则 → 文件前缀 新准则_测试行业_"""
        import pandas as pd

        # 构造科目代码表
        from openpyxl import Workbook

        from core.tbd_tagger import tag_tbd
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

        # 复用上一个测试的构造逻辑，直接验证前缀
        from openpyxl import Workbook

        from core.tbd_tagger import tag_tbd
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

        from core.tbd_tagger import TEXT_CODE_COLS, save_tagged_xlsx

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
