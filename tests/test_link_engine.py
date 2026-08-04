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

        # [Budget.xlsx] (文件引用，不含工作表名)
        assert "[Budget.xlsx]" in links
        # [Data.xlsx]
        assert "[Data.xlsx]" in links
        # C:\审计\2023\[预算表.xlsx] (完整路径到文件)
        assert any("预算表.xlsx]" in k for k in links)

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
        result = engine.execute(files, {"[Budget.xlsx]": "[NewBudget.xlsx]"}, set())

        assert result.replaced >= 1
        assert result.failed == 0

        # 验证文件已修改
        wb = openpyxl.load_workbook(files[0])
        assert "NewBudget.xlsx" in str(wb.active["A1"].value)
        wb.close()

    def test_break_formula(self, engine, temp_dir):
        """断开公式链接"""
        files = [f for f in engine.scan_folder(temp_dir) if "report.xlsx" in f]
        result = engine.execute(files, {}, {"[Budget.xlsx]"})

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

    def test_replace_external_link_rels(self, engine, temp_dir):
        """替换 externalLink*.xml.rels 中的 Target 路径"""
        from zipfile import ZipFile
        import shutil

        # 准备外部文件
        ext_path = os.path.join(temp_dir, "外部数据.xlsm")
        with open(ext_path, "w") as f:
            f.write("test")

        # 准备主文件
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "=[1]Sheet1!A1"
        main_path = os.path.join(temp_dir, "main_rel.xlsx")
        wb.save(main_path)
        wb.close()

        # 注入 externalLink1.xml.rels
        new_path = main_path + ".new"
        with ZipFile(main_path) as zin, ZipFile(new_path, "w") as zout:
            for item in zin.infolist():
                zout.writestr(item, zin.read(item.filename))
            zout.writestr(
                "xl/externalLinks/externalLink1.xml",
                '<?xml version="1.0"?><externalLink xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<externalBook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId1"/></externalLink>',
            )
            zout.writestr(
                "xl/externalLinks/_rels/externalLink1.xml.rels",
                '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLinkPath" Target="{ext_path}" TargetMode="External"/>'
                "</Relationships>",
            )
        os.replace(new_path, main_path)

        # 执行替换
        new_target = "/Users/test/new-path.xlsm"
        result = engine.execute([main_path], {ext_path: new_target}, set())
        assert result.replaced >= 1

        # 验证 rels 已被修改
        with ZipFile(main_path) as zf:
            rels_content = zf.read(
                "xl/externalLinks/_rels/externalLink1.xml.rels"
            ).decode()
        assert new_target in rels_content
        assert ext_path not in rels_content
