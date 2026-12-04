"""P2-3：配比表记忆目录不得无限堆积敏感财务数据。

背景：`core/tbd_config.py` 的 `remember_table` 每次上传都把配比表复制到
`~/.tbd_tagger/科目代码汇总表/` 等目录，文件名带时间戳，**永不过期清理**。
配比表是被审计单位的敏感财务数据，无限堆积有泄露风险。

修复：保留最近 N 份（默认 5），超出后删除最旧的。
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


class TestRememberTableRetention:
    def test_keeps_only_recent_n(self, memory_root):
        """连续上传超过保留上限后，只保留最近 N 份"""
        for i in range(8):
            src = memory_root.parent / f"src_{i}.xlsx"
            src.write_text(f"内容{i}", encoding="utf-8")
            tbd_config.remember_table("acct", src)

        saved = list((memory_root / "科目代码汇总表").glob("*.xlsx"))
        assert len(saved) <= tbd_config.MAX_REMEMBERED, (
            f"记忆目录应最多保留 {tbd_config.MAX_REMEMBERED} 份，实际 {len(saved)}"
        )

    def test_keeps_most_recent(self, memory_root):
        """被保留的应是最近上传的（旧的被清掉）"""
        for i in range(8):
            src = memory_root.parent / f"src_{i}.xlsx"
            src.write_text(f"内容{i}", encoding="utf-8")
            tbd_config.remember_table("acct", src)

        # 最新的那份一定还在
        latest = tbd_config.get_remembered("acct")
        assert latest is not None, "最近一次记忆必须可用"
        assert Path(latest["saved_path"]).exists(), "最新记忆的对应文件不能被清掉"

    def test_latest_remembered_always_available(self, memory_root):
        """清理绝不能把"沿用上次"正在指向的那份删掉"""
        for i in range(8):
            src = memory_root.parent / f"src_{i}.xlsx"
            src.write_text(f"内容{i}", encoding="utf-8")
            tbd_config.remember_table("acct", src)
            rec = tbd_config.get_remembered("acct")
            assert rec is not None
            assert Path(rec["saved_path"]).exists(), (
                f"第 {i} 次上传后，当前记忆指向的文件被误删"
            )

    def test_does_not_touch_other_kind(self, memory_root):
        """清理 acct 时不应影响 index 目录"""
        for i in range(8):
            src = memory_root.parent / f"src_{i}.xlsx"
            src.write_text("x", encoding="utf-8")
            tbd_config.remember_table("acct", src)
        idx = memory_root.parent / "idx.xlsx"
        idx.write_text("索引", encoding="utf-8")
        tbd_config.remember_table("index", idx)

        assert tbd_config.get_remembered("index") is not None
        assert Path(tbd_config.get_remembered("index")["saved_path"]).exists()

    def test_fewer_than_limit_no_deletion(self, memory_root):
        """少于上限时不应删除任何文件"""
        for i in range(3):
            src = memory_root.parent / f"src_{i}.xlsx"
            src.write_text(f"内容{i}", encoding="utf-8")
            tbd_config.remember_table("acct", src)
        saved = list((memory_root / "科目代码汇总表").glob("*.xlsx"))
        assert len(saved) == 3
