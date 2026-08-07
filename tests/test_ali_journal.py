"""阿里序时帐对方科目 — 冒烟测试"""
from __future__ import annotations

import tempfile
import os
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


class TestAliCounterpart:
    def test_import(self):
        from ui.ali_journal_tool import AliCounterpartTool
        assert AliCounterpartTool is not None

    def test_basic_flow(self, tmp_path, qapp):
        """端到端冒烟：加载→计算对方科目→保存"""
        from ui.ali_journal_tool import AliCounterpartTool

        # 准备测试文件
        df = pd.DataFrame({
            "日期": ["2024-01-15", "2024-01-15"],
            "凭证号": [1, 1],
            "科目代码": ["1002", "6601"],
            "科目名称": ["银行存款", "管理费用"],
            "摘要": ["收到货款", "收到货款"],
            "借方金额": [1000, 0],
            "贷方金额": [0, 1000],
        })
        path = tmp_path / "journal.xlsx"
        df.to_excel(str(path), index=False)

        tool = AliCounterpartTool()
        tool._load_file(str(path))

        # 验证列自动映射
        assert tool.mappers["日期列"].currentText() == "日期"
        assert tool.mappers["凭证号列"].currentText() == "凭证号"
        assert tool.mappers["借方金额列"].currentText() == "借方金额"

        # 执行计算
        tool._on_run()

        # 验证结果
        assert hasattr(tool, "_result_df")
        assert "对方科目" in tool._result_df.columns
        # 科目名称列应映射正确（非科目代码）
        assert "科目" in tool.mappers["科目名称列"].currentText()
        assert tool._result_df["对方科目"].iloc[0] != ""
        assert tool._result_df["对方科目"].iloc[1] != ""

        # 保存
        save_path = tmp_path / "output.xlsx"
        tool._result_df.to_excel(str(save_path), index=False)
        assert os.path.exists(save_path)