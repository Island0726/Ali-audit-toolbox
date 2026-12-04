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
    StratifiedRule,
    SubjectFilter,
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

    def test_toplevel_by_level1_col(self, sample_df):
        """映射了一级科目列时：文字前缀改为按该列精确匹配

        场景还原：报表科目=使用权资产的 4 行中，2 行会计科目描述是
        “累计折旧-折旧-使用权资产”（不以“使用权资产”开头），
        老逻辑前缀匹配只能命中 2 行，按一级科目列精确匹配应命中 4 行。
        """
        df = sample_df.copy()
        # 模拟阿里打标数据：明细科目名称不同的行归入同一个报表科目
        df["报表科目"] = ["货币资金", "货币资金", "管理费用", "管理费用", "货币资金"]
        f = TopLevelFilter("管理费用")
        mask = f.apply(df, "科目代码", "科目名称", level1_col="报表科目")
        # 按报表科目列精确匹配：不管明细名称是否以“管理费用”开头
        assert mask.sum() == 2
        assert (df.loc[mask, "科目名称"] == "管理费用").all() or \
               (df.loc[mask, "科目名称"].str.contains("管理费用")).all()

    def test_toplevel_level1_col_digit_still_code_prefix(self, sample_df):
        """映射了一级科目列但输入纯数字：仍走科目代码前缀（老行为不变）"""
        df = sample_df.copy()
        df["报表科目"] = "x" * len(df)
        f = TopLevelFilter("1002")
        mask = f.apply(df, "科目代码", "科目名称", level1_col="报表科目")
        assert mask.sum() == 2

    def test_toplevel_level1_col_missing_column_falls_back(self, sample_df):
        """传入的 level1_col 不在表里：回退到名称前缀匹配（不报错）"""
        f = TopLevelFilter("管理费用")
        mask = f.apply(sample_df, "科目代码", "科目名称", level1_col="不存在的列")
        assert mask.sum() == 2

    def test_toplevel_level1_col_strips_whitespace(self):
        """一级科目列值带首尾空格时也能精确匹配"""
        df = pd.DataFrame({
            "科目代码": ["1713", "1602"],
            "科目名称": ["使用权资产", "累计折旧-折旧-使用权资产"],
            "报表科目": [" 使用权资产 ", "使用权资产"],
        })
        f = TopLevelFilter("使用权资产")
        mask = f.apply(df, "科目代码", "科目名称", level1_col="报表科目")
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

    def test_execute_sampling_excludes_zero_net(self):
        """净额（借-贷）为 0 的行不得进入抽查表"""
        from core.journal_engine import JournalEngine
        engine = JournalEngine()
        df = pd.DataFrame({
            "日期": ["2024-01-15"] * 3,
            "凭证号": [1, 2, 3],
            "科目代码": ["1002", "1002", "1002"],
            "科目名称": ["银行存款", "银行存款", "银行存款"],
            "摘要": ["正常流水", "借贷相抵", "无金额"],
            "借方金额": [10000, 500, 0],
            "贷方金额": [0, 500, 0],
        })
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
        result = execute_sampling(df, config, engine)
        # 只剩下净额非 0 的那一行，借贷相抵与无金额行均被剔除
        assert len(result) == 1
        assert (result["业务内容"] == "正常流水").all()

    def test_execute_sampling_zero_net_guard_without_amount_cols(self):
        """未映射借贷金额列时不剔除（净额恒为 0，否则会清空全部结果）"""
        from core.journal_engine import JournalEngine
        engine = JournalEngine()
        df = pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-16"],
            "凭证号": [1, 2],
            "科目代码": ["1002", "1002"],
            "科目名称": ["银行存款", "银行存款"],
            "摘要": ["a", "b"],
        })
        config = SampleConfig(
            subject_filter=SpecificFilter(["1002"]),
            sample_rule=FullRule(),
            date_col="日期",
            voucher_col="凭证号",
            summary_col="摘要",
            account_code_col="科目代码",
            account_name_col="科目名称",
            debit_col="",
            credit_col="",
            abstract_col="摘要",
        )
        result = execute_sampling(df, config, engine)
        assert len(result) == 2


class TestStratifiedRule:
    """分层抽样：5 层金额区间，每层随机或大额优先抽 N 笔"""

    @staticmethod
    def _tier_df():
        # 金额：层内多笔可抽、层外有一笔
        return pd.DataFrame({
            "日期": ["2024-01-01"] * 8,
            "凭证号": range(1, 9),
            "科目代码": ["1002"] * 8,
            "科目名称": ["银行存款"] * 8,
            "摘要": [f"v{i}" for i in range(1, 9)],
            # 净额绝对值：0.5(层外) 100 800 2000 3000 50000 80000 999999(层外)
            "借方金额": [0.5, 100, 800, 2000, 3000, 50000, 80000, 999999],
            "贷方金额": [0] * 8,
        })

    @staticmethod
    def _config(df, rule):
        return SampleConfig(
            subject_filter=SubjectFilter(mode="all"),
            sample_rule=rule,
            date_col="日期",
            voucher_col="凭证号",
            summary_col="摘要",
            account_code_col="科目代码",
            account_name_col="科目名称",
            debit_col="借方金额",
            credit_col="贷方金额",
            abstract_col="摘要",
        ), df

    def test_stratified_basic_exclude_outside(self):
        """层内各抽设定数量，层外（低于第1层下限/高于最后一层上限）不进结果"""
        from core.journal_engine import JournalEngine
        rule = StratifiedRule(tiers=[
            {"start": 50, "end": 1000, "count": 2},
            {"start": 1000, "end": 10000, "count": 1},
            {"start": 10000, "end": 100000, "count": 1},
        ])
        df = self._tier_df()
        config, df = self._config(df, rule)
        result = execute_sampling(df, config, JournalEngine())
        amts = sorted(result["金额"].abs())
        # 层1取2笔(100,800)、层2取1笔(2000或3000)、层3取1笔(50000或80000)
        # 0.5 和 999999 均不在任何层 → 被排除
        assert len(result) == 4
        assert amts[0] == 100 and amts[1] == 800
        assert 1000 <= amts[2] <= 10000
        assert 10000 < amts[3] <= 100000

    def test_stratified_count_exceeds_tier_size_takes_all(self):
        """层内凭证数 ≤ 设置数量时全量抽出"""
        rule = StratifiedRule(tiers=[{"start": 0, "end": 1000, "count": 99}])
        df = self._tier_df()
        picked = rule.sample(df, "借方金额")
        picked_amts = picked["借方金额"].abs()
        assert sorted(picked_amts[picked_amts <= 1000]) == [0.5, 100.0, 800.0]

    def test_stratified_overlap_no_duplicates(self):
        """层区间重叠时，行按层 1→5 顺序归属到第一个命中的层，不重复"""
        rule = StratifiedRule(tiers=[
            {"start": 0, "end": 5000, "count": 99},
            {"start": 1000, "end": 10000, "count": 99},
        ])
        df = self._tier_df()
        picked = rule.sample(df, "借方金额")
        # 0.5/100/800/2000/3000 都被层1覆盖；50000/80000/999999 不在任何层被排除
        assert sorted(picked["借方金额"].abs()) == [0.5, 100.0, 800.0, 2000.0, 3000.0]
        assert not picked["凭证号"].duplicated().any()

    def test_stratified_top_n_mode_deterministic(self):
        """top_n 模式：每层按金额绝对值降序取前 N 笔，结果确定"""
        rule = StratifiedRule(
            tiers=[{"start": 1000, "end": 10000, "count": 1}],
            pick_mode="top_n")
        df = self._tier_df()
        picked = rule.sample(df, "借方金额")
        assert len(picked) == 1
        assert picked["借方金额"].abs().iloc[0] == 3000

    def test_stratified_random_not_reproducible(self):
        """随机模式不设固定种子：连续两次运行结果应不同（抽一半排列组合几乎必然不同）"""
        rule = StratifiedRule(tiers=[{"start": 0, "end": 1000, "count": 1}])
        df = pd.DataFrame({
            "借方金额": [100.0, 200.0, 300.0, 400.0, 500.0,
                      600.0, 700.0, 800.0, 900.0, 1000.0],
        })
        picks = {tuple(rule.sample(df, "借方金额")["借方金额"].round(2)) for _ in range(20)}
        assert len(picks) > 1

    def test_stratified_invalid_or_empty_tiers_skipped(self):
        """起止留空/非法/数量≤0 的层跳过；千分位逗号可用"""
        rule = StratifiedRule(tiers=[
            {"start": "", "end": 100, "count": 5},
            {"start": "abc", "end": 100, "count": 5},
            {"start": 100, "end": 200, "count": 0},
            {"start": "1,000", "end": "10,000", "count": "2"},  # 千分位逗号可用
        ])
        df = self._tier_df()
        picked = rule.sample(df, "借方金额")
        # 只有第4层有效：命中 2000、3000，top_n 之外默认随机取 2 笔
        assert len(picked) == 2
        assert set(picked["借方金额"].abs()) <= {2000.0, 3000.0}

    def test_stratified_reversed_bounds_swapped(self):
        """起止填反时自动交换，不报错不漏抽"""
        rule = StratifiedRule(tiers=[{"start": 1000, "end": 50, "count": 99}])
        df = self._tier_df()
        picked = rule.sample(df, "借方金额")
        assert sorted(picked["借方金额"].abs()) == [100.0, 800.0]

    def test_stratified_grouped_by_top_level(self):
        """全科目分组时：每个一级科目内部独立分层抽样"""
        df = self._tier_df()
        df["一级科目"] = ["A"] * 4 + ["B"] * 4
        rule = StratifiedRule(tiers=[{"start": 0, "end": 100000, "count": 1}],
                              pick_mode="top_n")
        rule.group_col = "一级科目"
        picked = rule.sample(df, "借方金额")
        # A组最大2000，B组最大80000，各取1笔
        assert sorted(picked["借方金额"].abs()) == [2000.0, 80000.0]

    def test_build_sample_rule_stratified(self):
        rule = build_sample_rule("stratified", {
            "tiers": [{"start": 0, "end": 1000, "count": 5}],
            "pick_mode": "top_n",
        })
        assert isinstance(rule, StratifiedRule)
        assert rule.pick_mode == "top_n"
        assert len(rule.tiers) == 1


class TestExtremeSignedMode:
    """两端抽样带符号口径：最大=最正前N，最小=最负前N（红冲行进最小端）"""

    @staticmethod
    def _signed_df():
        df = pd.DataFrame({
            "日期": ["2024-01-01"] * 8,
            "凭证号": range(1, 9),
            "摘要": ["计提", "红冲大", "红冲小", "正常大", "正常中", "小额1", "小额2", "小额3"],
            "借方金额": [0, 0, 0, 5000, 3000, 100, 200, 300],
            "贷方金额": [9000, 800, 500, 0, 0, 0, 0, 0],
        })
        # 与 execute_sampling 一致：排序列为净额（借-贷）
        df["__净额__"] = df["借方金额"] - df["贷方金额"]
        return df
        # 净额: -9000, -800, -500, 5000, 3000, 100, 200, 300

    def test_signed_mode_picks_most_negative_as_bottom(self):
        rule = ExtremeRule(top_n=2, bottom_n=2, fill_mode="count", fill_value=0,
                           value_mode="signed")
        picked = rule.sample(self._signed_df(), "__净额__")
        amts = set(picked["__净额__"])
        # 最大2笔：5000, 3000；最小2笔：-9000, -800（红冲行）
        assert amts == {5000, 3000, -9000, -800}

    def test_abs_mode_default_unchanged(self):
        """不传 value_mode 时默认 abs：最大端含计提-9000，最小端是绝对值最小（100,200）"""
        rule = ExtremeRule(top_n=2, bottom_n=2, fill_mode="count", fill_value=0)
        picked = rule.sample(self._signed_df(), "__净额__")
        net = set(picked["__净额__"])
        # abs最大2笔: 9000(计提), 5000；abs最小2笔: 100, 200
        assert net == {-9000, 5000, 100, 200}

    def test_signed_mode_red_rows_stable_in_bottom(self):
        """带符号口径下，红冲行（净额为负）稳定进入最小端，不会被漏掉"""
        rule = ExtremeRule(top_n=3, bottom_n=3, fill_mode="count", fill_value=0,
                           value_mode="signed")
        picked = rule.sample(self._signed_df(), "__净额__")
        net = set(picked["__净额__"])
        assert {-9000, -800, -500} <= net  # 三笔负数全部进最小端

    def test_signed_mode_bottom_never_mixes_positives(self):
        """负数不足N笔时最小端只全取负数，不拿小正数凑数"""
        rule = ExtremeRule(top_n=1, bottom_n=5, fill_mode="count", fill_value=0,
                           value_mode="signed")
        picked = rule.sample(self._signed_df(), "__净额__")
        net = set(picked["__净额__"])
        bottom = {v for v in net if v < 0}
        assert bottom == {-9000, -800, -500}  # 只有3笔负数，全取
        assert net == {-9000, -800, -500, 5000}  # 最大端=最大正数1笔，无小正数混入

    def test_signed_mode_no_negatives_bottom_empty(self):
        """全部为正数时最小端为空，不报错"""
        df = pd.DataFrame({
            "凭证号": range(1, 4),
            "借方金额": [100.0, 5000.0, 300.0],
            "贷方金额": [0, 0, 0],
        })
        df["__净额__"] = df["借方金额"] - df["贷方金额"]
        rule = ExtremeRule(top_n=2, bottom_n=5, fill_mode="count", fill_value=0,
                           value_mode="signed")
        picked = rule.sample(df, "__净额__")
        assert len(picked) == 2
        assert (picked["__净额__"] > 0).all()

    def test_signed_mode_overlap_dedup(self):
        """两端数量之和超过总行数时去重，不产生重复行"""
        rule = ExtremeRule(top_n=20, bottom_n=20, fill_mode="count", fill_value=0,
                           value_mode="signed")
        df = self._signed_df()
        picked = rule.sample(df, "__净额__")
        assert len(picked) == len(df)
        assert not picked["凭证号"].duplicated().any()

    def test_build_sample_rule_extreme_value_mode(self):
        rule = build_sample_rule("extreme", {
            "top_n": 5, "bottom_n": 5, "fill_mode": "count", "fill_value": 0,
            "value_mode": "signed",
        })
        assert isinstance(rule, ExtremeRule)
        assert rule.value_mode == "signed"
        rule2 = build_sample_rule("extreme", {
            "top_n": 5, "bottom_n": 5, "fill_mode": "count", "fill_value": 0,
        })
        assert rule2.value_mode == "abs"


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

    def test_counterpart_prefers_raw_source_column(self):
        """原始数据已有对方科目时，应逐行直接带出。"""
        from core.journal_engine import JournalEngine

        df = self._voucher_df()
        df["对方科目"] = ["原始应收对方", "原始收入对方"]
        config = SampleConfig(
            subject_filter=SpecificFilter(["1122"]), sample_rule=FullRule(),
            date_col="日期", voucher_col="凭证号", summary_col="摘要",
            account_code_col="科目代码", account_name_col="科目名称",
            debit_col="借方金额", credit_col="贷方金额", abstract_col="摘要",
        )
        result = execute_sampling(df, config, JournalEngine())
        assert result["对方科目"].iloc[0] == "原始应收对方"

    def test_counterpart_uses_mapped_level1_without_raw_column(self):
        """没有原始对方科目时，应使用用户映射的一级科目计算。"""
        from core.journal_engine import JournalEngine

        df = self._voucher_df()
        df["一级科目"] = ["应收类", "收入类"]
        config = SampleConfig(
            subject_filter=SpecificFilter(["1122"]), sample_rule=FullRule(),
            date_col="日期", voucher_col="凭证号", summary_col="摘要",
            account_code_col="科目代码", account_name_col="科目名称", level1_col="一级科目",
            debit_col="借方金额", credit_col="贷方金额", abstract_col="摘要",
        )
        result = execute_sampling(df, config, JournalEngine())
        assert result["对方科目"].iloc[0] == "收入类"
