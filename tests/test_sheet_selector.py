"""工作表选择 + 智能 sheet 工具测试"""
from __future__ import annotations

import pytest
from openpyxl import Workbook

from core.utils import (
    find_best_sheet,
    list_excel_sheets,
    smart_header_row,
)


@pytest.fixture
def multi_sheet_xlsx(tmp_path):
    """创建含 3 个 sheet 的 xlsx：数据、备注、空"""
    path = tmp_path / "multi.xlsx"
    wb = Workbook()

    # Sheet 1: 完整表头数据
    ws1 = wb.active
    ws1.title = "数据"
    ws1.append(["日期", "凭证号", "摘要", "借方金额", "贷方金额", "科目代码", "科目名称"])
    ws1.append(["2024-01-15", 1, "收到货款", 1000, 0, "1002", "银行存款"])
    ws1.append(["2024-01-20", 2, "付工资", 0, 500, "1002.01", "银行存款-工行"])

    # Sheet 2: 备注（无关键词）
    ws2 = wb.create_sheet("备注")
    ws2.append(["说明", "内容"])
    ws2.append(["随便写", "一些内容"])

    # Sheet 3: 标题+表头
    ws3 = wb.create_sheet("真表")
    ws3.append(["公司序时账"])
    ws3.append(["2024年度"])
    ws3.append([])
    ws3.append(["日期", "凭证号", "摘要", "金额", "科目代码"])
    ws3.append(["2024-02-01", 5, "采购", 2000, "6601"])

    wb.save(path)
    return str(path)


class TestListExcelSheets:
    def test_xlsx_returns_all_sheets(self, multi_sheet_xlsx):
        sheets = list_excel_sheets(multi_sheet_xlsx)
        assert sheets == ["数据", "备注", "真表"]

    def test_csv_returns_empty(self, tmp_path):
        path = tmp_path / "test.csv"
        path.write_text("a,b,c\n1,2,3")
        assert list_excel_sheets(str(path)) == []

    def test_nonexistent_file(self):
        assert list_excel_sheets("/nonexistent/path.xlsx") == []


class TestFindBestSheet:
    def test_picks_sheet_with_header_keywords(self, multi_sheet_xlsx):
        best = find_best_sheet(multi_sheet_xlsx)
        # "数据" 或 "真表" 都有 关键词；选首个
        assert best in ("数据", "真表")

    def test_single_sheet(self, tmp_path):
        path = tmp_path / "single.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "only"
        ws.append(["日期", "金额"])
        ws.append(["2024-01-15", 100])
        wb.save(str(path))

        assert find_best_sheet(str(path)) == "only"


class TestSmartHeaderRow:
    def test_detects_header_with_sheet_name(self, multi_sheet_xlsx):
        row = smart_header_row(multi_sheet_xlsx, sheet_name="数据")
        assert row == 0

    def test_detects_header_when_row1_is_title(self, multi_sheet_xlsx):
        # "真表" sheet 第 0 行是标题，第 3 行才是表头
        row = smart_header_row(multi_sheet_xlsx, sheet_name="真表")
        assert row == 3

    def test_csv_first_row(self, tmp_path):
        path = tmp_path / "test.csv"
        path.write_text("日期,凭证号\n2024-01-15,1", encoding="utf-8")
        assert smart_header_row(str(path)) == 0

    def test_xls_not_supported_silently_returns_0(self, tmp_path):
        path = tmp_path / "test.txt"
        path.write_text("日期,凭证号")
        # .txt 非 .csv/.xlsx/.xls；应该安全返回 0
        assert smart_header_row(str(path)) == 0


class TestSheetSelector:
    """测试 SheetSelector 小部件的行为（仅逻辑）"""

    def test_sheet_selector_import(self):
        from core.sheet_selector import SheetSelector
        assert SheetSelector is not None


class TestFindBestSheetByNameKeywords:
    """凭证抽查：xlsx 按工作表名关键词（序时账/TBD）优先选 sheet"""

    @staticmethod
    def _make_wb(path, sheet_names_and_rows):
        wb = Workbook()
        first = True
        for name, rows in sheet_names_and_rows:
            if first:
                ws = wb.active
                ws.title = name
                first = False
            else:
                ws = wb.create_sheet(name)
            for row in rows:
                ws.append(row)
        wb.save(str(path))

    def test_exact_name_match_wins(self, tmp_path):
        """sheet 名精确等于「序时账」→ 直接选中，不再按表头打分"""
        path = tmp_path / "acc.xlsx"
        self._make_wb(path, [
            ("资产负债表", [["资产", "期末余额"], ["货币资金", 100]]),
            ("序时账", [["日期", "借方金额", "贷方金额"], ["2024-01-01", 100, 0]]),
            ("科目余额表", [["科目", "余额"], ["1002", 500]]),
        ])
        assert find_best_sheet(str(path), name_keywords=["序时账", "TBD"]) == "序时账"

    def test_contains_name_match(self, tmp_path):
        """sheet 名包含 TBD（如 T2H-TBD）→ 命中"""
        path = tmp_path / "ali.xlsx"
        self._make_wb(path, [
            ("封面", [["公司", "期间"]]),
            ("T2H-TBD", [["日期", "借方金额", "贷方金额"], ["2024-01-01", 100, 0]]),
        ])
        assert find_best_sheet(str(path), name_keywords=["序时账", "TBD"]) == "T2H-TBD"

    def test_name_match_case_insensitive(self, tmp_path):
        """关键词大小写不敏感：sheet 名小写 tbd 也命中"""
        path = tmp_path / "low.xlsx"
        self._make_wb(path, [
            ("Cover", [["a", "b"]]),
            ("tbd", [["日期", "金额"], ["2024-01-01", 100]]),
        ])
        assert find_best_sheet(str(path), name_keywords=["TBD"]) == "tbd"

    def test_exact_beats_contains(self, tmp_path):
        """精确匹配优先于包含匹配：「序时账」胜过「序时账-旧」"""
        path = tmp_path / "two.xlsx"
        self._make_wb(path, [
            ("序时账-旧", [["日期", "金额"], ["2024-01-01", 1]]),
            ("序时账", [["日期", "金额"], ["2024-01-01", 1]]),
        ])
        assert find_best_sheet(str(path), name_keywords=["序时账"]) == "序时账"

    def test_fallback_to_header_scoring_when_no_name_hit(self, tmp_path):
        """无 sheet 名命中 → 回退到表头关键词打分（原行为）"""
        path = tmp_path / "plain.xlsx"
        self._make_wb(path, [
            ("说明", [["说明", "内容"], ["随便写", "一些内容"]]),
            ("数据", [["日期", "凭证号", "摘要", "借方金额", "贷方金额", "科目代码"],
                      ["2024-01-15", 1, "收到货款", 1000, 0, "1002"]]),
        ])
        assert find_best_sheet(str(path), name_keywords=["序时账", "TBD"]) == "数据"

    def test_without_keywords_behavior_unchanged(self, multi_sheet_xlsx):
        """不传 name_keywords：行为与旧版一致（表头打分）"""
        best = find_best_sheet(multi_sheet_xlsx)
        assert best in ("数据", "真表")
