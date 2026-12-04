"""P0-8：按法人公司拆分的防串户测试。

背景：`core/tbd_splitter.py` 的 `split_by_company` 把打标后 TBD 按法人公司
拆成客户交付物。若公司代码匹配错或输出串户，会把 A 公司的底稿交成 B 公司——
这是最严重的业务事故类型。此前该函数零行为测试。

本测试覆盖：正常拆分、未匹配代码被跳过并告警、输出文件名消毒、
同公司多行不丢数据、索引表缺列时报错。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from core.tbd_splitter import split_by_company
from core.tbd_tagger import TaggerError


def _make_tagged_csv(path: Path, rows: list[tuple]) -> Path:
    """rows: [(公司代码, 金额, 备注), ...]"""
    df = pd.DataFrame(rows, columns=["公司代码", "本币发生净额(借-贷)", "备注"])
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path

def _make_index(path: Path, rows: list[tuple]) -> Path:
    """rows: [(公司代码, 法人公司代码, 法人公司名称, 项目负责人), ...]"""
    df = pd.DataFrame(rows, columns=["公司代码", "法人公司代码", "法人公司名称", "项目负责人"])
    df.to_excel(path, index=False)
    return path

class TestSplitByCompany:
    def test_splits_into_one_file_per_company(self, tmp_path):
        """两家公司应生成两套文件（CSV + XLSX），且文件名含法人公司代码"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "A"),
            ("001", 200, "A2"),
            ("002", 300, "B"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "张三"),
            ("002", "F002", "乙方公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_files = sorted(p.name for p in (out / "按公司拆分_CSV").glob("*.csv"))
        assert len(csv_files) == 2, f"应生成 2 个 CSV，实际 {csv_files}"
        assert any("F001" in n for n in csv_files), f"文件名应含法人公司代码: {csv_files}"
        assert any("F002" in n for n in csv_files)
        # CSV + XLSX 各 2 个
        assert len(list((out / "按公司拆分_XLSX").glob("*.xlsx"))) == 2

    def test_company_data_not_mixed(self, tmp_path):
        """防串户：甲方公司的文件里不得出现乙方公司的数据"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "甲方数据"),
            ("002", 300, "乙方数据"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "张三"),
            ("002", "F002", "乙方公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        for csv_path in (out / "按公司拆分_CSV").glob("*.csv"):
            content = csv_path.read_text(encoding="utf-8-sig")
            if "F001" in csv_path.name:
                assert "甲方数据" in content
                assert "乙方数据" not in content, f"{csv_path.name} 混入了别家公司数据"
            else:
                assert "乙方数据" in content
                assert "甲方数据" not in content, f"{csv_path.name} 混入了别家公司数据"

    def test_same_company_rows_all_kept(self, tmp_path):
        """同一公司多行不得丢失（行数守恒）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "行1"),
            ("001", 200, "行2"),
            ("001", 300, "行3"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "张三")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").glob("*.csv"))
        df = pd.read_csv(csv_path)
        assert len(df) == 3, f"同一公司 3 行应全部保留，实际 {len(df)}"

    def test_unmatched_code_skipped_with_warning(self, tmp_path):
        """索引表中没有的公司代码应被跳过并给出告警日志"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "命中"),
            ("999", 500, "未命中"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "张三")])
        out = tmp_path / "out"
        logs: list[str] = []
        split_by_company(str(tagged), str(index), "202513-4", str(out), log=logs.append)

        assert any("未找到" in m for m in logs), f"应告警未匹配代码，实际日志: {logs}"
        # 未匹配的公司不应产生任何输出文件
        assert len(list((out / "按公司拆分_CSV").glob("*.csv"))) == 1

    def test_filename_sanitized(self, tmp_path):
        """法人公司名含非法字符时文件名应被消毒，不应逃出输出目录"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "含/斜杠:冒号*星号", "张三"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_files = list((out / "按公司拆分_CSV").glob("*.csv"))
        assert len(csv_files) == 1
        assert csv_files[0].parent == out / "按公司拆分_CSV", "文件不得写到子目录里"
        for bad in ["/", ":", "*"]:
            assert bad not in csv_files[0].name, f"文件名仍含非法字符 {bad}: {csv_files[0].name}"

    def test_missing_required_column_raises(self, tmp_path):
        """索引表缺列应抛中文错误，而不是静默出错"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        bad_index = tmp_path / "bad.xlsx"
        pd.DataFrame([["001", "F001"]], columns=["公司代码", "法人公司代码"]).to_excel(bad_index, index=False)

        with pytest.raises(TaggerError) as exc:
            split_by_company(str(tagged), str(bad_index), "202513-4", str(tmp_path / "out"))
        assert "缺少必需列" in str(exc.value)

    def test_manager_column_added(self, tmp_path):
        """输出的每行都应带上索引表里的项目负责人"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "王五")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").glob("*.csv"))
        df = pd.read_csv(csv_path)
        assert "项目负责人" in df.columns
        assert df["项目负责人"].iloc[0] == "王五"
