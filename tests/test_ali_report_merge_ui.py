"""阿里报表汇总 界面测试。

验证：
- 工具名称为「阿里报表汇总」
- 有「期间」输入框（用户自行输入）
- 「选择保存路径」的默认文件名为 {ou}_{期间}汇总报表.xlsx
"""
from __future__ import annotations

import pytest


@pytest.fixture
def widget(qapp):
    """构造阿里报表汇总界面（offscreen 模式）"""
    from ui.ali_report_merge_tool import AliReportMergeTool
    w = AliReportMergeTool()
    yield w
    w.deleteLater()


class TestAliReportMergeUI:
    def test_has_period_input(self, widget):
        """应有期间输入框"""
        assert hasattr(widget, "period_edit"), "缺少期间输入框"
        assert widget.period_edit.isReadOnly() is False, "期间应由用户填写"

    def test_default_filename_format(self, widget):
        """默认文件名 = {ou}_{期间}汇总报表.xlsx"""
        widget.ou_edit.setText("TT2汇总")
        widget.period_edit.setText("202611")
        assert widget._default_filename() == "TT2汇总_202611汇总报表.xlsx"

    def test_default_filename_empty_inputs(self, widget):
        """未填 ou/期间时也应返回可用的默认名"""
        widget.ou_edit.setText("")
        widget.period_edit.setText("")
        name = widget._default_filename()
        assert name.endswith(".xlsx"), f"默认文件名应以 .xlsx 结尾，实际 {name}"

    def test_run_requires_period(self, widget, monkeypatch, tmp_path):
        """没填期间时应提示（不启动合并）"""
        from PySide6.QtWidgets import QMessageBox

        warnings = []
        monkeypatch.setattr(QMessageBox, "warning",
                            lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))

        widget.src_edit.setText(str(tmp_path))   # 有源目录
        widget.ou_edit.setText("TT2汇总")
        widget.period_edit.setText("")            # 期间为空
        widget.out_edit.setText(str(tmp_path / "x.xlsx"))
        widget._on_run()

        assert warnings, "期间为空时应弹提示"
        assert "期间" in warnings[0], f"提示应提到期间：{warnings[0]}"
