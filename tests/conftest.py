"""pytest 共享 fixture（P2-9）。

此前有 12 个测试文件各自重复定义 qapp fixture（创建/复用 QApplication）。
这里统一提供一份，各测试文件直接通过函数参数 `qapp` 使用即可，
不再各自重复定义，便于集中管理 QApplication 生命周期。
"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session")
def qapp():
    """整个测试会话共用一个 QApplication 实例（Qt 只允许存在一个）。"""
    return QApplication.instance() or QApplication([])
