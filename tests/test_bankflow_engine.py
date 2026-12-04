"""BankflowEngine 单元测试"""
from __future__ import annotations

import pandas as pd
import pytest

from core.bankflow_engine import (
    BankConfig,
    BankProcessor,
    GLConfig,
    GLProcessor,
    ReconciliationEngine,
    format_date,
    safe_float,
)

# ── 模块级共享 fixture（多测试类复用） ──

@pytest.fixture
def sample_gl():
    """序时帐：1002 银行存款的借/贷记录，含对方户名列（L1 匹配需要）"""
    return pd.DataFrame({
        "日期": ["2025-01-15", "2025-01-20", "2025-02-05"],
        "凭证号": [1, 2, 3],
        "科目代码": ["1002", "1002", "1002"],
        "科目名称": ["银行存款", "银行存款", "银行存款"],
        "摘要": ["收到京东回款", "支付货款", "收到阿里回款"],
        "借方金额": [1000, 0, 5000],
        "贷方金额": [0, 500, 0],
        "对方科目": ["应收账款", "应付账款", "应收账款"],
        "往来单位": ["京东", "供应商A", "阿里巴巴"],
    })


@pytest.fixture
def sample_bank():
    """银行流水：相同日期、相同金额的对手"""
    return pd.DataFrame({
        "交易日期": ["2025-01-15", "2025-01-20", "2025-02-05", "2025-02-10"],
        "收入金额": [1000, 0, 5000, 200],
        "支出金额": [0, 500, 0, 0],
        "对方户名": ["京东", "供应商A", "阿里巴巴", "某客户"],
        "摘要": ["收到回款", "付货款", "收款", "测试"],
    })


@pytest.fixture
def gl_cfg(sample_gl, tmp_path):
    gl_file = tmp_path / "gl.xlsx"
    sample_gl.to_excel(gl_file, index=False)
    return GLConfig(
        file_path=str(gl_file),
        date_col="日期",
        voucher_col="凭证号",
        subject_code_col="科目代码",
        subject_name_col="科目名称",
        summary_col="摘要",
        debit_col="借方金额",
        credit_col="贷方金额",
        counterparty_col="往来单位",
        bank_subjects=["1002"],
    )


@pytest.fixture
def bank_cfg(sample_bank, tmp_path):
    bank_file = tmp_path / "bank.xlsx"
    sample_bank.to_excel(bank_file, index=False)
    return BankConfig(
        file_path=str(bank_file),
        date_col="交易日期",
        income_col="收入金额",
        expense_col="支出金额",
        counterparty_col="对方户名",
        summary_col="摘要",
    )


class TestUtility:
    """工具函数测试"""

    def test_safe_float(self):
        assert safe_float("123.45") == 123.45
        assert safe_float("1,234.56") == 1234.56
        assert safe_float("") == 0.0
        assert safe_float(None) == 0.0
        assert safe_float(float("nan")) == 0.0
        assert safe_float("abc") == 0.0

    def test_format_date(self):
        assert format_date("2025-01-15") == "2025-01-15"
        assert format_date("2025/01/15") == "2025-01-15"
        assert format_date("2025.01.15") == "2025-01-15"
        assert format_date("20250115") == "2025-01-15"
        assert format_date("2025年1月15日") == "2025-01-15"
        assert format_date(None) is None
        assert format_date("") is None
        assert format_date("invalid") is None


class TestReconciliation:
    """核对引擎集成测试"""

    def test_gl_processor(self, gl_cfg):
        proc = GLProcessor(gl_cfg)
        df = proc.load()
        assert len(df) == 3
        assert "__net_amount__" in df.columns
        assert "__partner__" in df.columns

    def test_bank_processor(self, bank_cfg):
        proc = BankProcessor(bank_cfg)
        df = proc.load()
        assert len(df) == 4
        assert "__bank_amount__" in df.columns
        assert "__bank_partner__" in df.columns
        # 第 4 行是噪音（金额 200，对方"某客户"）—— 应该被加载但不被匹配

    def test_l1_match_by_partner(self, gl_cfg, bank_cfg):
        """L1：交易对手精准匹配"""
        gl = GLProcessor(gl_cfg).load()
        bank = BankProcessor(bank_cfg).load()
        engine = ReconciliationEngine(bank, gl)
        engine.run()

        # 京东 1000 (L1) 和 阿里巴巴 5000 (L1) 应该被匹配
        l1_count = sum(1 for d in engine.full_bank['match_desc'].dropna()
                       if str(d).startswith('L1'))
        assert l1_count >= 2

    def test_l8_match_by_amount_only(self, gl_cfg, bank_cfg):
        """L8：同月同金额暴力匹配（无对手）"""
        # 修改对手让 L1 失效，看 L8 是否仍能匹配
        gl_cfg.subject_code_col = "科目代码"
        bank_cfg.counterparty_col = ""  # 关闭对手

        gl = GLProcessor(gl_cfg).load()
        bank = BankProcessor(bank_cfg).load()
        engine = ReconciliationEngine(bank, gl)
        engine.run()

        matched = engine.full_bank['matched_id'].notna().sum()
        assert matched >= 2  # 至少匹配 2 笔（金额 + 月份）

    def test_full_run(self, gl_cfg, bank_cfg):
        """完整运行：返回摘要和明细"""
        gl = GLProcessor(gl_cfg).load()
        bank = BankProcessor(bank_cfg).load()
        engine = ReconciliationEngine(bank, gl)
        df_summary, df_detail = engine.run()

        assert not df_summary.empty
        assert not df_detail.empty
        assert "核对状态" in df_detail.columns


class TestSplitMode:
    """拆分模式：客商在对方科目行的辅助核算列中，按凭证拆分提取"""

    @pytest.fixture
    def gl_split_cfg(self, tmp_path):
        """凭证1：借银行存款300，贷应收(京东)200[客户=京东]，贷应收(阿里)100[客户=阿里巴巴]"""
        df = pd.DataFrame({
            "日期": ["2025-01-15", "2025-01-15", "2025-01-15"],
            "凭证号": [1, 1, 1],
            "科目代码": ["1002", "1122", "1122"],
            "摘要": ["收款", "京东货款", "阿里货款"],
            "借方金额": [300, 0, 0],
            "贷方金额": [0, 200, 100],
            "客户": ["", "京东", "阿里巴巴"],
        })
        p = tmp_path / "gl_split.xlsx"
        df.to_excel(p, index=False)
        return GLConfig(
            file_path=str(p), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", summary_col="摘要",
            debit_col="借方金额", credit_col="贷方金额",
            partner_helper_col="客户", bank_subjects=["1002"],
        )

    def test_split_by_partner(self, gl_split_cfg):
        """一借两贷 → 拆成 2 条带客商记录，金额按比例分配且总额不变"""
        df = GLProcessor(gl_split_cfg).load()
        assert len(df) == 2
        assert set(df["__partner__"]) == {"京东", "阿里巴巴"}
        # 比例分配：300 * 200/300 = 200，300 * 100/300 = 100
        amounts = sorted(df["__net_amount__"].tolist())
        assert amounts == [100.0, 200.0]
        assert abs(df["__net_amount__"].sum() - 300.0) < 0.005  # 无残差
        assert (df["__split_status__"] == "已拆分").all()

    def test_split_mode_matches_bank(self, gl_split_cfg, tmp_path):
        """拆分出的两条记录应与银行两笔流水 L1 精准匹配"""
        bank = pd.DataFrame({
            "交易日期": ["2025-01-15", "2025-01-15"],
            "收入金额": [200, 100],
            "支出金额": [0, 0],
            "对方户名": ["京东", "阿里巴巴"],
        })
        bp = tmp_path / "bank_split.xlsx"
        bank.to_excel(bp, index=False)
        df_bank = BankProcessor(BankConfig(
            file_path=str(bp), date_col="交易日期", income_col="收入金额",
            expense_col="支出金额", counterparty_col="对方户名")).load()

        df_gl = GLProcessor(gl_split_cfg).load()
        engine = ReconciliationEngine(df_bank, df_gl)
        engine.run()
        l1 = sum(1 for d in engine.full_gl["match_desc"].dropna()
                 if str(d).startswith("L1"))
        assert l1 == 2
        assert engine.full_bank["matched_id"].notna().all()

    def test_internal_transfer_kept(self, tmp_path):
        """内部转账（同凭证借贷银行存款，净额0）→ 保留毛额行"""
        df = pd.DataFrame({
            "日期": ["2025-01-15", "2025-01-15"],
            "凭证号": [5, 5],
            "科目代码": ["1002", "1002"],
            "摘要": ["转存", "转存"],
            "借方金额": [100, 0],
            "贷方金额": [0, 100],
        })
        p = tmp_path / "gl_transfer.xlsx"
        df.to_excel(p, index=False)
        cfg = GLConfig(
            file_path=str(p), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", summary_col="摘要",
            debit_col="借方金额", credit_col="贷方金额",
            partner_helper_col="客户", bank_subjects=["1002"])
        out = GLProcessor(cfg).load()
        assert len(out) == 2  # 毛额行都保留


class TestNewLayers:
    """新增匹配层 L4 / L7"""

    def test_l4_partner_aggregation(self):
        """L4：同日同客商多对多汇总（各自行金额不等但合计相等）"""
        gl = pd.DataFrame({
            "__link_comp__": ["默认公司"] * 3, "__link_acc__": ["默认账户"] * 3,
            "__date__": ["2025-01-10"] * 3, "__voucher__": ["1", "2", "3"],
            "__net_amount__": [-300.0, -200.0, -500.0],
            "__partner__": ["京东", "京东", "某他方"],
            "__summary__": ["", "", ""], "__partner_raw__": [None, None, None],
        })
        bank = pd.DataFrame({
            "__link_comp__": ["默认公司"] * 2, "__link_acc__": ["默认账户"] * 2,
            "__bank_date__": ["2025-01-10"] * 2,
            "__bank_amount__": [-250.0, -250.0],
            "__bank_partner__": ["京东", "京东"], "__bank_summary__": ["", ""],
        })
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L4", 0) >= 1
        assert engine.full_bank["matched_id"].notna().all()

    def test_l7_month_aggregation(self):
        """L7：同客商多笔整月汇总 = GL 一笔（无 GL 客商时 L4/L3 不触发）"""
        gl = pd.DataFrame({
            "__link_comp__": ["默认公司"], "__link_acc__": ["默认账户"],
            "__date__": ["2025-01-31"], "__voucher__": ["9"],
            "__net_amount__": [-500.0], "__partner__": [""],
            "__summary__": [""], "__partner_raw__": [None],
        })
        bank = pd.DataFrame({
            "__link_comp__": ["默认公司"] * 3, "__link_acc__": ["默认账户"] * 3,
            "__bank_date__": ["2025-01-05", "2025-01-12", "2025-01-20"],
            "__bank_amount__": [-100.0, -150.0, -250.0],
            "__bank_partner__": ["物业费", "物业费", "物业费"],
            "__bank_summary__": ["", "", ""],
        })
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L7", 0) >= 1
        assert engine.full_gl["matched_id"].notna().all()


class TestMultiAccount:
    """多账户分组核对"""

    def test_two_accounts_separate(self):
        gl = pd.DataFrame({
            "__link_comp__": ["默认公司"] * 2, "__link_acc__": ["A001", "B002"],
            "__date__": ["2025-01-10", "2025-01-10"],
            "__voucher__": ["1", "2"],
            "__net_amount__": [100.0, 200.0],
            "__partner__": ["京东", "京东"], "__summary__": ["", ""],
            "__partner_raw__": [None, None],
        })
        bank = pd.DataFrame({
            "__link_comp__": ["默认公司"] * 2, "__link_acc__": ["A001", "B002"],
            "__bank_date__": ["2025-01-10", "2025-01-10"],
            "__bank_amount__": [100.0, 200.0],
            "__bank_partner__": ["京东", "京东"], "__bank_summary__": ["", ""],
        })
        engine = ReconciliationEngine(bank, gl)
        summary, _ = engine.run()
        assert len(summary) == 2  # 每账户一行
        assert set(summary["账号"]) == {"A001", "B002"}
        assert engine.full_bank["matched_id"].notna().all()


class TestFilters:
    """日期范围 / 主体过滤 / 日期校验 / 必填列校验"""

    def test_date_range_filter(self, gl_cfg):
        gl_cfg.date_range = "2025-01-01,2025-01-31"
        df = GLProcessor(gl_cfg).load()
        assert len(df) == 2  # 只剩 1 月两笔

    def test_date_range_bad_col_raises(self, gl_cfg):
        gl_cfg.date_range = "2025-01-01,2025-06-30"
        gl_cfg.date_col = "不存在的列"
        with pytest.raises(ValueError, match="日期范围"):
            GLProcessor(gl_cfg).load()

    def test_entity_filter(self, gl_cfg):
        gl_cfg.entity_filter = "摘要,收到京东回款"
        df = GLProcessor(gl_cfg).load()
        assert len(df) == 1

    def test_bad_dates_raise(self, tmp_path):
        df = pd.DataFrame({
            "日期": ["垃圾数据", "垃圾数据", "2025-01-15"],
            "凭证号": [1, 2, 3],
            "科目代码": ["1002"] * 3,
            "借方金额": [100, 0, 500],
            "贷方金额": [0, 100, 0],
        })
        p = tmp_path / "gl_bad_date.xlsx"
        df.to_excel(p, index=False)
        cfg = GLConfig(
            file_path=str(p), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", bank_subjects=["1002"])
        with pytest.raises(ValueError, match="日期"):
            GLProcessor(cfg).load()

    def test_missing_required_col_raises(self, gl_cfg):
        gl_cfg.debit_col = "不存在的列"
        with pytest.raises(ValueError, match="配置错误"):
            GLProcessor(gl_cfg).load()


class TestDetailEnhancements:
    """明细增强：原始列保留 + 交易对手核对"""

    def test_detail_columns(self, gl_cfg, bank_cfg):
        gl = GLProcessor(gl_cfg).load()
        bank = BankProcessor(bank_cfg).load()
        engine = ReconciliationEngine(bank, gl, gl_cfg=gl_cfg, bank_cfg=bank_cfg)
        _, detail = engine.run()
        assert "核对状态" in detail.columns
        assert "交易对手核对" in detail.columns
        # 原始列保留（带前缀）
        assert any(c.startswith("银行流水_") for c in detail.columns)
        assert any(c.startswith("序时账_") for c in detail.columns)
        matched = detail[detail["核对状态"] == "已匹配"]
        assert (matched["交易对手核对"] == "一致").all()

    def test_partner_check_mismatch(self):
        status = ReconciliationEngine(pd.DataFrame(), pd.DataFrame()) \
            .get_partner_check_status("L6:同月金额-独一",
                                      "北京华为技术有限公司", "深圳腾讯科技有限公司")
        assert status == "不一致"


class TestIntegrityGuards:
    """匹配数据完整性：一行只能消费一次、匹配编号两侧成对。"""

    @staticmethod
    def _standard_gl(amounts, partners, dates=None, accounts=None):
        n = len(amounts)
        return pd.DataFrame({
            "__link_comp__": ["默认公司"] * n,
            "__link_acc__": accounts or ["默认账户"] * n,
            "__date__": dates or ["2025-01-10"] * n,
            "__voucher__": [str(i + 1) for i in range(n)],
            "__net_amount__": amounts,
            "__partner__": partners,
            "__summary__": [""] * n,
            "__partner_raw__": partners,
        })

    @staticmethod
    def _standard_bank(amounts, partners, dates=None, accounts=None):
        n = len(amounts)
        return pd.DataFrame({
            "__link_comp__": ["默认公司"] * n,
            "__link_acc__": accounts or ["默认账户"] * n,
            "__bank_date__": dates or ["2025-01-10"] * n,
            "__bank_amount__": amounts,
            "__bank_partner__": partners,
            "__bank_summary__": [""] * n,
        })

    def test_l3_does_not_reuse_gl_subset(self):
        """两笔相同银行记录不能重复消费同一组 GL 40+60。"""
        gl = self._standard_gl([40.0, 60.0], ["客户甲", "客户甲"])
        bank = self._standard_bank([100.0, 100.0], ["客户甲", "客户甲"])
        engine = ReconciliationEngine(bank, gl)
        engine.run()

        assert engine.full_bank["matched_id"].notna().sum() == 1
        assert engine.full_gl["matched_id"].notna().sum() == 2
        assert set(engine.full_bank["matched_id"].dropna()) == \
               set(engine.full_gl["matched_id"].dropna())

    def test_l5_fuzzy_semantic(self):
        """名称高度相似但互不包含时应由 L5 匹配，而不是 L1。"""
        gl = self._standard_gl([100.0], ["阿里巴巴网络技术有限公司"])
        bank = self._standard_bank([100.0], ["阿里巴巴网络科技有限公司"])
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L5", 0) == 1
        assert str(engine.full_bank.iloc[0]["match_desc"]).startswith("L5")

    def test_l6_requires_both_sides_unique(self):
        """同月重复金额不得标为 L6“独一”；可留给后续 L8 低置信度层。"""
        gl = self._standard_gl([100.0, 100.0], ["", ""])
        bank = self._standard_bank([100.0, 100.0], ["", ""])
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L6", 0) == 0
        assert engine.l_stats.get("L8", 0) == 2

    def test_l8_nearest_candidates_use_absolute_day_distance(self):
        """超过40个候选时，最近日期的精确金额不能被更早远期记录挤出候选集。"""
        gl = self._standard_gl(
            [7.0] * 40 + [999.0], [""] * 41,
            dates=["2025-01-01"] * 40 + ["2025-01-14"],
        )
        # 两笔相同金额让 L6 因“不独一”跳过；L8 应匹配其中一笔。
        bank = self._standard_bank(
            [999.0, 999.0], ["", ""],
            dates=["2025-01-15", "2025-01-15"],
        )
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L6", 0) == 0
        assert engine.l_stats.get("L8", 0) == 1
        assert engine.full_bank["matched_id"].notna().sum() == 1


class TestCrossMonthBoundary:
    def test_l9_matches_month_end_to_next_month_start_only(self):
        gl = TestIntegrityGuards._standard_gl(
            [100.0], ["客户甲"], dates=["2025-01-31"])
        bank = TestIntegrityGuards._standard_bank(
            [100.0], ["客户甲"], dates=["2025-02-01"])
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.l_stats.get("L9", 0) == 1
        assert engine.l_stats.get("L1", 0) == 0  # 跨月只计 L9，不重复计 L1
        assert str(engine.full_bank.iloc[0]["match_desc"]).startswith("L9:跨月-")

    def test_l9_rejects_month_start_to_previous_month_start(self):
        gl = TestIntegrityGuards._standard_gl(
            [100.0], ["客户甲"], dates=["2025-01-01"])
        bank = TestIntegrityGuards._standard_bank(
            [100.0], ["客户甲"], dates=["2025-02-01"])
        engine = ReconciliationEngine(bank, gl)
        engine.run()
        assert engine.full_bank["matched_id"].isna().all()
        assert engine.full_gl["matched_id"].isna().all()
        assert engine.l_stats.get("L9", 0) == 0


class TestSplitSafety:
    def test_multiple_bank_accounts_consume_counter_rows_once(self, tmp_path):
        """同凭证多银行账户：客商合计与账户合计均守恒，不重复消费对方行。"""
        df = pd.DataFrame({
            "日期": ["2025-01-15"] * 4,
            "凭证号": [1] * 4,
            "科目代码": ["1002", "1002", "1122", "1122"],
            "借方金额": [120, 80, 0, 0],
            "贷方金额": [0, 0, 100, 100],
            "银行账号": ["A", "B", "", ""],
            "客户": ["", "", "客户X", "客户Y"],
        })
        path = tmp_path / "multi_account_voucher.xlsx"
        df.to_excel(path, index=False)
        cfg = GLConfig(
            file_path=str(path), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", partner_helper_col="客户",
            account_col="银行账号", bank_subjects=["1002"],
        )
        out = GLProcessor(cfg).load()
        assert len(out) == 4
        assert out.groupby("__link_acc__")["__net_amount__"].sum().to_dict() == {
            "A": 120.0, "B": 80.0,
        }
        assert out.groupby("__partner__")["__net_amount__"].sum().to_dict() == {
            "客户X": 100.0, "客户Y": 100.0,
        }
        assert set(out["__orig_idx__"]) == {0, 1}
        assert (out["__net_amount__"] > 0).all()

    def test_direct_column_empty_on_bank_rows_falls_back_to_split(self, tmp_path):
        df = pd.DataFrame({
            "日期": ["2025-01-15"] * 3,
            "凭证号": [1] * 3,
            "科目代码": ["1002", "1122", "1122"],
            "借方金额": [300, 0, 0],
            "贷方金额": [0, 200, 100],
            "客户名称": ["", "京东", "阿里巴巴"],
        })
        path = tmp_path / "fallback_split.xlsx"
        df.to_excel(path, index=False)
        cfg = GLConfig(
            file_path=str(path), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", counterparty_col="客户名称",
            partner_helper_col="客户名称", bank_subjects=["1002"],
        )
        proc = GLProcessor(cfg)
        out = proc.load()
        assert set(out["__partner__"]) == {"京东", "阿里巴巴"}
        assert any("改用客商辅助项拆分模式" in w for w in proc.warnings)

    def test_mixed_direct_and_split_vouchers_choose_mode_per_voucher(self, tmp_path):
        """部分凭证有直接对手、部分仅有辅助客商时，后者仍必须拆分。"""
        df = pd.DataFrame({
            "日期": ["2025-01-15"] * 5,
            "凭证号": [1, 1, 2, 2, 2],
            "科目代码": ["1002", "1122", "1002", "1122", "1122"],
            "借方金额": [100, 0, 300, 0, 0],
            "贷方金额": [0, 100, 0, 200, 100],
            "交易对手": ["直接客户", "", "", "", ""],
            "客户": ["", "直接客户", "", "京东", "阿里巴巴"],
        })
        path = tmp_path / "mixed_modes.xlsx"
        df.to_excel(path, index=False)
        cfg = GLConfig(
            file_path=str(path), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", counterparty_col="交易对手",
            partner_helper_col="客户", bank_subjects=["1002"],
        )
        proc = GLProcessor(cfg)
        out = proc.load()
        assert set(out["__partner__"]) == {"直接客户", "京东", "阿里巴巴"}
        assert len(out[out["__voucher__"] == "1"]) == 1
        assert len(out[out["__voucher__"] == "2"]) == 2
        assert any("动态选择直接/拆分模式" in w for w in proc.warnings)

    def test_partial_direct_values_in_same_voucher_are_preserved(self, tmp_path):
        """同凭证一条已知直接对手、一条缺失：已知值不得被辅助客商覆盖。"""
        df = pd.DataFrame({
            "日期": ["2025-01-15"] * 4,
            "凭证号": [1] * 4,
            "科目代码": ["1002", "1002", "1122", "1122"],
            "借方金额": [100, 200, 0, 0],
            "贷方金额": [0, 0, 100, 200],
            "交易对手": ["客户甲", "", "", ""],
            "客户": ["", "", "客户甲", "客户乙"],
        })
        path = tmp_path / "partial_direct_same_voucher.xlsx"
        df.to_excel(path, index=False)
        proc = GLProcessor(GLConfig(
            file_path=str(path), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", counterparty_col="交易对手",
            partner_helper_col="客户", bank_subjects=["1002"],
        ))
        out = proc.load()
        assert len(out) == 2
        assert set(out["__partner__"]) == {"客户甲", "客户乙"}
        known = out[out["__net_amount__"] == 100].iloc[0]
        missing = out[out["__net_amount__"] == 200].iloc[0]
        assert known["__partner__"] == "客户甲"
        assert missing["__partner__"] == "客户乙"

    def test_split_preserves_debit_and_credit_gross_amounts(self, tmp_path):
        """原银行行同时有借贷额时，拆分前后借方、贷方、净额分别守恒。"""
        df = pd.DataFrame({
            "日期": ["2025-01-15"] * 3,
            "凭证号": [1] * 3,
            "科目代码": ["1002", "1122", "1122"],
            "借方金额": [100, 0, 0],
            "贷方金额": [20, 50, 30],
            "客户": ["", "客户X", "客户Y"],
        })
        path = tmp_path / "gross_preserve.xlsx"
        df.to_excel(path, index=False)
        out = GLProcessor(GLConfig(
            file_path=str(path), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", partner_helper_col="客户",
            bank_subjects=["1002"],
        )).load()
        assert len(out) == 2
        assert out["__debit__"].sum() == pytest.approx(100.0)
        assert out["__credit__"].sum() == pytest.approx(20.0)
        assert out["__net_amount__"].sum() == pytest.approx(80.0)

    def test_zero_net_nonzero_gross_rows_are_preserved_but_not_matched(self, tmp_path):
        gl_df = pd.DataFrame({
            "日期": ["2025-01-15"], "凭证号": [1], "科目代码": ["1002"],
            "借方金额": [100], "贷方金额": [100],
        })
        bank_df = pd.DataFrame({
            "交易日期": ["2025-01-15"], "收入": [100], "支出": [100],
        })
        gp, bp = tmp_path / "zero_net_gl.xlsx", tmp_path / "zero_net_bank.xlsx"
        gl_df.to_excel(gp, index=False)
        bank_df.to_excel(bp, index=False)
        gl_cfg = GLConfig(
            file_path=str(gp), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", bank_subjects=["1002"],
        )
        bank_cfg = BankConfig(
            file_path=str(bp), date_col="交易日期", income_col="收入",
            expense_col="支出",
        )
        gl, bank = GLProcessor(gl_cfg).load(), BankProcessor(bank_cfg).load()
        assert len(gl) == 1 and len(bank) == 1
        assert not bool(gl.iloc[0]["__matchable__"])
        assert not bool(bank.iloc[0]["__matchable__"])
        engine = ReconciliationEngine(bank, gl, gl_cfg=gl_cfg, bank_cfg=bank_cfg)
        summary, detail = engine.run()
        assert engine.full_gl["matched_id"].isna().all()
        assert engine.full_bank["matched_id"].isna().all()
        assert summary.iloc[0]["序时账借方金额"] == pytest.approx(100)
        assert summary.iloc[0]["序时账贷方金额"] == pytest.approx(100)
        assert summary.iloc[0]["银行流水收入金额"] == pytest.approx(100)
        assert summary.iloc[0]["银行流水支出金额"] == pytest.approx(100)
        assert len(detail) == 2


class TestConfiguredReadingAndGrouping:
    def test_selected_sheet_and_header_row_are_used(self, tmp_path):
        """Processor 运行时必须读取 UI 预览所选 Sheet 和同一表头行。"""
        path = tmp_path / "multi_sheet.xlsx"
        target = pd.DataFrame({
            "日期": ["2025-01-15"], "凭证号": [1], "科目代码": ["1002"],
            "借方金额": [100], "贷方金额": [0], "往来单位": ["客户甲"],
        })
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            pd.DataFrame({"错误列": [1]}).to_excel(writer, sheet_name="错误", index=False)
            target.to_excel(writer, sheet_name="目标", index=False, startrow=2)
        cfg = GLConfig(
            file_path=str(path), sheet_name="目标", header_row=2,
            date_col="日期", voucher_col="凭证号", subject_code_col="科目代码",
            debit_col="借方金额", credit_col="贷方金额",
            counterparty_col="往来单位", bank_subjects=["1002"],
        )
        out = GLProcessor(cfg).load()
        assert len(out) == 1
        assert out.iloc[0]["__partner__"] == "客户甲"

    def test_disjoint_account_sets_warn_and_do_not_cross_match(self):
        gl = TestIntegrityGuards._standard_gl(
            [100.0], ["客户甲"], accounts=["A001"])
        bank = TestIntegrityGuards._standard_bank(
            [100.0], ["客户甲"], accounts=["B002"])
        engine = ReconciliationEngine(bank, gl)
        summary, _ = engine.run()
        assert engine.full_bank["matched_id"].isna().all()
        assert len(summary) == 2
        assert any("账户分组不对称" in w for w in engine.warnings)

    def test_empty_account_values_are_kept_in_missing_group(self, tmp_path):
        df = pd.DataFrame({
            "交易日期": ["2025-01-15", "2025-01-16"],
            "收入": [100, 200], "支出": [0, 0],
            "银行账号": ["A001", ""],
        })
        path = tmp_path / "bank_missing_account.xlsx"
        df.to_excel(path, index=False)
        out = BankProcessor(BankConfig(
            file_path=str(path), date_col="交易日期", income_col="收入",
            expense_col="支出", account_col="银行账号",
        )).load()
        assert out["__link_acc__"].notna().all()
        assert "__银行流水缺失账户__" in set(out["__link_acc__"])

    def test_missing_accounts_on_both_sides_are_isolated(self, tmp_path):
        gl_df = pd.DataFrame({
            "日期": ["2025-01-15"], "凭证号": [1], "科目代码": ["1002"],
            "借方金额": [100], "贷方金额": [0], "银行账号": [""],
        })
        bank_df = pd.DataFrame({
            "交易日期": ["2025-01-15"], "收入": [100], "支出": [0],
            "银行账号": [""],
        })
        gp, bp = tmp_path / "gl_missing.xlsx", tmp_path / "bank_missing.xlsx"
        gl_df.to_excel(gp, index=False)
        bank_df.to_excel(bp, index=False)
        gl = GLProcessor(GLConfig(
            file_path=str(gp), date_col="日期", voucher_col="凭证号",
            subject_code_col="科目代码", debit_col="借方金额",
            credit_col="贷方金额", account_col="银行账号", bank_subjects=["1002"],
        )).load()
        bank = BankProcessor(BankConfig(
            file_path=str(bp), date_col="交易日期", income_col="收入",
            expense_col="支出", account_col="银行账号",
        )).load()
        engine = ReconciliationEngine(bank, gl)
        summary, _ = engine.run()
        assert engine.full_bank["matched_id"].isna().all()
        assert engine.full_gl["matched_id"].isna().all()
        assert len(summary) == 2
        assert any("缺失组已隔离" in w for w in engine.warnings)

    def test_configured_missing_group_column_raises(self, bank_cfg):
        bank_cfg.account_col = "不存在账号列"
        with pytest.raises(ValueError, match="账户列"):
            BankProcessor(bank_cfg).load()

    def test_summary_layer_stats_are_per_group(self):
        gl = TestIntegrityGuards._standard_gl(
            [100.0, 200.0], ["客户甲", ""], accounts=["A", "B"])
        bank = TestIntegrityGuards._standard_bank(
            [100.0, 200.0], ["客户甲", ""], accounts=["A", "B"])
        engine = ReconciliationEngine(bank, gl)
        summary, _ = engine.run()
        row_a = summary[summary["账号"] == "A"].iloc[0]
        row_b = summary[summary["账号"] == "B"].iloc[0]
        assert row_a["L1"] == 1 and row_a["L6"] == 0
        assert row_b["L1"] == 0 and row_b["L6"] == 1
