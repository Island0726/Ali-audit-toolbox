"""银行流水核对 UI — 回归测试

覆盖 bug：用户通过「选择文件」加载银行流水并手动指定列后，
点击「开始核对」仍报"请检查银行流水配置：-必填：日期/收入/支出列"。
根因是 _collect_config() 只收集序时账配置、从不读取银行流水 UI 映射。
"""
from __future__ import annotations

import pandas as pd
import pytest


@pytest.fixture
def bank_xlsx(tmp_path):
    df = pd.DataFrame({
        "日期": ["2024-01-01", "2024-01-02"],
        "收入": [1000.0, 0.0],
        "支出": [0.0, 500.0],
        "余额": [1000.0, 500.0],
    })
    path = tmp_path / "bank.xlsx"
    df.to_excel(str(path), index=False)
    return str(path)


class TestBankConfigCollection:
    def test_button_load_collects_bank_config(self, bank_xlsx, qapp):
        """回归：『选择文件』按钮路径加载后，_collect_config 必须从 UI
        读取银行流水配置（而非依赖加载时的快照或空默认值）"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        # 模拟「选择文件」按钮路径（不经过拖放的 _load_at）
        tool._load_at_sheet(bank_xlsx, "bank", sheet=None)

        # 自动映射应已选中日期/收入/支出
        assert tool.bank_mappers["日期列"].value() == "日期"
        assert tool.bank_mappers["收入金额列"].value() == "收入"
        assert tool.bank_mappers["支出金额列"].value() == "支出"

        tool._collect_config()

        cfg = tool._bank_config
        assert cfg.file_path == bank_xlsx
        assert cfg.date_col == "日期"
        assert cfg.income_col == "收入"
        assert cfg.expense_col == "支出"
        assert cfg.is_valid(), "银行流水配置在 UI 已映射完整时必须通过校验"

    def test_manual_override_respected(self, bank_xlsx, qapp):
        """回归：用户加载后手动改列，运行时必须读到手动值（不是加载时快照）"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        tool._load_at_sheet(bank_xlsx, "bank", sheet=None)

        # 用户手动改为其他列
        tool.bank_mappers["支出金额列"].set_value("余额")
        tool._collect_config()

        assert tool._bank_config.expense_col == "余额", \
            "_collect_config 必须在运行时读取 UI 当前值"

    def test_new_grouping_and_helper_fields_collected(self, qapp):
        """完整移植新增的公司/账户/多客商辅助项/Sheet/表头必须写入配置。"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        gl_cols = ["公司", "银行账号", "对方科目", "往来单位", "客户", "供应商"]
        bank_cols = ["公司", "银行账号"]
        for row in tool.gl_mappers.values():
            row.set_columns(gl_cols)
        for row in tool.bank_mappers.values():
            row.set_columns(bank_cols)
        tool.gl_mappers["公司列"].set_value("公司")
        tool.gl_mappers["账户列"].set_value("银行账号")
        tool.gl_mappers["对方科目列"].set_value("对方科目")
        tool.gl_mappers["交易对手列"].set_value("往来单位")
        tool.gl_mappers["客商辅助项列"].set_value("客户")
        tool.gl_partner_helper_extra.setText("供应商,客户")
        tool.bank_mappers["公司列"].set_value("公司")
        tool.bank_mappers["账户列"].set_value("银行账号")
        tool._gl_sheet_name, tool._gl_header_row = "序时账", 2
        tool._bank_sheet_name, tool._bank_header_row = "流水", 3

        tool._collect_config()

        assert tool._gl_config.company_col == "公司"
        assert tool._gl_config.account_col == "银行账号"
        assert tool._gl_config.opposing_subject_col == "对方科目"
        assert tool._gl_config.partner_helper_col == "客户,供应商"
        assert tool._gl_config.sheet_name == "序时账"
        assert tool._gl_config.header_row == 2
        assert tool._bank_config.company_col == "公司"
        assert tool._bank_config.account_col == "银行账号"
        assert tool._bank_config.sheet_name == "流水"
        assert tool._bank_config.header_row == 3

    def test_auto_map_does_not_reuse_customer_column(self, qapp):
        """“客户名称”不应同时自动映射为直接交易对手和客商辅助项。"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        df = pd.DataFrame(columns=[
            "日期", "凭证号", "科目代码", "借方金额", "贷方金额", "客户名称"
        ])
        for row in tool.gl_mappers.values():
            row.set_columns(list(df.columns))
        tool._auto_map_columns(df, "gl")

        assert tool.gl_mappers["客商辅助项列"].value() == "客户名称"
        assert tool.gl_mappers["交易对手列"].value() != "客户名称"

    def test_account_auto_map_prefers_own_account(self, qapp):
        """即使对方账号列排在前面，两侧都必须优先映射本方账号。"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        bank_df = pd.DataFrame(columns=[
            "交易日期", "收入金额", "支出金额", "对方账号", "本方账号"
        ])
        for row in tool.bank_mappers.values():
            row.set_columns(list(bank_df.columns))
        tool._auto_map_columns(bank_df, "bank")
        assert tool.bank_mappers["账户列"].value() == "本方账号"

        gl_df = pd.DataFrame(columns=[
            "日期", "凭证号", "科目代码", "借方金额", "贷方金额",
            "对方账号", "本方账号",
        ])
        for row in tool.gl_mappers.values():
            row.set_columns(list(gl_df.columns))
        tool._auto_map_columns(gl_df, "gl")
        assert tool.gl_mappers["账户列"].value() == "本方账号"

    def test_counterparty_column_can_also_be_helper_candidate(self, qapp):
        """往来单位在银行行/对方行位置不确定时，同时配置两种模式供引擎逐凭证选择。"""
        from ui.bankflow_tool import BankflowTool

        tool = BankflowTool()
        df = pd.DataFrame(columns=[
            "日期", "凭证号", "科目代码", "借方金额", "贷方金额", "往来单位"
        ])
        for row in tool.gl_mappers.values():
            row.set_columns(list(df.columns))
        tool._auto_map_columns(df, "gl")
        assert tool.gl_mappers["交易对手列"].value() == "往来单位"
        assert tool.gl_mappers["客商辅助项列"].value() == "往来单位"

    def test_gbk_csv_preview_uses_same_encoding_fallback(self, tmp_path, qapp, monkeypatch):
        """GBK CSV 预览与 Processor 使用相同回退策略，不产生乱码列名。"""
        import ui.bankflow_tool as bankflow_module
        from ui.bankflow_tool import BankflowTool

        path = tmp_path / "银行流水.csv"
        pd.DataFrame({
            "交易日期": ["2025-01-01"],
            "收入金额": [100],
            "支出金额": [0],
            "对方户名": ["客户甲"],
        }).to_csv(path, index=False, encoding="gbk")
        monkeypatch.setattr(bankflow_module, "smart_header_row",
                            lambda _path, sheet_name=None: 0)

        tool = BankflowTool()
        tool._load_at_sheet(str(path), "bank", sheet=None)
        assert tool.bank_mappers["日期列"].value() == "交易日期"
        assert tool.bank_mappers["收入金额列"].value() == "收入金额"
        assert tool.bank_mappers["支出金额列"].value() == "支出金额"
