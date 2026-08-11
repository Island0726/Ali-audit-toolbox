"""TBD 工具模块导入测试"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


class TestTBDModules:
    def test_tagger_import(self):
        from core.tbd_tagger import tag_tbd, TaggerError
        assert callable(tag_tbd)

    def test_splitter_import(self):
        from core.tbd_splitter import split_by_company
        assert callable(split_by_company)

    def test_config_import(self):
        from core.tbd_config import remember_table, get_remembered
        assert callable(remember_table)
        assert callable(get_remembered)

    def test_tool_widget(self, qapp):
        from ui.tbd_tool import TBDTool
        w = TBDTool()
        assert w is not None
        w.deleteLater()