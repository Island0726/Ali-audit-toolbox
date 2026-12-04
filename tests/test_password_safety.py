"""P2-2：数据库密码明文存储必须有醒目确认。

背景：密码以明文存 QSettings（macOS plist 任意用户可读）。
当前只有 tooltip「密码明文保存在本地配置中」，需要悬停才能看到，不够醒目。
修复：勾选「保存密码」时弹出确认框，用户确认后才允许保存。
"""
from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture
def tool(qapp):
    from ui.sample_tool import SampleTool
    t = SampleTool()
    yield t
    t.deleteLater()


class TestSavePasswordConfirmation:
    def test_checking_save_password_shows_warning(self, tool):
        """勾选保存密码时应弹出明文存储警告"""
        with patch("ui.sample_tool.QMessageBox.warning") as mock_warn:
            tool.db_save_pwd.setChecked(True)
        assert mock_warn.called, "勾选保存密码时应弹出明文存储警告"
        # 警告内容要说明"明文"
        args = mock_warn.call_args[0]
        assert any("明文" in str(a) for a in args), f"警告应说明明文存储: {args}"

    def test_user_reject_reverts_checkbox(self, tool):
        """用户在警告里选"取消"时，勾选应被撤销"""
        from PySide6.QtWidgets import QMessageBox
        with patch("ui.sample_tool.QMessageBox.warning",
                   return_value=QMessageBox.Cancel):
            tool.db_save_pwd.setChecked(True)
        assert not tool.db_save_pwd.isChecked(), "用户取消后不应保持勾选"

    def test_user_accept_keeps_checkbox(self, tool):
        """用户确认后保持勾选"""
        from PySide6.QtWidgets import QMessageBox
        with patch("ui.sample_tool.QMessageBox.warning",
                   return_value=QMessageBox.Ok):
            tool.db_save_pwd.setChecked(True)
        assert tool.db_save_pwd.isChecked()

    def test_uncheck_does_not_warn(self, tool):
        """取消勾选不应弹窗"""
        from PySide6.QtWidgets import QMessageBox
        # 先勾上（这次勾选要 mock，否则会真弹窗阻塞测试）
        with patch("ui.sample_tool.QMessageBox.warning", return_value=QMessageBox.Ok):
            tool.db_save_pwd.setChecked(True)
        with patch("ui.sample_tool.QMessageBox.warning") as mock_warn:
            tool.db_save_pwd.setChecked(False)
        assert not mock_warn.called, "取消勾选不应弹窗"

    def test_password_not_saved_when_unchecked(self, tool):
        """未勾选时不得把密码写进配置"""
        tool.db_save_pwd.setChecked(False)
        tool.db_password.setText("secret123")
        tool._save_db_config()
        assert tool._settings.value("db_password") in (None, ""), (
            "未勾选保存密码时，密码不应被持久化"
        )
