"""P2-5：多 sheet Excel 导出的公式注入防护 + 原子写。

凭证抽查按一级科目分 sheet、银行流水核对分摘要/明细两个 sheet，
这些多 sheet 导出走的是 pd.ExcelWriter，此前没有任何公式注入防护。
"""
from __future__ import annotations

import openpyxl
import pandas as pd
import pytest

from core.utils import write_sheets_atomic


class TestMultiSheetFormulaSafety:
    def test_formula_not_executed_in_any_sheet(self, tmp_path):
        """每个 sheet 里 = 开头的文本都必须是字符串"""
        target = tmp_path / "multi.xlsx"
        write_sheets_atomic({
            "应收账款": pd.DataFrame({"摘要": ["=1+1", "正常"]}),
            "汇总": pd.DataFrame({"摘要": ["=SUM(A1)"]}),
        }, target)

        wb = openpyxl.load_workbook(target)
        assert set(wb.sheetnames) == {"应收账款", "汇总"}
        for name in wb.sheetnames:
            ws = wb[name]
            assert ws.cell(2, 1).data_type == "s", f"{name} 的公式注入未防护"

    def test_numbers_stay_numeric(self, tmp_path):
        """数值列保持数值"""
        target = tmp_path / "n.xlsx"
        write_sheets_atomic({"s": pd.DataFrame({"金额": [100.5, -3.0]})}, target)
        ws = openpyxl.load_workbook(target)["s"]
        assert ws.cell(2, 1).value == 100.5
        assert ws.cell(3, 1).value == -3.0

    def test_sheet_names_preserved(self, tmp_path):
        """sheet 名不应被改写（去重由调用方用 unique_sheet_name 处理）"""
        target = tmp_path / "names.xlsx"
        write_sheets_atomic({
            "明细": pd.DataFrame({"x": [1]}),
            "核对摘要": pd.DataFrame({"x": [2]}),
        }, target)
        assert openpyxl.load_workbook(target).sheetnames == ["明细", "核对摘要"]

    def test_atomic_no_leftover_on_success(self, tmp_path):
        """成功后不留临时文件"""
        target = tmp_path / "a.xlsx"
        write_sheets_atomic({"s": pd.DataFrame({"x": [1]})}, target)
        assert [p for p in tmp_path.iterdir()] == [target]

    def test_existing_file_survives_failure(self, tmp_path, monkeypatch):
        """写入失败时原文件不被破坏"""
        target = tmp_path / "a.xlsx"
        write_sheets_atomic({"s": pd.DataFrame({"x": ["原始"]})}, target)
        before = target.stat().st_mtime_ns

        def broken(self, *a, **k):
            raise RuntimeError("磁盘满")
        monkeypatch.setattr(pd.DataFrame, "to_excel", broken)

        # 写入失败时异常类型可能来自 openpyxl 内部清理（如 IndexError），
        # 本测试关心的是「任何失败都不破坏原文件」，故用宽异常
        with pytest.raises(Exception):  # noqa: B017 - 原子性与异常类型无关
            write_sheets_atomic({"s": pd.DataFrame({"x": ["新"]})}, target)
        assert target.stat().st_mtime_ns == before
        assert openpyxl.load_workbook(target)["s"].cell(2, 1).value == "原始"

    def test_empty_sheet_dict(self, tmp_path):
        """空 sheet 字典也能正常生成（只有一个空工作簿）"""
        target = tmp_path / "empty.xlsx"
        write_sheets_atomic({}, target)
        assert target.exists()
