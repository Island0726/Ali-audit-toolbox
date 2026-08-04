"""LinkEngine 单元测试"""
from __future__ import annotations

import os
import tempfile
import pytest
import openpyxl
from core.link_engine import LinkEngine, LinkInfo, LinkOccurrence


class TestLinkEngine:
    """LinkEngine 测试套件"""

    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 创建含外部引用的 Excel
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Sheet1"
            ws["A1"] = "=[Budget.xlsx]Sheet1!$A$1"
            ws["A2"] = "=VLOOKUP(B2,[Data.xlsx]Sheet2!A:B,2,FALSE)"
            ws["A3"] = "=A1+100"  # 无外部引用
            wb.save(os.path.join(tmp, "report.xlsx"))
            wb.close()

            # 创建含超链接的 Excel
            wb2 = openpyxl.Workbook()
            ws2 = wb2.active
            ws2.title = "Links"
            ws2["B1"] = "点击这里"
            ws2["B1"].hyperlink = "https://old.example.com/data.xlsx"
            ws2["C1"] = "内部"
            ws2["C1"].hyperlink = "#Sheet2!A1"  # 内部链接应忽略
            wb2.save(os.path.join(tmp, "links.xlsx"))
            wb2.close()

            # 创建含路径引用的 Excel
            wb3 = openpyxl.Workbook()
            ws3 = wb3.active
            ws3["D1"] = "='C:\\审计\\2023\\[预算表.xlsx]汇总'!$B$3"
            wb3.save(os.path.join(tmp, "path_ref.xlsx"))
            wb3.close()

            yield tmp

    @pytest.fixture
    def engine(self):
        return LinkEngine()

    def test_scan_folder(self, engine, temp_dir):
        """扫描文件夹中的 Excel 文件"""
        files = engine.scan_folder(temp_dir)
        assert len(files) == 3

    def test_scan_folder_with_subfolders(self, engine, temp_dir):
        """含子文件夹扫描"""
        sub = os.path.join(temp_dir, "sub")
        os.makedirs(sub)
        wb = openpyxl.Workbook()
        wb.save(os.path.join(sub, "sub_file.xlsx"))
        wb.close()

        files = engine.scan_folder(temp_dir, include_subfolders=True)
        assert len(files) == 4

    def test_scan_ignores_temp_files(self, engine, temp_dir):
        """忽略 ~$ 临时文件"""
        path = os.path.join(temp_dir, "~$temp.xlsx")
        open(path, "w").close()
        files = engine.scan_folder(temp_dir)
        assert not any("~$" in f for f in files)

    def test_extract_formula_links(self, engine, temp_dir):
        """提取公式中的外部引用"""
        files = engine.scan_folder(temp_dir)
        links = engine.extract_links(files)

        # [Budget.xlsx]Sheet1 (完整引用含工作表名)
        assert any("[Budget.xlsx]Sheet1" in k for k in links)
        # [Data.xlsx]Sheet2
        assert any("[Data.xlsx]Sheet2" in k for k in links)
        # C:\审计\2023\[预算表.xlsx]汇总 (完整路径)
        assert any("预算表.xlsx" in k for k in links)

    def test_extract_hyperlinks(self, engine, temp_dir):
        """提取超链接"""
        files = engine.scan_folder(temp_dir)
        links = engine.extract_links(files)

        assert "https://old.example.com/data.xlsx" in links
        # 内部链接 #Sheet2!A1 不应出现
        for link in links:
            assert not link.startswith("#")

    def test_deduplication(self, engine, temp_dir):
        """同一链接出现在多处时去重"""
        # 创建两个文件都引用同一个外部文件
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "=[Same.xlsx]Sheet1!A1"
        ws["B1"] = "=[Same.xlsx]Sheet1!A1"  # 同一文件同一链接
        wb.save(os.path.join(temp_dir, "dup.xlsx"))
        wb.close()

        files = engine.scan_folder(temp_dir)
        links = engine.extract_links(files)

        same_links = [k for k in links if "Same.xlsx" in k]
        assert len(same_links) == 1  # 去重后只有一条
        occurrences = links[same_links[0]].occurrences
        assert len(occurrences) >= 2  # 但有两处引用

    def test_replace_formula(self, engine, temp_dir):
        """替换公式中的外部链接"""
        files = [f for f in engine.scan_folder(temp_dir) if "report.xlsx" in f]
        result = engine.execute(files, {"[Budget.xlsx]Sheet1": "[NewBudget.xlsx]Sheet1"}, set())

        assert result.replaced >= 1
        assert result.failed == 0

        # 验证文件已修改
        wb = openpyxl.load_workbook(files[0])
        assert "NewBudget.xlsx" in str(wb.active["A1"].value)
        wb.close()

    def test_break_formula(self, engine, temp_dir):
        """断开公式链接"""
        files = [f for f in engine.scan_folder(temp_dir) if "report.xlsx" in f]
        result = engine.execute(files, {}, {"[Budget.xlsx]Sheet1"})

        assert result.broken >= 1
        # 公式应被替换为缓存值（或空）
        wb = openpyxl.load_workbook(files[0])
        val = wb.active["A1"].value
        assert not (isinstance(val, str) and val.startswith("="))
        wb.close()

    def test_replace_hyperlink(self, engine, temp_dir):
        """替换超链接"""
        files = [f for f in engine.scan_folder(temp_dir) if "links.xlsx" in f]
        result = engine.execute(
            files,
            {"https://old.example.com/data.xlsx": "https://new.example.com/data.xlsx"},
            set(),
        )

        assert result.replaced >= 1
        wb = openpyxl.load_workbook(files[0])
        assert wb.active["B1"].hyperlink.target == "https://new.example.com/data.xlsx"
        wb.close()

    def test_break_hyperlink(self, engine, temp_dir):
        """断开超链接"""
        files = [f for f in engine.scan_folder(temp_dir) if "links.xlsx" in f]
        result = engine.execute(files, {}, {"https://old.example.com/data.xlsx"})

        assert result.broken >= 1
        wb = openpyxl.load_workbook(files[0])
        assert wb.active["B1"].hyperlink is None
        wb.close()
