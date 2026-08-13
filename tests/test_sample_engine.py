"""凭证抽样引擎测试"""
from __future__ import annotations

import pandas as pd
import pytest

from core.sample_engine import (
    AmountRule,
    CutoffRule,
    DateRule,
    ExtremeRule,
    FullRule,
    FuzzyFilter,
    MaxCountRule,
    RatioRule,
    SampleConfig,
    SpecificFilter,
    TopLevelFilter,
    build_sample_rule,
    build_subject_filter,
    execute_sampling,
)


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        "日期": ["2024-01-05", "2024-01-15", "2024-02-10", "2024-02-20", "2024-03-05"],
        "凭证号": [1, 2, 3, 4, 5],
        "科目代码": ["1002", "1002.01", "6601", "6601.01", "1001"],
        "科目名称": ["银行存款", "银行存款-工行", "管理费用", "管理费用-办公费", "库存现金"],
        "摘要": ["收到货款", "付工资", "采购办公用品", "差旅费", "零星采购"],
        "借方金额": [10000, 50000, 5000, 200000, 100],
        "贷方金额": [0, 0, 0, 0, 0],
    })


class TestSubjectFilters:
    def test_specific_by_code(self, sample_df):
        f = SpecificFilter(["1002"])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # 只精确匹配 "1002"，不包含 "1002.01"
        assert mask.sum() == 1

    def test_specific_by_name(self, sample_df):
        f = SpecificFilter(["管理费用"])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        assert mask.sum() == 1

    def test_specific_mixed(self, sample_df):
        f = SpecificFilter(["1002", "管理费用"])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # "1002" 精确匹配 1 行 + "管理费用" 精确匹配 1 行 = 2
        assert mask.sum() == 2

    def test_toplevel_by_code(self, sample_df):
        f = TopLevelFilter("1002")
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # 1002 + 1002.01 (startswith "1002")
        assert mask.sum() == 2

    def test_toplevel_by_name(self, sample_df):
        f = TopLevelFilter("管理费用")
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # 6601 + 6601.01 (名字 startswith "管理费用")
        assert mask.sum() == 2

    def test_fuzzy(self, sample_df):
        f = FuzzyFilter(["存款"])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # 1002 (银行存款) + 1002.01 (银行存款-工行)
        assert mask.sum() == 2

    def test_fuzzy_in_code(self, sample_df):
        f = FuzzyFilter(["66"])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        # 6601, 6601.01 都含 "66"
        assert mask.sum() == 2

    def test_empty_tokens_no_filter(self, sample_df):
        f = SpecificFilter([])
        mask = f.apply(sample_df, "科目代码", "科目名称")
        assert mask.all()


class TestSampleRules:
    def test_amount_rule_big_threshold(self, sample_df):
        rule = AmountRule(big_threshold=10000, small_ratio=0.0)
        result = rule.sample(sample_df, "借方金额")
        # 10000, 50000, 200000 ≥ 10000 → 全部抽；5000, 100 < 10000 → 不抽
        assert len(result) == 3
        assert result["借方金额"].abs().min() >= 10000

    def test_amount_rule_with_small_ratio(self, sample_df):
        rule = AmountRule(big_threshold=200000, small_ratio=0.5)
        result = rule.sample(sample_df, "借方金额")
        # 200000 (大额) + 小额随机 50%
        # 小额共 4 笔：10000, 5000, 100 + 大额 1 笔。抽 4 * 0.5 = 2 笔 + 大额 1 笔 = 3 笔
        assert len(result) == 3

    def test_amount_rule_ratio_zero(self, sample_df):
        rule = AmountRule(big_threshold=100000, small_ratio=0.0)
        result = rule.sample(sample_df, "借方金额")
        # 只有 200000 超过
        assert len(result) == 1

    def test_amount_rule_ratio_one(self, sample_df):
        rule = AmountRule(big_threshold=100000, small_ratio=1.0)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 5  # 全部

    def test_date_rule(self, sample_df):
        df = sample_df.copy()
        df["_month_"] = pd.to_datetime(df["日期"]).dt.to_period("M")
        rule = DateRule(per_month_count=1)
        result = rule.sample(df, "借方金额")
        # 3 个月，每个月 1 笔
        assert len(result) == 3

    def test_date_rule_per_month_2(self, sample_df):
        df = sample_df.copy()
        df["_month_"] = pd.to_datetime(df["日期"]).dt.to_period("M")
        rule = DateRule(per_month_count=2)
        result = rule.sample(df, "借方金额")
        # 1月 2 笔 + 2月 2 笔 + 3月 1 笔
        assert len(result) == 5

    def test_date_rule_with_range(self, sample_df):
        """截止测试：日期段过滤后全部返回"""
        df = sample_df.copy()
        df["__dt__"] = pd.to_datetime(df["日期"])
        df["_month_"] = df["__dt__"].dt.to_period("M")
        rule = CutoffRule(start_date="2024-01-01", end_date="2024-01-31")
        result = rule.sample(df, "借方金额")
        # 只留 1 月的数据（2 行），全部返回
        assert len(result) == 2

    def test_date_rule_empty_range(self, sample_df):
        """截止测试：日期段无数据时返回空"""
        df = sample_df.copy()
        df["__dt__"] = pd.to_datetime(df["日期"])
        df["_month_"] = df["__dt__"].dt.to_period("M")
        rule = CutoffRule(start_date="2030-01-01", end_date="2030-01-31")
        result = rule.sample(df, "借方金额")
        assert len(result) == 0

    def test_date_rule_with_amount(self, sample_df):
        """截止测试：日期段 + 金额下限过滤"""
        df = sample_df.copy()
        df["__dt__"] = pd.to_datetime(df["日期"])
        df["_month_"] = df["__dt__"].dt.to_period("M")
        # 借方金额: 10000, 50000, 5000, 200000, 100
        rule = CutoffRule(start_date="2024-01-01", end_date="2024-02-29",
                          min_amount=10000)
        result = rule.sample(df, "借方金额")
        # 1-2月且金额>=10000: 10000, 50000, 200000 → 3 行，全部返回
        assert len(result) == 3
        assert (result["借方金额"].abs() >= 10000).all()

    def test_ratio_rule(self, sample_df):
        rule = RatioRule(percentage=0.5, min_count=1)
        result = rule.sample(sample_df, "借方金额")
        # 50% of 5 = 2-3
        assert 2 <= len(result) <= 3

    def test_ratio_rule_full(self, sample_df):
        rule = RatioRule(percentage=1.0)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 5

    def test_ratio_rule_zero(self, sample_df):
        rule = RatioRule(percentage=0.0)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 0

    def test_full_rule(self, sample_df):
        rule = FullRule()
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 5

    def test_max_count_rule(self, sample_df):
        """最大 N 笔：按金额降序取前 2"""
        rule = MaxCountRule(max_count=2)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 2
        assert result["借方金额"].abs().max() == 200000

    def test_max_count_rule_zero(self, sample_df):
        rule = MaxCountRule(max_count=0)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 0

    def test_extreme_rule(self, sample_df):
        """两端抽样：取最大的1笔+最小的1笔，剩余按比例补抽"""
        rule = ExtremeRule(top_n=1, bottom_n=1, fill_mode="ratio", fill_value=0.5)
        result = rule.sample(sample_df, "借方金额")
        # 最大1(200000) + 最小1(100) + 剩余3笔中50%≈1-2笔 = 3-4
        assert 3 <= len(result) <= 4
        # 必须包含最大和最小
        assert result["借方金额"].abs().max() == 200000
        assert result["借方金额"].abs().min() == 100

    def test_extreme_rule_fill_count(self, sample_df):
        """两端抽样 + 剩余按指定笔数补抽"""
        rule = ExtremeRule(top_n=1, bottom_n=1, fill_mode="count", fill_value=1)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) == 3  # 1大 + 1小 + 1补

    def test_extreme_rule_fill_zero(self, sample_df):
        """两端抽样 + 不补抽"""
        rule = ExtremeRule(top_n=1, bottom_n=1, fill_mode="count", fill_value=0)
        result = rule.sample(sample_df, "借方金额")
        assert len(result) <= 2  # 可能去重后只有1-2

    def test_groupby_top_level(self, sample_df):
        """全科目模式：按一级科目分组后逐组抽样"""
        # 一级科目: 1002(2笔), 6601(2笔), 1001(1笔)
        rule = RatioRule(percentage=1.0)  # 每组100%全抽
        rule.group_col = "一级科目"
        df = sample_df.copy()
        df["一级科目"] = ["1002", "1002", "6601", "6601", "1001"]
        result = rule.sample(df, "借方金额")
        # 全抽
        assert len(result) == 5


class TestBuildHelpers:
    def test_build_subject_filter_specific(self):
        f = build_subject_filter("specific", "1002, 6601")
        assert isinstance(f, SpecificFilter)
        assert f.tokens == ["1002", "6601"]

    def test_build_subject_filter_toplevel(self):
        f = build_subject_filter("toplevel", "1002")
        assert isinstance(f, TopLevelFilter)
        assert f.prefix == "1002"

    def test_build_subject_filter_fuzzy(self):
        f = build_subject_filter("fuzzy", "存款, 应付")
        assert isinstance(f, FuzzyFilter)
        assert f.keywords == ["存款", "应付"]

    def test_build_sample_rule_amount(self):
        r = build_sample_rule("amount", {"big_threshold": 1000, "small_ratio": 0.1})
        assert isinstance(r, AmountRule)

    def test_build_sample_rule_date(self):
        r = build_sample_rule("date", {"per_month_count": 5})
        assert isinstance(r, DateRule)

    def test_build_sample_rule_ratio(self):
        r = build_sample_rule("ratio", {"percentage": 0.1})
        assert isinstance(r, RatioRule)

    def test_build_sample_rule_full(self):
        r = build_sample_rule("full", {})
        assert isinstance(r, FullRule)


class TestIntegration:
    def test_execute_sampling_basic(self, sample_df):
        from core.journal_engine import JournalEngine
        engine = JournalEngine()
        config = SampleConfig(
            subject_filter=SpecificFilter(["1002"]),
            sample_rule=AmountRule(big_threshold=5000, small_ratio=0.0),
            date_col="日期",
            voucher_col="凭证号",
            summary_col="摘要",
            account_code_col="科目代码",
            account_name_col="科目名称",
            debit_col="借方金额",
            credit_col="贷方金额",
            abstract_col="摘要",
        )
        result = execute_sampling(sample_df, config, engine)
        assert "日期" in result.columns
        assert "凭证编号" in result.columns
        assert "业务内容" in result.columns
        assert "明细科目" in result.columns
        assert "对方科目" in result.columns
        assert "金额" in result.columns

    def test_execute_sampling_preserves_sign(self, sample_df):
        # 净额 = 借方 - 贷方，符号应保留
        from core.journal_engine import JournalEngine
        engine = JournalEngine()
        config = SampleConfig(
            subject_filter=SpecificFilter(["1002"]),
            sample_rule=FullRule(),
            date_col="日期",
            voucher_col="凭证号",
            summary_col="摘要",
            account_code_col="科目代码",
            account_name_col="科目名称",
            debit_col="借方金额",
            credit_col="贷方金额",
            abstract_col="摘要",
        )
        result = execute_sampling(sample_df, config, engine)
        # 抽查结果至少包含 1002 和 1002.01 两行（它们的净额都是正数）
        assert (result["金额"] >= 0).all()


class TestCounterpartInSampling:
    """对方科目应在完整数据上计算，避免过滤/抽样导致凭证不完整而为空"""

    @staticmethod
    def _voucher_df():
        # 一张两行凭证：借应收账款 / 贷营业收入
        return pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-15"],
            "凭证号": [1, 1],
            "科目代码": ["1122", "6001"],
            "科目名称": ["应收账款", "营业收入"],
            "摘要": ["销售商品", "销售商品"],
            "借方金额": [100000, 0],
            "贷方金额": [0, 99000],
        })

    def test_counterpart_survives_subject_filter(self):
        """科目过滤掉贷方行后，借方行对方科目仍来自完整凭证"""
        from core.journal_engine import JournalEngine
        config = SampleConfig(
            subject_filter=SpecificFilter(["1122"]),
            sample_rule=FullRule(),
            date_col="日期", voucher_col="凭证号", summary_col="摘要",
            account_code_col="科目代码", account_name_col="科目名称",
            debit_col="借方金额", credit_col="贷方金额", abstract_col="摘要",
        )
        result = execute_sampling(self._voucher_df(), config, JournalEngine())
        assert len(result) == 1
        assert result["对方科目"].iloc[0] == "营业收入"

    def test_counterpart_survives_partial_sample(self):
        """抽样只抽中凭证的一行时，对方科目仍来自完整凭证"""
        from core.journal_engine import JournalEngine
        config = SampleConfig(
            subject_filter=SpecificFilter(["1122", "6001"]),
            sample_rule=AmountRule(big_threshold=99999, small_ratio=0.0),
            date_col="日期", voucher_col="凭证号", summary_col="摘要",
            account_code_col="科目代码", account_name_col="科目名称",
            debit_col="借方金额", credit_col="贷方金额", abstract_col="摘要",
        )
        result = execute_sampling(self._voucher_df(), config, JournalEngine())
        assert len(result) == 1   # 只有 100000 大额行被抽中
        assert result["对方科目"].iloc[0] == "营业收入"
