"""TBD 合并汇总引擎测试

2026-12-23 扩展：打标结果的「打标」列已改名为「报表科目」，
合并引擎需要兼容两种列名：
  - 表头一致性检查时，新旧列名应视为同一列（不应报“列不一致”）
  - 合并结果里应统一成新列名「报表科目」
"""
from __future__ import annotations

import os

import pandas as pd
import pytest

from core.tbd_merge_engine import TBDMergeEngine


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
        with pytest.raises(ValueError):
            engine.check_and_merge([])

    def test_csv_support(self, tmp_path):
        """支持 CSV 文件"""
        df = pd.DataFrame({
            "会计科目代码": ["1001"],
            "项目描述": ["总账专用"],
            "公司描述": ["阿里有限公司"],
            "日记帐行号": [1],
            "本币借项发生额": ["100"],
            "本币贷项发生额": ["0"],
            "单据编号": ["000001"],
        })
        csv_path = tmp_path / "a.csv"
        df.to_csv(str(csv_path), index=False, encoding="utf-8-sig")

        engine = TBDMergeEngine()
        result = engine.check_and_merge([str(csv_path)])
        assert result.total_rows == 1
        assert result.doc_col == "单据编号"

    def test_save_as_csv(self, tmp_path):
        """保存为 CSV（大数据量场景）"""
        f = _make_tbd(tmp_path, "a.xlsx", [["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"]])
        engine = TBDMergeEngine()
        result = engine.check_and_merge([f])
        out = tmp_path / "merged.csv"
        engine.merge_to_file(result, str(out))
        assert os.path.exists(out)
        df2 = pd.read_csv(out)
        assert len(df2) == 1

    def test_save_as_excel(self, tmp_path):
        """保存为 Excel"""
        f = _make_tbd(tmp_path, "a.xlsx", [["1001", "总账专用", "阿里有限公司", 1, "100", "0", "000001"]])
        engine = TBDMergeEngine()
        result = engine.check_and_merge([f])
        out = tmp_path / "merged.xlsx"
        engine.merge_to_file(result, str(out))
        assert os.path.exists(out)
        df2 = pd.read_excel(out)
        assert len(df2) == 1


class TestTagColumnCompatibility:
    """「打标」列已改名为「报表科目」，合并引擎要兼容两种列名。

    背景：打标输出现在只有「报表科目」列，旧版本文件里是「打标」。
    合并时如果把两者当成不同列，会误报“表头不一致”；合并后也应该
    统一成新列名，下游（四费表、对方科目）才能统一取值。
    """

    def _make_tagged(self, tmp_path, name, tag_col, rows):
        """造一个带打标结果的 TBD 文件（tag_col 为「打标」或「报表科目」）"""
        df = pd.DataFrame({
            "会计科目代码": ["6601", "6602"],
            "公司代码": ["AY3", "AY3"],
            "法人公司名称": ["浙江酷动优选网络科技有限公司"] * 2,
            "BS/PL": ["PL", "PL"],
            "本币发生净额(借-贷)": ["100", "200"],
            "单据编号": [f"{name}-1", f"{name}-2"],
            tag_col: ["销售费用", "管理费用"],
        })
        path = tmp_path / f"{name}.xlsx"
        df.to_excel(str(path), index=False)
        return str(path)

    def test_old_and_new_tag_columns_merge_without_header_warning(self, tmp_path):
        """旧文件（打标）+ 新文件（报表科目）合并，不应报表头不一致"""
        old = self._make_tagged(tmp_path, "old", "打标", None)
        new = self._make_tagged(tmp_path, "new", "报表科目", None)

        engine = TBDMergeEngine()
        result = engine.check_and_merge([old, new])

        header_issues = [i for i in result.issues if i.issue_type == "header"]
        assert not header_issues, (
            f"新旧列名应视为同一列，不应报表头不一致，实际: "
            f"{[i.detail for i in header_issues]}"
        )
        assert result.total_rows == 4, "两个文件的数据都应保留"

    def test_merged_result_uses_new_column_name(self, tmp_path):
        """合并结果应统一用新列名「报表科目」"""
        old = self._make_tagged(tmp_path, "old", "打标", None)
        new = self._make_tagged(tmp_path, "new", "报表科目", None)

        engine = TBDMergeEngine()
        result = engine.check_and_merge([old, new])

        assert result.merged_df is not None
        assert "报表科目" in result.merged_df.columns, "合并结果应含「报表科目」列"
        assert "打标" not in result.merged_df.columns, "旧列名「打标」应被统一改名"

    def test_merged_values_preserved(self, tmp_path):
        """改名不能丢数据：销售费用/管理费用都要还在"""
        old = self._make_tagged(tmp_path, "old", "打标", None)
        new = self._make_tagged(tmp_path, "new", "报表科目", None)

        engine = TBDMergeEngine()
        result = engine.check_and_merge([old, new])

        assert result.merged_df is not None
        values = set(result.merged_df["报表科目"])
        assert values == {"销售费用", "管理费用"}, (
            f"合并后报表科目取值应保留，实际 {values}"
        )

    def test_only_old_column_files_also_normalized(self, tmp_path):
        """全是旧列名的文件，合并后也应统一成新列名"""
        f1 = self._make_tagged(tmp_path, "old1", "打标", None)
        f2 = self._make_tagged(tmp_path, "old2", "打标", None)

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])

        assert result.merged_df is not None
        assert "报表科目" in result.merged_df.columns
        assert "打标" not in result.merged_df.columns
        assert result.total_rows == 4

    def test_other_column_differences_still_reported(self, tmp_path):
        """改名兼容不能掩盖真正的列差异（少列/多列仍要报）"""
        f1 = self._make_tagged(tmp_path, "a", "报表科目", None)
        # 真少一列
        df = pd.DataFrame({
            "会计科目代码": ["6601"],
            "公司代码": ["AY3"],
            "BS/PL": ["PL"],
        })
        f2 = str(tmp_path / "b.xlsx")
        df.to_excel(f2, index=False)

        engine = TBDMergeEngine()
        result = engine.check_and_merge([f1, f2])

        header_issues = [i for i in result.issues if i.issue_type == "header"]
        assert len(header_issues) >= 1, "真正的列差异仍应报出来"
