"""TBD 合并汇总引擎测试"""
from __future__ import annotations

import os
import tempfile
import pytest
import pandas as pd
from openpyxl import Workbook

from core.tbd_merge_engine import TBDMergeEngine, MergeResult


def _make_tbd(tmp_path, name, rows, header=None):
    """生成测试 TBD 文件"""
    header = header or ["会计科目代码", "项目描述", "公司描述", "日记帐行号",
                         "本币借项发生额", "本币贷项发生额", "单据编号"]
    df = pd.DataFrame(rows, columns=header)
    path = tmp_path / name
    df.to_excel(str(path), index=False)
    return str(path)


class TestTBDMerge:
    def test_merge_success(self, tmp_path):
        """正常合并"""
        f1 = _make_tbd(tmp_path, "a.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"],
            ["1001", "总账专用", "阿里有限公司", 2, "0", "50", "000002"],
        ])
        f2 = _make_tbd(tmp_path, "b.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 3, "200", "0", "000003"],
        ])

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])
        assert result.total_files == 2
        assert result.total_rows == 3
        assert result.merged_df is not None
        assert len(result.issues) == 0
        assert result.doc_col == "单据编号"

    def test_header_mismatch(self, tmp_path):
        """表头不一致检测"""
        f1 = _make_tbd(tmp_path, "a.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"],
        ])
        # 少一列
        f2 = _make_tbd(tmp_path, "b.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0"],
        ], header=["会计科目代码", "项目描述", "公司描述", "日记帐行号",
                    "本币借项发生额", "本币贷项发生额"])

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])
        header_issues = [i for i in result.issues if i.issue_type == "header"]
        assert len(header_issues) >= 1
        assert "单据编号" in header_issues[0].detail

    def test_duplicate_doc_no(self, tmp_path):
        """跨文件单据编号重复检测"""
        f1 = _make_tbd(tmp_path, "a.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"],
        ])
        f2 = _make_tbd(tmp_path, "b.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 2, "200", "0", "000001"],
        ])

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])
        assert "000001" in result.duplicated_numbers
        dup_issues = [i for i in result.issues if i.issue_type == "duplicate"]
        assert len(dup_issues) >= 1

    def test_no_duplicate(self, tmp_path):
        """无重复单据编号"""
        f1 = _make_tbd(tmp_path, "a.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"],
        ])
        f2 = _make_tbd(tmp_path, "b.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 2, "200", "0", "000002"],
        ])

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])
        assert len(result.duplicated_numbers) == 0

    def test_merge_to_file(self, tmp_path):
        """保存合并文件"""
        f1 = _make_tbd(tmp_path, "a.xlsx", [
            ["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"],
        ])
        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1])
        out = tmp_path / "merged.xlsx"
        path = engine.merge_to_file(result, str(out))
        assert os.path.exists(path)

        # 验证读回
        df = pd.read_excel(path)
        assert len(df) == 1
        assert "单据编号" in df.columns

    def test_no_files_raises(self):
        engine = TBDMergeEngine()
        with pytest.raises(Exception):
            engine.check_and_merge([])