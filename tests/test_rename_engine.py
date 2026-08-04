"""RenameEngine 单元测试"""
from __future__ import annotations

import os
import tempfile
import pytest
from core.rename_engine import (
    RenameEngine,
    FileInfo,
    RenamePreviewItem,
    RenameResult,
)


class TestRenameEngine:
    """RenameEngine 测试套件"""

    @pytest.fixture
    def temp_dir(self):
        """创建临时目录，包含测试文件"""
        with tempfile.TemporaryDirectory() as tmp:
            files = [
                "001_审计报告_2023.pdf",
                "002_审计底稿_2023.xlsx",
                "003_report_2023.docx",
                "004_报告_2023.pdf",
                "005_other_file.txt",
            ]
            for f in files:
                path = os.path.join(tmp, f)
                with open(path, "w") as fh:
                    fh.write("test")
            yield tmp

    @pytest.fixture
    def engine(self):
        return RenameEngine()

    def test_scan_folder_flat(self, engine, temp_dir):
        """扫描文件夹（不含子文件夹）"""
        files = engine.scan_folder(temp_dir, include_subfolders=False)
        assert len(files) == 5
        assert all(isinstance(f, FileInfo) for f in files)
        assert all(not f.is_dir for f in files)

    def test_scan_folder_with_subfolders(self, engine, temp_dir):
        """扫描文件夹（含子文件夹）"""
        sub = os.path.join(temp_dir, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "sub_file.txt"), "w") as f:
            f.write("test")

        files = engine.scan_folder(temp_dir, include_subfolders=True)
        assert len(files) == 6

    def test_scan_nonexistent_folder(self, engine):
        """扫描不存在的文件夹抛出异常"""
        with pytest.raises(FileNotFoundError):
            engine.scan_folder("/no/such/path", False)

    def test_preview_keyword_replace_matches(self, engine, temp_dir):
        """关键字替换：匹配到文件"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_keyword_replace(files, "2023", "2024", first_only=False)

        ok_items = [r for r in result if r.status == "ok"]
        unchanged = [r for r in result if r.status == "unchanged"]

        assert len(ok_items) == 4
        assert len(unchanged) == 1
        assert all("2024" in r.new_name for r in ok_items)
        assert all("2023" not in r.new_name for r in ok_items)

    def test_preview_keyword_replace_first_only(self, engine, temp_dir):
        """关键字替换：仅替换首次出现"""
        files = [FileInfo("/tmp/test_2023_v2_2023.txt", "test_2023_v2_2023.txt", False)]
        result = engine.preview_keyword_replace(files, "2023", "2024", first_only=True)
        assert result[0].new_name == "test_2024_v2_2023.txt"

    def test_preview_keyword_replace_no_match(self, engine, temp_dir):
        """关键字替换：无匹配"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_keyword_replace(files, "XYZ", "ABC", False)
        assert all(r.status == "unchanged" for r in result)

    def test_preview_table_replace_matched(self, engine, temp_dir):
        """对照表替换：匹配成功"""
        files = engine.scan_folder(temp_dir, False)
        mapping = {
            "001_审计报告_2023.pdf": "001_审计报告_已审.pdf",
            "005_other_file.txt": "005_其他_已处理.txt",
        }
        result = engine.preview_table_replace(files, mapping)

        matched = [r for r in result if r.status == "ok"]
        unmatched = [r for r in result if r.status == "unmatched"]

        assert len(matched) == 2
        assert len(unmatched) == 3

    def test_preview_table_replace_conflict(self, engine, temp_dir):
        """对照表替换：检测冲突（目标文件名已存在）"""
        f1 = FileInfo("/tmp/a.txt", "a.txt", False)
        f2 = FileInfo("/tmp/b.txt", "b.txt", False)

        mapping = {"a.txt": "b.txt"}  # 想把 a 改成 b，但 b 已存在

        result = engine.preview_table_replace([f1, f2], mapping)
        conflicts = [r for r in result if r.status == "conflict"]
        assert len(conflicts) == 1

    def test_preview_table_replace_empty_mapping(self, engine, temp_dir):
        """对照表替换：空映射表"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_table_replace(files, {})
        assert all(r.status == "unmatched" for r in result)

    def test_execute_success(self, engine, temp_dir):
        """执行重命名：成功"""
        old = os.path.join(temp_dir, "rename_me.txt")
        new = os.path.join(temp_dir, "renamed.txt")
        with open(old, "w") as f:
            f.write("test")

        items = [RenamePreviewItem("ok", "rename_me.txt", "renamed.txt", old, new)]
        result = engine.execute(items, on_conflict="skip")

        assert result.total == 1
        assert result.success == 1
        assert result.failed == 0
        assert os.path.exists(new)
        assert not os.path.exists(old)

    def test_execute_skip_on_conflict(self, engine, temp_dir):
        """执行重命名：冲突时跳过"""
        old_file = os.path.join(temp_dir, "old.txt")
        existing = os.path.join(temp_dir, "exist.txt")
        with open(old_file, "w") as f:
            f.write("old")
        with open(existing, "w") as f:
            f.write("existing")

        items = [RenamePreviewItem("conflict", "old.txt", "exist.txt", old_file, existing)]
        result = engine.execute(items, on_conflict="skip")

        assert result.skipped == 1
        assert result.success == 0
        assert os.path.exists(old_file)

    def test_execute_suffix_on_conflict(self, engine, temp_dir):
        """执行重命名：冲突时添加后缀"""
        old_file = os.path.join(temp_dir, "doc.txt")
        existing = os.path.join(temp_dir, "doc_copy.txt")
        with open(old_file, "w") as f:
            f.write("old")
        with open(existing, "w") as f:
            f.write("existing")

        items = [RenamePreviewItem("conflict", "doc.txt", "doc_copy.txt", old_file, existing)]
        result = engine.execute(items, on_conflict="suffix")

        assert result.success == 1
        assert os.path.exists(old_file) is False
        renamed = [f for f in os.listdir(temp_dir) if f.startswith("doc_copy")]
        assert len(renamed) >= 2

    def test_execute_illegal_filename(self, engine, temp_dir):
        """执行重命名：非法文件名字符"""
        old = os.path.join(temp_dir, "ok.txt")
        new = os.path.join(temp_dir, "bad:file.txt")
        with open(old, "w") as f:
            f.write("test")

        items = [RenamePreviewItem("ok", "ok.txt", "bad:file.txt", old, new)]
        result = engine.execute(items, on_conflict="skip")

        assert result.failed == 1
        assert len(result.errors) == 1
        assert os.path.exists(old)
