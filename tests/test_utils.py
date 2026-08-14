"""公共工具函数测试"""
from __future__ import annotations

import pandas as pd
import pytest

from core.utils import sanitize_csv_cells, safe_name


class TestSanitizeCSVCells:
    def test_formula_prefix_sanitized(self):
        """= + @ 开头的字符串被消毒"""
        df = pd.DataFrame({"文本": ["=SUM(1,1)", "+1", "@x", "正常"]})
        out = sanitize_csv_cells(df)
        assert str(out["文本"].iloc[0]).startswith("'")
        assert str(out["文本"].iloc[1]).startswith("'")
        assert str(out["文本"].iloc[2]).startswith("'")
        assert out["文本"].iloc[3] == "正常"

    def test_negative_numbers_preserved(self):
        """负数金额不被破坏"""
        df = pd.DataFrame({"数值": [-100.5, 200, -3.14, 0]})
        out = sanitize_csv_cells(df)
        assert out["数值"].iloc[0] == -100.5
        assert out["数值"].iloc[2] == -3.14


class TestSafeName:
    def test_windows_illegal_chars_replaced(self):
        assert safe_name("a/b:c*d") == "a_b_c_d"

    def test_empty_falls_back(self):
        assert safe_name("   ") == "unnamed"

    def test_normal_name_preserved(self):
        assert safe_name("天猫校园") == "天猫校园"
