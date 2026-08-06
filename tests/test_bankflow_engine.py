"""BankflowEngine 单元测试"""
from __future__ import annotations

import os
import tempfile
import pandas as pd
import pytest
from datetime import datetime

from core.bankflow_engine import (
    GLConfig, BankConfig, GLProcessor, BankProcessor,
    ReconciliationEngine, safe_float, format_date,
)
from core.utils import smart_header_row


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

    @pytest.fixture
    def sample_gl(self):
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
    def sample_bank(self):
        """银行流水：相同日期、相同金额的对手"""
        return pd.DataFrame({
            "交易日期": ["2025-01-15", "2025-01-20", "2025-02-05", "2025-02-10"],
            "收入金额": [1000, 0, 5000, 200],
            "支出金额": [0, 500, 0, 0],
            "对方户名": ["京东", "供应商A", "阿里巴巴", "某客户"],
            "摘要": ["收到回款", "付货款", "收款", "测试"],
        })

    @pytest.fixture
    def gl_cfg(self, sample_gl, tmp_path):
        gl_file = tmp_path / "gl.xlsx"
        sample_gl.to_excel(gl_file, index=False)
        cfg = GLConfig(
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
        return cfg

    @pytest.fixture
    def bank_cfg(self, sample_bank, tmp_path):
        bank_file = tmp_path / "bank.xlsx"
        sample_bank.to_excel(bank_file, index=False)
        cfg = BankConfig(
            file_path=str(bank_file),
            date_col="交易日期",
            income_col="收入金额",
            expense_col="支出金额",
            counterparty_col="对方户名",
            summary_col="摘要",
        )
        return cfg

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