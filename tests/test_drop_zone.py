"""拖放支持测试"""
from __future__ import annotations

import os
import pytest
from PySide6.QtWidgets import QApplication

from core.drop_zone import FileDropMixin


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


class _FakeMixin(FileDropMixin):
    def __init__(self, accept_extensions=()):
        self._accept_ext = tuple(e.lower() for e in accept_extensions)


class TestAcceptPath:
    def test_accept_matching_extension(self, tmp_path):
        f = tmp_path / "test.xlsx"
        f.write_text("x")
        m = _FakeMixin(accept_extensions=(".xlsx", ".csv"))
        assert m._accept_path(str(f))

    def test_extension_case_insensitive(self, tmp_path):
        f = tmp_path / "test.CSV"
        f.write_text("x")
        m = _FakeMixin(accept_extensions=(".xlsx", ".csv"))
        assert m._accept_path(str(f))

    def test_reject_wrong_extension(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("x")
        m = _FakeMixin(accept_extensions=(".xlsx", ".csv"))
        assert not m._accept_path(str(f))

    def test_reject_nonexistent(self):
        m = _FakeMixin(accept_extensions=(".xlsx", ".csv"))
        assert not m._accept_path("/nonexistent/path.xlsx")

    def test_accept_directory(self, tmp_path):
        m = _FakeMixin(accept_extensions=(".xlsx", ".csv"))
        assert m._accept_path(str(tmp_path))

    def test_accept_all_when_no_filter(self, tmp_path):
        f1 = tmp_path / "a.xlsx"
        f2 = tmp_path / "b.pdf"
        f1.write_text("x")
        f2.write_text("y")
        m = _FakeMixin()  # 无扩展名过滤
        assert m._accept_path(str(f1))
        assert m._accept_path(str(f2))

    def test_reject_empty(self):
        m = _FakeMixin(accept_extensions=(".xlsx",))
        assert not m._accept_path("")