"""RenameTool 界面集成测试"""
from __future__ import annotations

import os
import tempfile
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

_app = None


@pytest.fixture(scope="session")
def qapp():
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication([])
    return _app


class TestRenameTool:
    """RenameTool 组件测试"""

    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = ["a_2023.txt", "b_2023.txt", "c_2023.txt"]
            for f in files:
                with open(os.path.join(tmp, f), "w") as fh:
                    fh.write("test")
            yield tmp

    @pytest.fixture
    def tool(self, qapp):
        from ui.rename_tool import RenameTool
        tool = RenameTool()
        yield tool
        tool.deleteLater()

    def test_initial_state(self, tool):
        """初始状态：模式标签页存在，执行按钮禁用"""
        assert tool.tab_widget.count() == 2
        assert not tool.btn_execute.isEnabled()
        assert tool.tab_widget.tabText(0) == "关键字替换"
        assert tool.tab_widget.tabText(1) == "对照表导入"

    def test_folder_selection_updates_label(self, tool, temp_dir):
        """选择文件夹后更新文件计数"""
        tool.set_folder_path(temp_dir)
        label_text = tool.label_file_count.text()
        assert "3" in label_text
        assert "文件" in label_text

    def test_keyword_preview_populates_table(self, tool, temp_dir):
        """关键字替换：预览后表格有数据"""
        tool.set_folder_path(temp_dir)
        tool.edit_find.setText("2023")
        tool.edit_replace.setText("2024")

        tool.btn_preview.click()

        assert tool.preview_table.rowCount() == 3
        assert tool.btn_execute.isEnabled()

    def test_keyword_no_match_all_unchanged(self, tool, temp_dir):
        """关键字替换：无匹配时全部显示 unchanged"""
        tool.set_folder_path(temp_dir)
        tool.edit_find.setText("XYZ")
        tool.edit_replace.setText("ABC")

        tool.btn_preview.click()

        for row in range(tool.preview_table.rowCount()):
            status = tool.preview_table.item(row, 0).text()
            assert "unchanged" in status

    def test_table_import_csv_populates_dropdowns(self, tool, temp_dir, qapp):
        """对照表导入：CSV 文件正确解析列名"""
        import csv
        csv_path = os.path.join(temp_dir, "mapping.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["原文件名", "新文件名"])
            writer.writerow(["a_2023.txt", "a_renamed.txt"])

        tool.set_folder_path(temp_dir)
        tool._load_mapping_file(csv_path)

        assert tool.combo_old_col.count() >= 2
