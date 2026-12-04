"""P1-4 / P2-1：界面事件重入与输出目录逃逸的回归测试。"""
from __future__ import annotations

import inspect

import pytest


class TestNoProcessEventsInBusinessLogic:
    """P1-4：业务逻辑中间不得调用 QApplication.processEvents()

    processEvents 会投递所有待处理事件，可能让用户在扫描过程中触发
    破坏性写入（执行替换）。需要刷新界面应改用 QTimer.singleShot(0, ...)。
    """

    @pytest.mark.parametrize("module_name", [
        "ui.link_tool", "ui.rename_tool", "ui.sample_tool",
        "ui.bankflow_tool", "ui.journal_tool", "ui.aging_tool",
    ])
    def test_no_process_events(self, module_name):
        import importlib
        import importlib.util
        spec = importlib.util.find_spec(module_name)
        # 用源码检查而非 import，避免加载 Qt 控件
        import pathlib
        path = pathlib.Path(spec.origin)
        src = path.read_text(encoding="utf-8")
        # 排除注释行：注释里可以解释“为什么不能用 processEvents”，
        # 但可执行代码里绝不能出现
        code_lines = [ln for ln in src.splitlines()
                      if not ln.strip().startswith("#")]
        assert not any("processEvents(" in ln for ln in code_lines), (
            f"{module_name} 中仍有 processEvents 调用，可能造成事件重入"
        )


class TestTbdTaggerPathSanitized:
    """P2-1：板块名称/期间含路径分隔符时不得逃出输出目录"""

    def test_prefix_is_sanitized_in_source(self):
        """tbd_tagger 的输出前缀必须经过 safe_name 消毒"""
        from core import tbd_tagger
        src = inspect.getsource(tbd_tagger.tag_tbd)
        assert "safe_name" in src, (
            "tag_tbd 的输出路径未使用 safe_name，板块名含 / 时会逃出输出目录"
        )

    def test_sanitized_prefix_cannot_escape(self, tmp_path):
        """模拟：板块名含斜杠时，最终路径仍必须在输出目录内"""
        from core.utils import safe_name

        out = tmp_path / "out"
        out.mkdir()
        standard, sector_name, period = "新准则", "天猫/校园", "202513-4"

        # 用修复后的方式构造路径
        prefix = safe_name(f"{standard}_{sector_name}")
        p = out / f"{prefix}_打标后TBD_{safe_name(period)}.csv"

        assert p.parent == out, f"路径逃出了输出目录: {p}"
        for bad in ["/", ":", "*", "\\"]:
            assert bad not in p.name

    def test_safe_name_removes_separators(self):
        """safe_name 应把路径分隔符替换成下划线"""
        from core.utils import safe_name
        assert "/" not in safe_name("天猫/校园")
        assert ":" not in safe_name("A:B")
        assert "*" not in safe_name("A*B")
