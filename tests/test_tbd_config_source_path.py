"""配比表「沿用上次」时应显示原文件路径，而不是记忆副本路径。

背景：程序上传配比表时会复制一份到 `~/.tbd_tagger/`（文件名带时间戳），
「沿用上次」时输入框显示的是这个副本路径。用户看到的是
`/Users/xxx/.tbd_tagger/科目代码汇总表/xxx_20261215_075723.xlsx`，
既不是自己上传的原路径，又带上一串看不懂的日期，误以为文件被"改了地方"。

修复：
1. `core/tbd_config.py` 的记忆记录里补上原文件的完整路径（`src_path`）；
2. 界面「沿用上次」时，输入框显示原路径，小字里说明用的是记忆副本。

本测试覆盖引擎层的记录字段（无 UI 依赖，可独立测试）。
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


class TestRememberSourcePath:
    """记忆记录里必须记下原文件路径"""

    def test_records_source_path(self, memory_root):
        """上传时应记住原文件的完整路径"""
        src = memory_root.parent / "法人公司名称索引表2026.xlsx"
        src.write_text("索引内容", encoding="utf-8")

        rec = tbd_config.remember_table("index", src)

        assert "src_path" in rec, f"记忆记录应含原路径字段，实际字段: {list(rec)}"
        assert Path(rec["src_path"]) == src, (
            f"原路径应为 {src}，实际 {rec.get('src_path')}"
        )

    def test_source_path_is_absolute(self, memory_root, monkeypatch):
        """原路径应存绝对路径，否则换个目录就找不到了"""
        monkeypatch.chdir(memory_root.parent)
        src = Path("相对路径表.xlsx")
        src.write_text("内容", encoding="utf-8")

        rec = tbd_config.remember_table("acct", src)

        assert Path(rec["src_path"]).is_absolute(), (
            f"原路径应为绝对路径，实际 {rec['src_path']}"
        )

    def test_saved_path_is_still_the_snapshot(self, memory_root):
        """存档路径仍应是记忆目录里的副本（带时间戳），这是留快照的原意"""
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")

        rec = tbd_config.remember_table("acct", src)

        assert Path(rec["saved_path"]).exists(), "副本应真实存在"
        assert Path(rec["saved_path"]).parent == memory_root / "科目代码汇总表", (
            "副本应放在记忆目录里"
        )

    def test_persisted_config_contains_src_path(self, memory_root):
        """写进 config.json 的也要带原路径（重启后还要显示原路径）"""
        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        tbd_config.remember_table("acct", src)

        # 重新读一次配置（模拟程序重启）
        cfg = tbd_config._load_config()
        assert "src_path" in cfg["acct"], "config.json 里应保存原路径"
        assert Path(cfg["acct"]["src_path"]) == src

    def test_old_config_without_src_path_still_works(self, memory_root):
        """老版本写的 config.json 没有 src_path，读取时不能报错"""
        # 手工造一份老格式配置
        saved = memory_root / "科目代码汇总表"
        saved.mkdir(parents=True, exist_ok=True)
        snapshot = saved / "老表_20260101_000000.xlsx"
        snapshot.write_text("内容", encoding="utf-8")
        memory_root.mkdir(parents=True, exist_ok=True)
        (memory_root / "config.json").write_text(
            '{"acct": {"file_name": "老表.xlsx", "upload_time": "2026-01-01 00:00:00",'
            f' "saved_path": "{snapshot}"}}}}',
            encoding="utf-8",
        )

        rec = tbd_config.get_remembered("acct")
        assert rec is not None, "老配置应仍能读出记忆"
        # 没有 src_path 时应返回空串，界面据此回退显示副本路径
        assert rec.get("src_path", "") == "", "缺失时 src_path 应为空串而不是报错"


class TestMigrateLegacyConfig:
    """老配置（没有 src_path）应能自动补出原路径"""

    def test_migrate_finds_original_in_last_dir(self, memory_root):
        """在「上次打开目录」里能找到原文件时，应自动补上原路径"""
        work = memory_root.parent / "工作目录"
        work.mkdir(parents=True, exist_ok=True)
        original = work / "法人公司名称索引表2026.xlsx"
        original.write_text("索引内容", encoding="utf-8")

        # 造一份老配置，并记下 last_dir
        saved = memory_root / "法人公司名称索引表"
        saved.mkdir(parents=True, exist_ok=True)
        snapshot = saved / "法人公司名称索引表2026_20260101_000000.xlsx"
        snapshot.write_text("索引内容", encoding="utf-8")
        (memory_root / "config.json").write_text(
            '{"index": {"file_name": "法人公司名称索引表2026.xlsx",'
            ' "upload_time": "2026-01-01 00:00:00",'
            f' "saved_path": "{snapshot}", "last_dir": "{work}"}}}}',
            encoding="utf-8",
        )

        rec = tbd_config.get_remembered("index")
        assert rec is not None
        assert rec.get("src_path") == str(original), (
            f"应自动补出原路径 {original}，实际 {rec.get('src_path')}"
        )

    def test_migrate_keeps_config_when_original_gone(self, memory_root):
        """原文件已不存在时，迁移不应报错，也不该乱填路径"""
        saved = memory_root / "科目代码汇总表"
        saved.mkdir(parents=True, exist_ok=True)
        snapshot = saved / "老表_20260101_000000.xlsx"
        snapshot.write_text("内容", encoding="utf-8")
        gone_dir = memory_root.parent / "已删除的目录"
        (memory_root / "config.json").write_text(
            '{"acct": {"file_name": "老表.xlsx", "upload_time": "2026-01-01 00:00:00",'
            f' "saved_path": "{snapshot}", "last_dir": "{gone_dir}"}}}}',
            encoding="utf-8",
        )

        rec = tbd_config.get_remembered("acct")
        assert rec is not None, "原文件没了也仍应能读出记忆（用副本）"
        assert rec.get("src_path", "") == "", "找不到原文件时不应乱填路径"

    def test_migrate_is_persisted(self, memory_root):
        """迁移结果应写回 config.json，下次启动不用再算一次"""
        work = memory_root.parent / "工作目录"
        work.mkdir(parents=True, exist_ok=True)
        original = work / "原表.xlsx"
        original.write_text("内容", encoding="utf-8")
        saved = memory_root / "科目代码汇总表"
        saved.mkdir(parents=True, exist_ok=True)
        snapshot = saved / "原表_20260101_000000.xlsx"
        snapshot.write_text("内容", encoding="utf-8")
        (memory_root / "config.json").write_text(
            '{"acct": {"file_name": "原表.xlsx", "upload_time": "2026-01-01 00:00:00",'
            f' "saved_path": "{snapshot}", "last_dir": "{work}"}}}}',
            encoding="utf-8",
        )

        tbd_config.get_remembered("acct")

        cfg = tbd_config._load_config()
        assert cfg["acct"].get("src_path") == str(original), (
            "迁移结果应写回 config.json"
        )


class TestLastDirNotLost:
    """上传配比表不能把「上次打开目录」冲掉。

    背景：老版本 `remember_table` 直接 `cfg[kind] = rec`，把该类型的
    其他字段（特别是 last_dir）整个覆盖掉了。last_dir 丢了以后，
    老配置就无法反查原文件路径，界面只能显示副本路径。
    """

    def test_remember_table_keeps_last_dir(self, memory_root):
        """先记住目录再上传，目录信息应保留"""
        tbd_config.remember_last_dir("acct", "/tmp/某个目录")

        src = memory_root.parent / "原表.xlsx"
        src.write_text("内容", encoding="utf-8")
        tbd_config.remember_table("acct", src)

        assert tbd_config.get_last_dir("acct") == "/tmp/某个目录", (
            "上传配比表不应把「上次打开目录」冲掉"
        )

    def test_new_upload_records_both_paths(self, memory_root):
        """新上传时应同时记下原路径和副本路径"""
        work = memory_root.parent / "工作目录"
        work.mkdir(parents=True, exist_ok=True)
        original = work / "原表.xlsx"
        original.write_text("内容", encoding="utf-8")

        tbd_config.remember_last_dir("acct", str(work))
        rec = tbd_config.remember_table("acct", original)

        assert rec["src_path"] == str(original.resolve()), "应记下原文件路径"
        assert Path(rec["saved_path"]).exists(), "应记下副本路径"
        assert tbd_config.get_last_dir("acct") == str(work), "目录信息应保留"
