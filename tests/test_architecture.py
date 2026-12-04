"""P2-10：架构分层约束 —— core/ 引擎层不得依赖 PySide6。

项目铁律（AGENTS.md）：业务逻辑一律放 core/，保持"零 UI 依赖"，
这样引擎可以脱离界面被 pytest 直接测试。

此前 core/tbd_app.py 直接 import PySide6，把 480 行界面逻辑放进了引擎层，
违反了这条约定。本测试守住这条边界。
"""
from __future__ import annotations

import pathlib

import pytest

CORE_DIR = pathlib.Path(__file__).resolve().parent.parent / "core"


def _core_ui_dependencies():
    """返回 core/ 下所有 import 了 PySide6 的文件。

    例外：theme.py（主题管理）与 sheet_selector.py（工作表选择小部件）
    在 AGENTS.md 的项目结构里就明确列在 core/ 下，属于项目认可的 UI 辅助，
    不算违规。本约束针对的是把**业务界面**塞进引擎层的行为（tbd_app.py）。
    """
    allowed = {"theme.py", "sheet_selector.py"}
    offenders = []
    for py in CORE_DIR.glob("*.py"):
        if py.name in allowed:
            continue
        src = py.read_text(encoding="utf-8")
        for line in src.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "import PySide6" in line or "from PySide6" in line:
                offenders.append((py.name, stripped))
                break
    return offenders


class TestCoreHasNoUIDependency:
    def test_no_pyside6_import_in_core(self):
        """core/ 任何文件都不应 import PySide6"""
        offenders = _core_ui_dependencies()
        assert offenders == [], (
            f"core/ 引擎层不应依赖 PySide6，发现: {offenders}"
        )

    def test_tbd_widget_moved_to_ui(self):
        """TBD 打标的界面控件应放在 ui/ 而不是 core/"""
        assert not (CORE_DIR / "tbd_app.py").exists() or \
            "import PySide6" not in (CORE_DIR / "tbd_app.py").read_text(encoding="utf-8"), \
            "core/tbd_app.py 仍含界面代码，应迁移到 ui/"


class TestCoreModulesImportable:
    """迁移后引擎仍应能被正常导入（防止拆分时把导入关系改坏）"""

    @pytest.mark.parametrize("module", [
        "core.journal_engine", "core.bankflow_engine", "core.sample_engine",
        "core.tbd_tagger", "core.tbd_splitter", "core.tbd_merge_engine",
        "core.aging_engine", "core.utils",
    ])
    def test_engine_importable(self, module):
        import importlib
        m = importlib.import_module(module)
        assert m is not None
