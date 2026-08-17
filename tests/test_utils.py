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


class TestDetectTbdHeaderRow:
    """TBD 表头自动识别（表头可能在第一行或第三行）"""

    def _write_xlsx(self, tmp_path, rows):
        """rows: list[list]，每行一个 list；写入 xlsx"""
        import pandas as pd
        path = tmp_path / "tbd.xlsx"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    def _header_row(self):
        """52 列左右的表头行"""
        return ["日期", "凭证号", "科目代码", "科目名称", "摘要"] + [f"列{i}" for i in range(47)]

    def _data_row(self):
        return ["2024-01-01", "P001", "1001", "银行存款", "测试摘要"] + [f"d{i}" for i in range(47)]

    def test_header_on_row_1(self, tmp_path):
        """表头在第 1 行（0-based 0）"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [self._header_row(), self._data_row()])
        assert detect_tbd_header_row(path) == 0

    def test_header_on_row_3(self, tmp_path):
        """表头在第 3 行（0-based 2），前两行是标题说明"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [
            ["XX公司TBD明细"],
            ["项目周期：202513-4"],
            self._header_row(),
            self._data_row(),
        ])
        assert detect_tbd_header_row(path) == 2

    def test_header_on_row_4(self, tmp_path):
        """表头在第 4 行（0-based 3）"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [
            ["XX公司"],
            ["TBD 明细数据"],
            ["导出时间：2025-01-01"],
            self._header_row(),
            self._data_row(),
        ])
        assert detect_tbd_header_row(path) == 3

    def test_csv_returns_zero(self, tmp_path):
        """CSV 文件不检测，直接返回 0"""
        from core.utils import detect_tbd_header_row
        path = tmp_path / "tbd.csv"
        path.write_text("日期,凭证号,科目代码\n2024-01-01,P001,1001\n", encoding="utf-8")
        assert detect_tbd_header_row(path) == 0
