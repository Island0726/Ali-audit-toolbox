"""阿里报表汇总引擎测试。

背景：阿里报表汇总是把一个目录下各 OU（公司）的财务报表横向汇总成总表。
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
        merge_reports(src, out, "HEBING")

        # PL 现在是客户格式：表头在 index 8（D 列=本年累计数），数据从 index 11 开始
        result = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert result.iloc[8, 3] == "本年累计数", "D 列表头应为「本年累计数」"
        rows = {}
        for i in range(11, len(result)):
            name = str(result.iloc[i, 0]).strip()
            if name and name != "nan":
                rows[name] = result.iloc[i, 3]
        assert rows["营业收入"] == pytest.approx(300), "D 列 = 合计数（100+200）"
        assert rows["管理费用"] == pytest.approx(30)

    def test_union_alignment_for_extra_items(self, tmp_path):
        """并集对齐：某 OU 独有的项目要保留，其他 OU 留空"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        make_simple_report(src / "B02-202611.xlsx", "B02", "-PL",
                           [("营业收入", "200"), ("公允价值变动收益", "50")], "本年累计数")

        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        result = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        names = set(result.iloc[11:, 0].astype(str).str.strip())
        assert "公允价值变动收益" in names, "独有的项目要按并集保留"
        for i in range(11, len(result)):
            if str(result.iloc[i, 0]).strip() == "公允价值变动收益":
                assert result.iloc[i, 3] == pytest.approx(50), "D 列应为合并数 50"
                break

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
        stats = merge_reports(src, out, "HEBING")
        assert stats.output_path is not None
        assert any("TB" in w for w in stats.warnings), "空 TB 应记警告"

    def test_no_source_files_raises(self, tmp_path):
        """目录为空时应报中文错误"""
        with pytest.raises(ReportMergeError) as exc:
            merge_reports(tmp_path, tmp_path / "out.xlsx", "HEBING")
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
        merge_reports(src, out, "HEBING")
        sheets = pd.ExcelFile(out).sheet_names
        assert "BS-期末数" in sheets, "BS 对比表保留"
        assert "BS-年初数" in sheets, "BS 对比表保留"
        assert "HEBING-BS" in sheets, "客户格式 BS"
        assert "HEBING-PL" in sheets, "客户格式 PL"
        # 该测试只造了 BS/PL 数据，TB 为空被跳过（属正常，有警告记录）

    def test_empty_ou_name_raises(self, tmp_path):
        """不填 {ou}（合并后 OU 编号）时应报中文错误"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        with pytest.raises(ReportMergeError) as exc:
            merge_reports(src, tmp_path / "out.xlsx", "  ")
        assert "OU" in str(exc.value)

    def test_duplicate_ou_code_skipped(self, tmp_path):
        """同一 OU 编号出现两次时保留第一个并警告"""
        src = tmp_path / "src"
        src.mkdir()
        make_simple_report(src / "A01-202611.xlsx", "A01", "-PL",
                           [("营业收入", "100")], "本年累计数")
        make_simple_report(src / "A01-202612.xlsx", "A01", "-PL",
                           [("营业收入", "999")], "本年累计数")

        out = tmp_path / "out.xlsx"
        stats = merge_reports(src, out, "HEBING")
        assert stats.ou_count == 1, "同 OU 编号应去重"
        assert stats.skipped_files, "重复的文件应记入跳过清单"


def _make_full_src(tmp_path: Path) -> Path:
    """造一个完整的双 OU 源目录（含 BS 期末/年初、PL、TB 数据）"""
    src = tmp_path / "src"
    src.mkdir()
    for ou, end, begin, revenue in (("A01", "100", "80", "100"), ("B02", "200", "160", "200")):
        path = src / f"{ou}-202611.xlsx"
        # BS：表头 index 8，数据 index 11 起
        bs = pd.DataFrame(index=range(13), columns=range(3))
        bs.iloc[8, 1] = "期末余额"
        bs.iloc[8, 2] = "年初余额"
        bs.iloc[11, 0] = "货币资金"
        bs.iloc[11, 1] = end
        bs.iloc[11, 2] = begin
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            bs.to_excel(writer, sheet_name=f"{ou}-BS", index=False, header=False)
        make_simple_report(path, ou, "-PL", [("营业收入", revenue)], "本年累计数")
        # TB：一行数据，「公司」列带 OU 编号
        make_tb(path, ou, [[ou, "1002010101", None, "银行存款", None,
                            1, 0, 0, 0, 1, 0, 0, 0, "CNY", 1, 0]])
    return src


class TestClientFormat:
    """客户格式输出：{ou}-BS / {ou}-PL / {ou}-TB 的结构与数值

    用户要求产出与客户提供的报表格式一致：
      - {ou}-BS：列标题「期末余额/年初余额」，都是合并数
      - {ou}-PL：表头 1-11 行，数据从 12 行开始，合并数在 D 列，B/C 留空并隐藏
      - {ou}-TB：1-4 行表头，数据从第 5 行开始
    """

    def test_client_bs_structure_and_values(self, tmp_path):
        """{ou}-BS：表头文字、数据起始行、两列合并数"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-BS", header=None)
        assert df.iloc[8, 1] == "期末余额", "B 列表头"
        assert df.iloc[8, 2] == "年初余额", "C 列表头"
        assert df.iloc[11, 0] == "货币资金", "数据从 index 11 开始"
        # 合并数：期末 100+200=300，年初 80+160=240
        assert df.iloc[11, 1] == pytest.approx(300)
        assert df.iloc[11, 2] == pytest.approx(240)

    def test_client_pl_d_column_and_bc_empty(self, tmp_path):
        """{ou}-PL：合并数在 D 列，B/C 列（上月数/本月数）必须全空"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert df.iloc[8, 1] == "上月数"
        assert df.iloc[8, 2] == "本月数"
        assert df.iloc[8, 3] == "本年累计数"
        assert df.iloc[11, 0] == "营业收入"
        assert df.iloc[11, 3] == pytest.approx(300), "D 列 = 合并数"
        # B/C 数据区必须全空
        assert df.iloc[11:, 1:3].isna().all().all(), "B/C 列应留空"

    def test_hide_columns_bc_on_pl_only(self, tmp_path):
        """B/C 列只在 PL 与费用表隐藏；{ou}-BS 的 B/C 是数据列，不能隐藏"""
        from openpyxl import load_workbook
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        wb = load_workbook(out)
        pl = wb["HEBING-PL"]
        assert pl.column_dimensions["B"].hidden, "PL 的 B 列应隐藏"
        assert pl.column_dimensions["C"].hidden, "PL 的 C 列应隐藏"
        bs = wb["HEBING-BS"]
        assert not bs.column_dimensions["B"].hidden, "BS 的 B 列是数据列，不应隐藏"

    def test_client_tb_structure(self, tmp_path):
        """{ou}-TB：1-4 行表头、数据从第 5 行开始、公司列保留各 OU"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-TB", header=None)
        assert df.iloc[0, 0] == "科目汇总试算表", "第 1 行标题"
        assert "HEBING" in str(df.iloc[1, 0]), "第 2 行公司信息带 {ou}"
        assert df.iloc[2, 0] == "公司", "第 3 行列标题第一层"
        assert df.iloc[3, 5] == "借方", "第 4 行列标题第二层（期初余额借方）"
        # 数据从 index 4 开始，「公司」列保留各 OU
        assert df.iloc[4, 0] == "A01"
        assert df.iloc[5, 0] == "B02"

    def test_period_in_metadata(self, tmp_path):
        """标题区的「本期：」应取自文件名里的期间"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert "202611" in str(df.iloc[2, 2]), "本期行应含期间"

    def test_fee_sheets_named_with_ou(self, tmp_path):
        """费用表 sheet 名为 {ou}-销售费用 等"""
        src = _make_full_src(tmp_path)
        for ou in ("A01", "B02"):
            make_simple_report(src / f"{ou}-202611.xlsx", ou, "-销售费用",
                               [("销售费用汇总", "5")], "本年累计数")
            make_simple_report(src / f"{ou}-202611.xlsx", ou, "-管理费用",
                               [("管理费用汇总", "6")], "本年累计数")
            make_simple_report(src / f"{ou}-202611.xlsx", ou, "-研发费用",
                               [("研发费用汇总", "7")], "本年累计数")
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        sheets = pd.ExcelFile(out).sheet_names
        assert "HEBING-销售费用" in sheets
        assert "HEBING-管理费用" in sheets
        assert "HEBING-研发费用" in sheets
        df = pd.read_excel(out, sheet_name="HEBING-销售费用", header=None)
        assert df.iloc[11, 3] == pytest.approx(10), "明细合并数 5+5"


def _make_fee_source(tmp_path: Path) -> Path:
    """造一个含费用表明细与汇总行的双 OU 源目录。

    A01: 管理费用汇总=100（员工薪酬 60 + 差旅 40），销售费用汇总=50
    B02: 管理费用汇总=200（员工薪酬 150 + 差旅 50），销售费用汇总=70
         （B02 多一个明细「招聘」= 10，用于验证并集）
    研发费用无汇总数（与原表一致）。
    """
    src = tmp_path / "src"
    src.mkdir()
    for ou, mgmt, sale, salary in (("A01", 100, 50, 60), ("B02", 200, 70, 150)):
        path = src / f"{ou}-202611.xlsx"
        # BS 最小占位（merge 需要）
        bs = pd.DataFrame(index=range(12), columns=range(3))
        bs.iloc[8, 1] = "期末余额"
        bs.iloc[8, 2] = "年初余额"
        bs.iloc[11, 0] = "货币资金"
        bs.iloc[11, 1] = "1"
        bs.iloc[11, 2] = "1"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            bs.to_excel(writer, sheet_name=f"{ou}-BS", index=False, header=False)

        make_simple_report(path, ou, "-PL", [("营业收入", "1000")], "本年累计数")
        # 管理费用：汇总 + 员工薪酬 + 差旅（+ B02 额外招聘）
        if ou == "A01":
            # 故意把「员工薪酬」留空：复现「某 OU 该明细为空」的 NaN 污染场景
            mgmt_rows = [("管理费用汇总", str(mgmt)),
                         ("员工薪酬", ""),
                         ("差旅", str(mgmt))]
        else:
            mgmt_rows = [("管理费用汇总", str(mgmt)),
                         ("员工薪酬", str(salary - 10)),
                         ("差旅", "50"),
                         ("招聘", "10")]
        make_simple_report(path, ou, "-管理费用", mgmt_rows, "本年累计数")
        make_simple_report(path, ou, "-销售费用", [("销售费用汇总", str(sale)),
                                                  ("员工薪酬", str(sale))], "本年累计数")
        make_simple_report(path, ou, "-研发费用", [("员工薪酬", "8")], "本年累计数")
    return src


class TestOUMergeProcess:
    """PL 与三张费用表要「保留合并过程」：E 列起是各 OU 的数据

    列布局：
      A = 报表项目/明细项目
      B = 上月数（留空隐藏）
      C = 本月数（留空隐藏）
      D = 本年累计数（合并数 = 各 OU 之和）
      E 起 = 各 OU 的「本年累计数」（表头行 = OU 编号）
    """

    def test_pl_has_ou_columns_starting_e(self, tmp_path):
        """{ou}-PL：E 列起是各 OU 的数值，表头行为 OU 编号"""
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert df.shape[1] >= 6, "PL 应有 A-E 列以上（含各 OU 列）"
        header = [str(x) for x in df.iloc[8].tolist()]
        assert header[0:4] == ["nan", "上月数", "本月数", "本年累计数"] or None in df.iloc[8].tolist()[:1]
        assert "A01" in header, f"E 列起的表头应为 OU 编号，实际 {header}"
        assert "B02" in header
        # 各 OU 的营业收入应分别为 1000
        row = [i for i in range(11, len(df)) if str(df.iloc[i, 0]).strip() == "营业收入"][0]
        a01_col = header.index("A01")
        b02_col = header.index("B02")
        assert df.iloc[row, a01_col] == pytest.approx(1000)
        assert df.iloc[row, b02_col] == pytest.approx(1000)
        assert df.iloc[row, 3] == pytest.approx(2000), "D 列 = 合并数"

    def test_fee_detail_values_present(self, tmp_path):
        """{ou}-管理费用：明细行（含跨 OU 的 NaN）必须填上合并数，不能被 NaN 污染"""
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-管理费用", header=None)
        rows = {str(df.iloc[i, 0]).strip(): i for i in range(11, len(df))}
        assert "员工薪酬" in rows and "差旅" in rows
        salary_row = rows["员工薪酬"]
        # A01 该格为空、B02=140 → 合计数应为 140（不能被空值 NaN 污染）
        assert df.iloc[salary_row, 3] == pytest.approx(140), "员工薪酬明细合并数"
        travel_row = rows["差旅"]
        # A01=100, B02=50 → 150
        assert df.iloc[travel_row, 3] == pytest.approx(150)

    def test_fee_union_items(self, tmp_path):
        """明细项目按并集：B02 独有的「招聘」应出现"""
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-管理费用", header=None)
        names = [str(df.iloc[i, 0]).strip() for i in range(11, len(df))]
        assert "招聘" in names, "明细项目取并集"

    def test_fee_has_ou_columns(self, tmp_path):
        """{ou}-管理费用：E 列起是各 OU 的数据，表头为 OU 编号"""
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-管理费用", header=None)
        header = [str(x) for x in df.iloc[8].tolist()]
        assert "A01" in header and "B02" in header
        # 汇总行的各 OU 值
        row = [i for i in range(11, len(df)) if str(df.iloc[i, 0]).strip() == "管理费用汇总"][0]
        assert df.iloc[row, header.index("A01")] == pytest.approx(100)
        assert df.iloc[row, header.index("B02")] == pytest.approx(200)

    def test_detail_sum_equals_summary_row(self, tmp_path):
        """明细合计应等于汇总行（管理费用/销售费用有汇总数）"""
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        for sheet, summary_name in (("HEBING-管理费用", "管理费用汇总"),
                                     ("HEBING-销售费用", "销售费用汇总")):
            df = pd.read_excel(out, sheet_name=sheet, header=None)
            rows = {str(df.iloc[i, 0]).strip(): i for i in range(11, len(df))}
            assert summary_name in rows, f"{sheet} 应有汇总行"
            total = float(df.iloc[rows[summary_name], 3])
            detail_sum = sum(
                float(df.iloc[i, 3]) for i in range(11, len(df))
                if str(df.iloc[i, 0]).strip() != summary_name
                and pd.notna(df.iloc[i, 3])
            )
            assert abs(detail_sum - total) < 0.01, (
                f"{sheet} 明细合计 {detail_sum} 应等于汇总 {total}"
            )

    def test_bc_columns_still_hidden_with_ou_columns(self, tmp_path):
        """加了 OU 列后，B/C 仍要隐藏；OU 列不能隐藏"""
        from openpyxl import load_workbook
        src = _make_fee_source(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        wb = load_workbook(out)
        ws = wb["HEBING-管理费用"]
        assert ws.column_dimensions["B"].hidden
        assert ws.column_dimensions["C"].hidden
        assert not ws.column_dimensions["E"].hidden, "E 列（OU 数据）不应隐藏"


class TestBSCompareHeader:
    """BS-期末数 / BS-年初数 的对比表要有表头行

    表头：报表项目 | 合并数 | 各 OU 编号……
    数据从第 2 行开始（index 1）。
    """

    def test_bs_end_header_row(self, tmp_path):
        """BS-期末数 第 1 行应为表头：报表项目、合并数、OU 编号"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="BS-期末数", header=None)
        header = [str(x) for x in df.iloc[0].tolist()]
        assert header[0] == "报表项目", f"首列应为报表项目，实际 {header[:3]}"
        assert header[1] == "合并数", f"第二列应为合并数，实际 {header[:3]}"
        assert "A01" in header and "B02" in header, "后续列应为 OU 编号"

    def test_bs_begin_header_row(self, tmp_path):
        """BS-年初数 第 1 行应为表头：报表项目、合并数、OU 编号"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="BS-年初数", header=None)
        header = [str(x) for x in df.iloc[0].tolist()]
        assert header[0] == "报表项目"
        assert header[1] == "合并数"
        assert "A01" in header and "B02" in header

    def test_bs_data_below_header(self, tmp_path):
        """表头在第 1 行，数据从第 2 行开始；合并数 = 各 OU 之和"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="BS-期末数", header=None)
        header = [str(x) for x in df.iloc[0].tolist()]
        # 数据行（index 1 起）找「货币资金」：A01=100, B02=200 → 合并数 300
        data = df.iloc[1:]
        row = data[data[0].astype(str).str.strip() == "货币资金"]
        assert not row.empty, "数据应从第 2 行开始"
        r = row.iloc[0]
        assert r[1] == pytest.approx(300), "合并数 = 100+200"
        assert r[header.index("A01")] == pytest.approx(100)
        assert r[header.index("B02")] == pytest.approx(200)


class TestDefaultOutputFilename:
    """默认导出文件名：{ou}_{期间}汇总报表.xlsx"""

    def test_default_name_format(self):
        """默认文件名 = {ou}_{期间}汇总报表.xlsx"""
        from core.ali_report_merge import default_output_filename
        assert default_output_filename("TT2汇总", "202611") == "TT2汇总_202611汇总报表.xlsx"

    def test_default_name_without_period(self):
        """没填期间时退回 {ou}汇总报表.xlsx（不留下多余下划线）"""
        from core.ali_report_merge import default_output_filename
        assert default_output_filename("TT2汇总", "") == "TT2汇总汇总报表.xlsx"

    def test_default_name_without_ou(self):
        """没填 ou 时也应给出一个可用文件名"""
        from core.ali_report_merge import default_output_filename
        name = default_output_filename("", "202611")
        assert name.endswith("汇总报表.xlsx")


class TestUserPeriod:
    """期间由用户输入，覆盖文件名自动解析出的期间"""

    def test_user_period_overrides_header(self, tmp_path):
        """用户填的期间应写进标题行「本期：」"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING", period="209912")

        df = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert "209912" in str(df.iloc[2, 2]), "本期行应使用用户输入的期间"
        assert "202611" not in str(df.iloc[2, 2])

    def test_auto_period_when_not_provided(self, tmp_path):
        """不填期间时仍自动从文件名取（向后兼容）"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING")

        df = pd.read_excel(out, sheet_name="HEBING-PL", header=None)
        assert "202611" in str(df.iloc[2, 2]), "未填期间时应自动取文件名里的期间"

    def test_user_period_in_tb_header(self, tmp_path):
        """TB 表第 2 行的「期间:」也应使用用户输入的期间"""
        src = _make_full_src(tmp_path)
        out = tmp_path / "out.xlsx"
        merge_reports(src, out, "HEBING", period="209912")

        df = pd.read_excel(out, sheet_name="HEBING-TB", header=None)
        assert "209912" in str(df.iloc[1, 0])
