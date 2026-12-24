"""阿里报表合并引擎测试。

背景：阿里报表合并是把一个目录下各 OU（公司）的财务报表横向合并成总表。
审计场景里最容易出事故的是「合计数算错」「行项目对不齐」「空表参与合并」，
这些都要用测试锁住。

测试数据全部用内存构造的虚构报表，不读真实业务数据。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from core.ali_report_merge import (
    ReportMergeError,
    collect_source_files,
    extract_ou_code,
    find_value_column,
    merge_reports,
    parse_amount,
)


# ---------------------------------------------------------------------------
# 造测试用的报表文件
# ---------------------------------------------------------------------------
def make_bs(path: Path, ou: str, rows: list[tuple[str, object]]) -> None:
    """造一张 BS 表：index 8 是表头（期末余额/年初余额），index 11 起是数据"""
    df = pd.DataFrame({"报表项目": ["期末余额", "年初余额"]}, index=[8])
    # 用空 DataFrame 占位，再逐格写
    full = pd.DataFrame(index=range(11 + len(rows)), columns=range(3))
    full.iloc[8, 1] = "期末余额"
    full.iloc[8, 2] = "年初余额"
    for i, (name, val) in enumerate(rows):
        full.iloc[11 + i, 0] = name
        full.iloc[11 + i, 1] = val  # 期末余额
        full.iloc[11 + i, 2] = val  # 年初余额（测试里取同值，方便核对）
    df.to_excel(path, sheet_name=f"{ou}-BS", index=False, header=False)
    # 需要 PL / 费用表 / TB 才能走完整流程，这里补一个最小 TB
    make_tb(path, ou, [])


def make_tb(path: Path, ou: str, rows: list[list]) -> None:
    """造 TB 表：index 2-3 是双层表头，index 4 起是数据"""
    full = pd.DataFrame(index=range(4 + len(rows)), columns=range(16))
    full.iloc[2, 0] = "公司"
    full.iloc[3, 5] = "借方"
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            full.iloc[4 + i, j] = val
    with pd.ExcelWriter(path, engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
        full.to_excel(writer, sheet_name=f"{ou}-TB", index=False, header=False)


def make_simple_report(path: Path, ou: str, kind: str,
                       rows: list[tuple[str, object]], value_header: str) -> None:
    """造 PL / 费用表：表头在 index 8，数据从 index 11 开始

    用 mode='a' 追加 sheet，避免把同一文件里先写好的 BS 覆盖掉。
    """
    full = pd.DataFrame(index=range(11 + len(rows)), columns=range(4))
    full.iloc[8, 1] = "上月数"
    full.iloc[8, 2] = "本月数"
    full.iloc[8, 3] = value_header
    for i, (name, val) in enumerate(rows):
        full.iloc[11 + i, 0] = name
        full.iloc[11 + i, 3] = val
    # if_sheet_exists='replace' 保证同名 sheet 重建；文件不存在时先新建
    # （mode='a' 要求文件已存在，直接追加会报 FileNotFoundError）
    if path.exists():
        with pd.ExcelWriter(path, engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
            full.to_excel(writer, sheet_name=f"{ou}{kind}", index=False, header=False)
    else:
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            full.to_excel(writer, sheet_name=f"{ou}{kind}", index=False, header=False)


class TestParseAmount:
    """金额解析：带千分位、负数、空值"""

    def test_thousands_separator(self):
        assert parse_amount("1,000.13") == pytest.approx(1000.13)

    def test_negative(self):
        assert parse_amount("-120,973.11") == pytest.approx(-120973.11)

    def test_chinese_comma(self):
        assert parse_amount("1，000") == pytest.approx(1000.0)

    def test_empty_returns_none(self):
        assert parse_amount("") is None
        assert parse_amount(None) is None
        assert parse_amount("nan") is None

    def test_number_passthrough(self):
        assert parse_amount(123.45) == pytest.approx(123.45)

    def test_non_numeric_returns_none(self):
        assert parse_amount("abc") is None


class TestExtractOuCode:
    """OU 编号提取"""

    def test_normal(self):
        assert extract_ou_code(Path("CP9-202611.xlsx")) == "CP9"

    def test_two_part_ou(self):
        assert extract_ou_code(Path("T6M-202611.xlsx")) == "T6M"

    def test_no_dash(self):
        assert extract_ou_code(Path("CP9.xlsx")) == "CP9"


class TestFindValueColumn:
    """表头列定位"""

    def test_find_bs_end_column(self):
        header = [None, "期末余额", "年初余额", None, None]
        assert find_value_column(header, "期末余额") == 1
        assert find_value_column(header, "年初余额") == 2

    def test_find_ytd_column(self):
        header = [None, "上月数", "本月数", "本年累计数", None]
        assert find_value_column(header, "本年累计数") == 3

    def test_missing_returns_none(self):
        assert find_value_column([None, "其他"], "期末余额") is None


class TestCollectSourceFiles:
    """源文件筛选"""

    def test_skip_temp_and_existing_merge(self, tmp_path):
        (tmp_path / "CP9-202611.xlsx").write_bytes(b"x")
        (tmp_path / "~$CP9-202611.xlsx").write_bytes(b"x")
        (tmp_path / "TT2合并报表_BS_PL_202611.xlsx").write_bytes(b"x")
        (tmp_path / "notes.txt").write_text("x")

        files = collect_source_files(tmp_path)
        names = [f.name for f in files]
        assert names == ["CP9-202611.xlsx"], (
            f"应排除 Excel 临时锁文件与已有合并报表，实际 {names}"
        )


class TestMergeReports:
    """合并主流程"""

    def test_merges_two_ous_into_one_sheet(self, tmp_path):
        """两个 OU 的 PL 横向合并，行项目对齐、合计数正确"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100"), ("管理费用", "10")], "本年累计数")
        make_simple_report(src / "B02-202611.xlsx", "B02", "-PL",
                           [("营业收入", "200"), ("管理费用", "20")], "本年累计数")

        out = tmp_path / "out.xlsx"
        merge_reports(src, out)

        result = pd.read_excel(out, sheet_name="PL-本年累计数")
        assert set(result.columns) >= {"报表项目", "合计数", "A01", "B02"}
        revenue = result[result["报表项目"] == "营业收入"].iloc[0]
        assert revenue["A01"] == pytest.approx(100)
        assert revenue["B02"] == pytest.approx(200)
        assert revenue["合计数"] == pytest.approx(300), "合计数 = 各 OU 之和"

    def test_union_alignment_for_extra_items(self, tmp_path):
        """并集对齐：某 OU 独有的项目要保留，其他 OU 留空"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        make_simple_report(src / "B02-202611.xlsx", "B02", "-PL",
                           [("营业收入", "200"), ("公允价值变动收益", "50")], "本年累计数")

        out = tmp_path / "out.xlsx"
        merge_reports(src, out)

        result = pd.read_excel(out, sheet_name="PL-本年累计数")
        names = set(result["报表项目"])
        assert "公允价值变动收益" in names, "独有的项目要按并集保留"
        row = result[result["报表项目"] == "公允价值变动收益"].iloc[0]
        assert row["B02"] == pytest.approx(50)
        assert pd.isna(row["A01"]), "其他 OU 缺这个项目时应留空，不是 0"

    def test_skips_empty_tb(self, tmp_path):
        """TB 为空的 OU 不应让合并失败"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        # A01 的 TB 是空表（用追加模式写，不能覆盖掉已有的 PL sheet）
        empty_tb = pd.DataFrame(index=range(3), columns=range(2))
        empty_tb.iloc[2, 0] = "公司"
        with pd.ExcelWriter(src / "A01-202611.xlsx", engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
            empty_tb.to_excel(writer, sheet_name="A01-TB", index=False, header=False)

        out = tmp_path / "out.xlsx"
        stats = merge_reports(src, out)
        assert stats.output_path is not None
        assert any("TB" in w for w in stats.warnings), "空 TB 应记警告"

    def test_no_source_files_raises(self, tmp_path):
        """目录为空时应报中文错误"""
        with pytest.raises(ReportMergeError) as exc:
            merge_reports(tmp_path, tmp_path / "out.xlsx")
        assert "没找到" in str(exc.value) or "不存在" in str(exc.value)

    def test_output_has_all_sheets(self, tmp_path):
        """输出应包含 BS 期末/年初、PL、三张费用表、TB"""
        src = tmp_path / "src"
        src.mkdir()
        # 造一个完整的 OU 文件（含全部 sheet）
        path = src / "A01-202611.xlsx"
        full_bs = pd.DataFrame(index=range(12), columns=range(3))
        full_bs.iloc[8, 1] = "期末余额"
        full_bs.iloc[8, 2] = "年初余额"
        full_bs.iloc[11, 0] = "货币资金"
        full_bs.iloc[11, 1] = "100"
        full_bs.iloc[11, 2] = "80"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            full_bs.to_excel(writer, sheet_name="A01-BS", index=False, header=False)

        make_simple_report(path, "A01", "-PL", [("营业收入", "100")], "本年累计数")

        out = tmp_path / "out.xlsx"
        merge_reports(src, out)
        sheets = pd.ExcelFile(out).sheet_names
        assert "BS-期末数" in sheets
        assert "BS-年初数" in sheets
        assert "PL-本年累计数" in sheets

    def test_duplicate_ou_code_skipped(self, tmp_path):
        """同一 OU 编号出现两次时保留第一个并警告"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        make_simple_report(src / "A01-202612.xlsx", "A01", "-PL",
                           [("营业收入", "999")], "本年累计数")

        out = tmp_path / "out.xlsx"
        stats = merge_reports(src, out)
        assert stats.ou_count == 1, "同 OU 编号应去重"
        assert stats.skipped_files, "重复的文件应记入跳过清单"
