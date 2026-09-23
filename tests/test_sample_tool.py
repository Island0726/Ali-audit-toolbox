"""凭证抽查工具的数据库加载回归测试。"""
from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    """提供界面测试需要的 QApplication。"""
    return QApplication.instance() or QApplication([])


class FakeDBConnector:
    """记录数据库查询语句的最小替身。"""

    def __init__(self):
        self.sql = ""

    def query(self, sql: str) -> pd.DataFrame:
        """记录查询并返回可供界面映射的最小数据集。"""
        self.sql = sql
        return pd.DataFrame({
            "日期": ["2025-01-01"],
            "凭证号": ["记-1"],
            "科目代码": ["1001"],
            "科目名称": ["库存现金"],
            "摘要": ["测试"],
            "借方金额": ["100"],
            "贷方金额": ["0"],
        })


def test_database_load_uses_selected_table_and_fixed_limit(qapp):
    """数据库加载只查询下拉框中的表，并固定限制为 10 万行。"""
    from ui.sample_tool import DB_LOAD_LIMIT, SampleTool

    tool = SampleTool()
    connector = FakeDBConnector()
    tool._db_conn = connector
    tool.db_database.setText("审计库")
    tool.db_table.addItem("序时账")
    tool.db_table.setCurrentText("序时账")

    tool._on_db_load()

    # 无 WHERE 条件时：只查选中的表，且带固定行数上限（防止无界 SELECT）
    assert connector.sql == f"SELECT * FROM `序时账` LIMIT {DB_LOAD_LIMIT}"
    assert "100,000" in tool.label_file.text()
    tool.deleteLater()
