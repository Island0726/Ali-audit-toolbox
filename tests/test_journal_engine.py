"""JournalEngine 单元测试"""
from __future__ import annotations

import tempfile
import os
import pandas as pd
import pytest

from core.journal_engine import (
    JournalEngine,
    ColumnMapping,
    HierarchyRule,
)


class TestColumnDetection:
    """列识别测试"""

    @pytest.fixture
    def engine(self):
        return JournalEngine()

    def test_detect_chinese_column_names(self, engine):
        """识别中文列名"""
        df = pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-15"],
            "凭证类型": ["记", "记"],
            "凭证编号": [1, 1],
            "借方金额": [1000, 0],
            "贷方金额": [0, 1000],
            "科目代码": ["1001", "6601"],
            "科目名称": ["银行存款", "管理费用"],
        })
        m = engine.detect_columns(df)
        assert m.date == "日期"
        assert m.voucher_type == "凭证类型"
        assert m.voucher_no == "凭证编号"
        assert m.debit == "借方金额"
        assert m.credit == "贷方金额"
        assert m.account_code == "科目代码"
        assert m.account_name == "科目名称"

    def test_detect_english_column_names(self, engine):
        """识别英文列名"""
        df = pd.DataFrame({
            "date": ["2024-01-15"],
            "voucher_type": ["J"],
            "voucher_no": ["1"],
            "debit": [1000],
            "credit": [0],
            "account_code": ["1001"],
            "account_name": ["Cash"],
        })
        m = engine.detect_columns(df)
        assert m.date == "date"
        assert m.voucher_no == "voucher_no"
        assert m.debit == "debit"

    def test_detect_content_pattern_for_date(self, engine):
        """通过内容模式识别日期列（无日期列名）"""
        df = pd.DataFrame({
            "col1": ["2024-01-15", "2024-01-16"],
            "其他": ["a", "b"],
        })
        m = engine.detect_columns(df)
        assert m.date == "col1"

    def test_exclude_abstract_column_from_debit_credit(self, engine):
        """摘要列不会被误识别为借/贷"""
        df = pd.DataFrame({
            "日期": ["2024-01-15"],
            "摘要": ["支付办公用品费"],
            "借方": [1000],
            "贷方": [1000],
        })
        m = engine.detect_columns(df)
        assert m.debit == "借方"
        assert m.credit == "贷方"


class TestHierarchyInference:
    """层级推断测试"""

    @pytest.fixture
    def engine(self):
        return JournalEngine()

    def test_infer_dot_separator(self, engine):
        """推断点分隔符"""
        df = pd.DataFrame({"code": ["1001", "1002", "6601", "6601.01", "6601.01.01"]})
        rule = engine.infer_hierarchy(df, "code")
        assert rule.separator == "."
        # 拆 6601.01.01 → 累积各级代码
        assert rule.level_codes("6601.01.01") == ["6601", "6601.01", "6601.01.01", ""]
        assert rule.level_codes("1001") == ["1001", "", "", ""]

    def test_infer_dash_separator(self, engine):
        """推断横线分隔符"""
        df = pd.DataFrame({"code": ["1001", "6601", "6601-01", "6601-01-01"]})
        rule = engine.infer_hierarchy(df, "code")
        assert rule.separator == "-"

    def test_infer_length_based(self, engine):
        """无分隔符，按长度递进"""
        df = pd.DataFrame({"code": ["1001", "1002", "100101", "10010101"]})
        rule = engine.infer_hierarchy(df, "code")
        assert rule.separator is None
        # 1001 → 一级 1001
        assert rule.level_codes("1001")[0] == "1001"
        # 10010101 → 拆出多级
        result = rule.level_codes("10010101")
        assert result[0] == "1001"
        assert result[1] == "100101"
        assert result[2] == "10010101"
        assert len(result) == 4


class TestJournalProcessing:
    """完整处理测试"""

    @pytest.fixture
    def sample_journal(self):
        """标准序时帐测试数据"""
        return pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-15", "2024-01-15", "2024-02-20", "2024-02-20"],
            "凭证类型": ["记", "记", "记", "记", "记"],
            "凭证编号": [1, 1, 1, 5, 5],
            "借方金额": [1000, 500, 0, 800, 0],
            "贷方金额": [0, 0, 1500, 0, 800],
            "科目代码": ["1001", "6601", "6602", "1002", "6601.01"],
            "科目名称": ["银行存款", "管理费用", "应付工资", "库存现金", "管理费用-办公费"],
        })

    @pytest.fixture
    def balance_table(self):
        return pd.DataFrame({
            "科目代码": ["1001", "1002", "6601", "6601.01", "6601.01.01", "6602"],
            "科目名称": ["银行存款", "库存现金", "管理费用", "管理费用-办公费", "管理费用-办公费-打印", "应付工资"],
        })

    @pytest.fixture
    def engine(self):
        return JournalEngine()

    def test_full_process(self, engine, sample_journal, balance_table):
        """完整处理流程"""
        df = sample_journal
        mapping = engine.detect_columns(df)
        hierarchy = engine.infer_hierarchy(
            balance_table, "科目代码", name_col="科目名称",
        )

        result = engine.process(df, mapping, hierarchy)

        # 1. 唯一凭证号格式
        assert "唯一凭证号" in result.columns
        assert result["唯一凭证号"].iloc[0] == "2024-01-记-0001"
        assert result["唯一凭证号"].iloc[3] == "2024-02-记-0005"

        # 2. 科目层级（现在应返回科目名称，非代码）
        assert "一级科目" in result.columns
        assert "二级科目" in result.columns
        assert "三级科目" in result.columns
        assert "四级科目" in result.columns

        # 1001 一级 → 名称 "银行存款"
        assert result["一级科目"].iloc[0] == "银行存款"
        # 6601.01 → 一级=管理费用，二级=管理费用-办公费
        row_6601_01 = result[result["科目代码"] == "6601.01"].iloc[0]
        assert row_6601_01["一级科目"] == "管理费用"
        assert row_6601_01["二级科目"] == "管理费用-办公费"
        # 三级空 → 被二级填充
        assert row_6601_01["三级科目"] == "管理费用-办公费"
        # 四级空 → 被三级填充
        assert row_6601_01["四级科目"] == "管理费用-办公费"

        # 3. 对方科目
        assert "对方科目" in result.columns
        row_1 = result[result["凭证编号"] == 1].iloc[0]
        assert "应付工资" in row_1["对方科目"]
        row_2 = result[result["凭证编号"] == 1].iloc[1]
        assert "应付工资" in row_2["对方科目"]
        row_3 = result[result["凭证编号"] == 1].iloc[2]
        assert "银行存款" in row_3["对方科目"]
        assert "管理费用" in row_3["对方科目"]

    def test_column_positions(self, engine, sample_journal, balance_table):
        """新列的位置验证"""
        df = sample_journal
        mapping = engine.detect_columns(df)
        hierarchy = engine.infer_hierarchy(balance_table, "科目代码")
        result = engine.process(df, mapping, hierarchy)

        cols = list(result.columns)
        # 唯一凭证号应在 凭证编号 之后
        assert cols.index("唯一凭证号") == cols.index("凭证编号") + 1
        # 对方科目应在 贷方金额 之后
        assert cols.index("对方科目") == cols.index("贷方金额") + 1
        # 一级-四级应在 科目名称 之后
        assert cols.index("一级科目") == cols.index("科目名称") + 1
        assert cols.index("二级科目") == cols.index("一级科目") + 1
        assert cols.index("三级科目") == cols.index("二级科目") + 1
        assert cols.index("四级科目") == cols.index("三级科目") + 1

    def test_empty_dataframe(self, engine):
        """空 DataFrame 处理不崩溃"""
        df = pd.DataFrame(columns=["日期", "凭证编号", "借方金额", "贷方金额"])
        mapping = ColumnMapping(date="日期", voucher_no="凭证编号",
                                 debit="借方金额", credit="贷方金额")
        rule = HierarchyRule()
        result = engine.process(df, mapping, rule)
        assert len(result) == 0
        assert "唯一凭证号" in result.columns

    def test_level_fill_gaps(self, engine, balance_table):
        """三级空 → 二级填充；四级空 → 三级填充"""
        df = pd.DataFrame({
            "日期": ["2024-01-15"],
            "凭证类型": ["记"],
            "凭证编号": [1],
            "借方金额": [1000],
            "贷方金额": [0],
            "科目代码": ["1001"],       # 只有一级代码
            "科目名称": ["银行存款"],
        })
        mapping = engine.detect_columns(df)
        hierarchy = engine.infer_hierarchy(balance_table, "科目代码", name_col="科目名称")
        result = engine.process(df, mapping, hierarchy)

        # 1001 只有一级 → 二级三级四级都空
        # 按填充规则：三级=二级=空，四级=三级=空
        # 但 一级="银行存款" 是有值的
        assert result["一级科目"].iloc[0] == "银行存款"
        # 二级仍然空（不向上填充），三级填二级（仍空），四级填三级（仍空）
        # 实际行为：只向下填充，三级从二级拿（空），四级从三级拿（空）
        assert result["二级科目"].iloc[0] == ""

    def test_level_fill_from_below(self, engine, balance_table):
        """2 级科目有值时，三级会从二级填充"""
        df = pd.DataFrame({
            "日期": ["2024-01-15"],
            "凭证类型": ["记"],
            "凭证编号": [1],
            "借方金额": [100],
            "贷方金额": [0],
            "科目代码": ["6601.01"],   # 有二级
            "科目名称": ["管理费用-办公费"],
        })
        mapping = engine.detect_columns(df)
        hierarchy = engine.infer_hierarchy(balance_table, "科目代码", name_col="科目名称")
        result = engine.process(df, mapping, hierarchy)

        assert result["一级科目"].iloc[0] == "管理费用"
        assert result["二级科目"].iloc[0] == "管理费用-办公费"
        # 三级原本空 → 用二级填充
        assert result["三级科目"].iloc[0] == "管理费用-办公费"
        # 四级原本空 → 用三级（即刚填的二级）填充
        assert result["四级科目"].iloc[0] == "管理费用-办公费"

    def test_counterpart_empty_no_opposite_side(self, engine):
        """对方空值诊断：单行凭证无任何对方"""
        df = pd.DataFrame({
            "日期": ["2024-01-15"],
            "凭证类型": ["记"],
            "凭证编号": [1],
            "借方金额": [1000],
            "贷方金额": [0],   # 单行借方
            "科目代码": ["1001"],
            "科目名称": ["银行存款"],
        })
        mapping = ColumnMapping(date="日期", voucher_type="凭证类型",
                                 voucher_no="凭证编号", debit="借方金额",
                                 credit="贷方金额", account_code="科目代码",
                                 account_name="科目名称")
        hierarchy = HierarchyRule(
            separator=".", code_to_name={"1001": "银行存款"}
        )
        engine.process(df, mapping, hierarchy)
        debug = engine.get_last_debug()
        assert debug["empty_total"] >= 1
        assert any("无对方行" in r for r in debug["empty_reasons"])

    def test_counterpart_empty_zero_amount(self, engine):
        """对方空值诊断：借贷都为 0"""
        df = pd.DataFrame({
            "日期": ["2024-01-15"],
            "凭证类型": ["记"],
            "凭证编号": [1],
            "借方金额": [0],
            "贷方金额": [0],
            "科目代码": ["1001"],
            "科目名称": ["银行存款"],
        })
        mapping = ColumnMapping(date="日期", voucher_type="凭证类型",
                                 voucher_no="凭证编号", debit="借方金额",
                                 credit="贷方金额", account_code="科目代码",
                                 account_name="科目名称")
        hierarchy = HierarchyRule()
        engine.process(df, mapping, hierarchy)
        debug = engine.get_last_debug()
        assert debug["empty_total"] >= 1
        assert any("借贷均为0" in r for r in debug["empty_reasons"])

    def test_counterpart_red_letter_wash(self, engine):
        """红字冲销：借贷同号同值（负数）时也能匹配对方"""
        df = pd.DataFrame({
            "日期": ["2026/1/5", "2026/1/5"],
            "凭证类型": ["张", "张"],
            "凭证编号": [1, 1],
            "借方金额": [-8932038.84, -8932038.84],   # 均为负数
            "贷方金额": [-8932038.84, -8932038.84],
            "科目代码": ["1604.09.01.02.11", "2202.02"],
            "科目名称": ["在建工程_新厂区_...", "应付账款_暂估"],
        })
        mapping = ColumnMapping(date="日期", voucher_type="凭证类型",
                                 voucher_no="凭证编号", debit="借方金额",
                                 credit="贷方金额", account_code="科目代码",
                                 account_name="科目名称")
        hierarchy = HierarchyRule(code_to_name={
            "1604.09.01.02.11": "在建工程_新厂区",
            "2202.02": "应付账款",
        })
        result = engine.process(df, mapping, hierarchy)

        # 第 1 行：对方 = 第 2 行科目
        assert "应付账款" in result["对方科目"].iloc[0]
        # 第 2 行：对方 = 第 1 行科目
        assert "在建工程" in result["对方科目"].iloc[1]
        # 验证识别为红字冲销
        debug = engine.get_last_debug()
        assert debug["red_letter_count"] == 2

    def test_counterpart_single_side_pos_neg(self, engine):
        """单边凭证：所有行都在借方，金额一正一负互冲"""
        df = pd.DataFrame({
            "日期": ["2024-03-01", "2024-03-01"],
            "凭证类型": ["记", "记"],
            "凭证编号": [2, 2],
            "借方金额": [1000, -1000],   # 都只在借方，金额一正一负
            "贷方金额": [0, 0],
            "科目代码": ["1001", "1122"],
            "科目名称": ["银行存款", "应收账款"],
        })
        mapping = ColumnMapping(date="日期", voucher_type="凭证类型",
                                 voucher_no="凭证编号", debit="借方金额",
                                 credit="贷方金额", account_code="科目代码",
                                 account_name="科目名称")
        hierarchy = HierarchyRule(code_to_name={
            "1001": "银行存款", "1122": "应收账款"
        })
        result = engine.process(df, mapping, hierarchy)

        # 单边借方凭证：两行互为对方
        assert "应收账款" in result["对方科目"].iloc[0]
        assert "银行存款" in result["对方科目"].iloc[1]

    def test_counterpart_multi_debit_credit_grouped_by_abstract(self, engine):
        """多借多贷：按摘要分组判断对方科目
        一张凭证包含两个业务：京东回款 + 天猫回款
        """
        df = pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-15", "2024-01-15", "2024-01-15"],
            "凭证类型": ["记", "记", "记", "记"],
            "凭证编号": [1, 1, 1, 1],
            "借方金额": [1000, 0, 2000, 0],
            "贷方金额": [0, 1000, 0, 2000],
            "科目代码": ["1001", "1122.01", "1001", "1122.02"],
            "科目名称": ["银行存款", "应收账款-京东", "银行存款", "应收账款-天猫"],
            "摘要": ["京东回款", "京东回款", "天猫回款", "天猫回款"],
        })
        mapping = ColumnMapping(date="日期", voucher_type="凭证类型",
                                 voucher_no="凭证编号", debit="借方金额",
                                 credit="贷方金额", account_code="科目代码",
                                 account_name="科目名称", abstract="摘要")
        hierarchy = HierarchyRule(separator=".", code_to_name={
            "1001": "银行存款",
            "1122.01": "应收账款-京东",
            "1122.02": "应收账款-天猫",
        })
        result = engine.process(df, mapping, hierarchy)

        # 第 1 行（借 银行存款，摘要京东）：对方 = 应收账款-京东
        assert result["对方科目"].iloc[0] == "应收账款-京东"
        # 第 2 行（贷 应收账款-京东，摘要京东）：对方 = 银行存款
        assert result["对方科目"].iloc[1] == "银行存款"
        # 第 3 行（借 银行存款，摘要天猫）：对方 = 应收账款-天猫
        assert result["对方科目"].iloc[2] == "应收账款-天猫"
        # 第 4 行（贷 应收账款-天猫，摘要天猫）：对方 = 银行存款
        assert result["对方科目"].iloc[3] == "银行存款"


class TestHeaderDetection:
    """表头智能检测"""

    @pytest.fixture
    def engine(self):
        return JournalEngine()

    def test_title_row_above_header(self, engine, tmp_path):
        """表头上方有标题行（科目余额表）"""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "科目余额表"
        ws["A2"] = "2024 年度"
        ws["A3"] = ""
        ws["A4"] = "科目代码"
        ws["B4"] = "科目名称"
        ws["C4"] = "期末余额"
        for i, row in enumerate([
            ("1001", "银行存款", "50000"),
            ("1002", "库存现金", "10000"),
            ("合计", "", "60000"),
        ]):
            for j, val in enumerate(row):
                ws.cell(row=5 + i, column=j + 1, value=val)
        path = tmp_path / "balance.xlsx"
        wb.save(path)
        wb.close()

        info = engine.detect_header_and_load(str(path))
        assert info is not None
        assert info.header_row == 3  # 0-based: 第 4 行
        assert any("科目余额表" in t for t in info.title_rows)
        assert any("2024" in t for t in info.title_rows)
        assert 6 in info.skip_rows  # 合计行（0-based 原始位置）
        assert len(info.df) == 2  # 排除合计行后剩 2 行
        assert "科目代码" in info.df.columns
        assert "科目名称" in info.df.columns

    def test_no_title_row(self, engine, tmp_path):
        """无标题行，表头就在第 1 行"""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["日期", "凭证编号", "借方金额", "贷方金额", "科目代码", "科目名称"])
        ws.append(["2024-01-15", 1, 1000, 0, "1001", "银行存款"])
        path = tmp_path / "simple.xlsx"
        wb.save(path)
        wb.close()

        info = engine.detect_header_and_load(str(path))
        assert info is not None
        assert info.header_row == 0
        assert info.title_rows == []
        assert len(info.df) == 1

    def test_empty_rows_between(self, engine, tmp_path):
        """表头与数据之间有空行"""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "报表标题"
        ws["A2"] = ""
        ws["A3"] = "日期"
        ws["B3"] = "金额"
        ws["A4"] = ""
        ws["A5"] = "2024-01-15"
        ws["B5"] = "100"
        path = tmp_path / "with_empty.xlsx"
        wb.save(path)
        wb.close()

        info = engine.detect_header_and_load(str(path))
        assert info is not None
        assert info.header_row == 2  # 第 3 行
        assert info.title_rows == ["报表标题"]