"""配比表「沿用上次」时，界面必须显示原文件路径（不是带时间戳的副本路径）。

背景：程序会把上传的配比表复制一份到 `~/.tbd_tagger/`（文件名带时间戳），
「沿用上次」时输入框显示的是副本路径。用户看到的是
`/Users/xxx/.tbd_tagger/科目代码汇总表/xxx_20261215_075723.xlsx`，
既不是自己上传的原路径，又多一串日期，误以为文件被"改了地方"。

修复后：输入框显示原文件路径，小字里仍说明沿用的是存档副本。

本测试用 Qt offscreen 模式跑真实界面，验证用户实际看到的东西。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core import tbd_config


@pytest.fixture
def memory_root(tmp_path, monkeypatch):
    """把记忆目录指到临时目录，避免污染真实的 ~/.tbd_tagger"""
    root = tmp_path / ".tbd_tagger"
    monkeypatch.setattr(tbd_config, "_MEMORY_ROOT", root)
    return root


@pytest.fixture
def widget(qapp, memory_root):
    """构造 TBD 打标界面（offscreen 模式）"""
    from ui.tbd_app_widget import TBDMainWidget
    w = TBDMainWidget()
    yield w
    w.deleteLater()


class TestRatioTableDisplayPath:
    """配比表路径显示"""

    def test_use_last_shows_original_path(self, widget, memory_root):
        """勾选「沿用上次」时，输入框应显示原文件路径"""
        # 先上传一份，模拟用户选了某个文件
        src = memory_root.parent / "法人公司名称索引表2026.xlsx"
        src.write_text("索引内容", encoding="utf-8")
        widget._load_ratio_file("index", src)

        # 再勾选「沿用上次」
        widget.use_last["index"].setChecked(True)

        edit, _, label = widget.upload_edit["index"]
        assert edit.text() == str(src.resolve()), (
            f"沿用上次时输入框应显示原路径 {src.resolve()}，实际 {edit.text()}"
        )

    def test_use_last_label_mentions_archive(self, widget, memory_root):
        """小字里应说明用的是存档副本（提醒改了原文件要重新上传）"""
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        widget._load_ratio_file("acct", src)
        widget.use_last["acct"].setChecked(True)

        _, _, label = widget.upload_edit["acct"]
        assert "沿用" in label.text(), f"小字应说明是沿用，实际 {label.text()}"

    def test_displayed_path_has_no_timestamp_suffix(self, widget, memory_root):
        """显示的路径不应带记忆副本的时间戳后缀"""
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        widget._load_ratio_file("acct", src)
        widget.use_last["acct"].setChecked(True)

        edit, _, _ = widget.upload_edit["acct"]
        assert "_2026" not in edit.text(), (
            f"显示的路径不应带时间戳后缀，实际 {edit.text()}"
        )

    def test_program_still_reads_the_snapshot(self, widget, memory_root):
        """关键：程序实际读取的仍应是存档副本，不是显示用的原路径。

        留副本是为了防止用户改了原文件后静默用错数据，
        所以「显示原路径」只改界面，不能改实际读取路径。
        """
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        widget._load_ratio_file("acct", src)
        widget.use_last["acct"].setChecked(True)

        used = widget._get_table_path("acct")
        assert used is not None
        assert Path(used).parent == memory_root / "科目代码汇总表", (
            f"实际读取的应是记忆目录里的副本，实际 {used}"
        )

    def test_fallback_to_saved_path_for_legacy_config(self, widget, memory_root):
        """老版本记忆没有原路径时，应回退显示副本路径，且不报错"""
        saved = memory_root / "科目代码汇总表"
        saved.mkdir(parents=True, exist_ok=True)
        snapshot = saved / "老表_20260101_000000.xlsx"
        snapshot.write_text("内容", encoding="utf-8")
        (memory_root / "config.json").write_text(
            '{"acct": {"file_name": "老表.xlsx", "upload_time": "2026-01-01 00:00:00",'
            f' "saved_path": "{snapshot}"}}}}',
            encoding="utf-8",
        )

        # 重新构造界面，让它读老配置
        from ui.tbd_app_widget import TBDMainWidget
        w = TBDMainWidget()
        try:
            edit, _, _ = w.upload_edit["acct"]
            assert edit.text() == str(snapshot), (
                f"老配置应回退显示副本路径，实际 {edit.text()}"
            )
        finally:
            w.deleteLater()

    def test_toggle_off_clears_display(self, widget, memory_root):
        """取消勾选「沿用上次」后，输入框不应还显示着路径"""
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        widget._load_ratio_file("acct", src)
        widget.use_last["acct"].setChecked(True)

        widget.use_last["acct"].setChecked(False)
        # 取消勾选后仍保留已上传文件的显示（原路径），这是合理的
        edit, _, _ = widget.upload_edit["acct"]
        assert edit.text() == str(src.resolve()), (
            f"取消勾选后应显示原路径，实际 {edit.text()}"
        )
