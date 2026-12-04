"""core 层数据写入安全性测试。

P1-7：TBD 拆分的输出必须原子写（临时文件 + os.replace），中途失败不留半成品。
P2-5：xlsx 输出不得把以 = 开头的文本当公式执行（公式注入）。
"""
from __future__ import annotations

import openpyxl
import pandas as pd
import pytest

from core.utils import write_dataframe_atomic


class TestAtomicWrite:
    def test_creates_file(self, tmp_path):
        """正常写入应生成目标文件"""
        target = tmp_path / "a.xlsx"
        df = pd.DataFrame({"金额": [1, 2]})
        write_dataframe_atomic(df, target)
        assert target.exists()
        assert len(pd.read_excel(target)) == 2

    def test_csv_atomic(self, tmp_path):
        """CSV 也应原子写"""
        target = tmp_path / "a.csv"
        df = pd.DataFrame({"金额": [1]})
        write_dataframe_atomic(df, target, encoding="utf-8-sig")
        assert target.exists()
        assert len(pd.read_csv(target)) == 1

    def test_no_leftover_temp_files(self, tmp_path):
        """写入成功后不应残留 .tmp 临时文件"""
        target = tmp_path / "a.xlsx"
        write_dataframe_atomic(pd.DataFrame({"x": [1]}), target)
        leftovers = [p for p in tmp_path.iterdir() if p != target]
        assert leftovers == [], f"残留临时文件: {leftovers}"

    def test_existing_file_survives_failed_write(self, tmp_path, monkeypatch):
        """写入中途失败时，原有文件必须完好（这是原子写的核心价值）"""
        target = tmp_path / "a.xlsx"
        original = pd.DataFrame({"x": ["原始数据"]})
        write_dataframe_atomic(original, target)
        original_mtime = target.stat().st_mtime_ns

        # patch 类方法（不能用实例属性，因为内部 copy() 会丢掉实例级 patch）
        def broken_to_excel(self, *args, **kwargs):
            raise RuntimeError("磁盘已满")

        monkeypatch.setattr(pd.DataFrame, "to_excel", broken_to_excel)

        with pytest.raises(RuntimeError):
            write_dataframe_atomic(pd.DataFrame({"x": ["新数据"]}), target)

        # 原文件未被破坏
        assert target.exists()
        assert target.stat().st_mtime_ns == original_mtime, "失败写入不应改动原文件"
        assert pd.read_excel(target)["x"].iloc[0] == "原始数据"
        # 不留半成品
        leftovers = [p for p in tmp_path.iterdir() if p != target]
        assert leftovers == [], f"失败后残留临时文件: {leftovers}"


class TestNoFormulaInjection:
    def test_equal_prefix_not_executed(self, tmp_path):
        """以 = 开头的文本写入 xlsx 后必须是字符串，不是公式"""
        target = tmp_path / "inj.xlsx"
        df = pd.DataFrame({"摘要": ["=1+1", "=SUM(A1:A2)", "正常文本"]})
        write_dataframe_atomic(df, target)

        wb = openpyxl.load_workbook(target)
        ws = wb.active
        assert ws.cell(2, 1).data_type == "s", f"=1+1 被当成公式: {ws.cell(2,1).data_type}"
        assert ws.cell(3, 1).data_type == "s"
        assert ws.cell(4, 1).data_type == "s"

    def test_plus_at_prefix_safe(self, tmp_path):
        """+ 和 @ 开头也不应被执行"""
        target = tmp_path / "inj2.xlsx"
        df = pd.DataFrame({"摘要": ["+1", "@cmd"]})
        write_dataframe_atomic(df, target)

        ws = openpyxl.load_workbook(target).active
        assert ws.cell(2, 1).data_type == "s"
        assert ws.cell(3, 1).data_type == "s"

    def test_numbers_stay_numeric(self, tmp_path):
        """数字必须保持数值类型，不能因为防注入全变文本"""
        target = tmp_path / "num.xlsx"
        df = pd.DataFrame({"金额": [100.5, -200.0], "摘要": ["正常", "文本"]})
        write_dataframe_atomic(df, target)

        ws = openpyxl.load_workbook(target).active
        assert ws.cell(2, 1).value == 100.5
        assert ws.cell(3, 1).value == -200.0
        assert isinstance(ws.cell(2, 1).value, (int, float)), "金额不应被转成文本"

    def test_illegal_control_chars_removed(self, tmp_path):
        """openpyxl 不接受的控制字符应被剔除，而不是让保存报错"""
        target = tmp_path / "ctl.xlsx"
        df = pd.DataFrame({"摘要": ["含\x0b垂直\x0c制表符"]})
        write_dataframe_atomic(df, target)  # 不应抛异常
        ws = openpyxl.load_workbook(target).active
        assert "\x0b" not in str(ws.cell(2, 1).value)
