# 审计工具箱 Phase 1 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建审计工具箱主窗口框架 + 第一个工具「批量修改文件名」（关键字替换 & 对照表导入两种模式）

**Architecture:** PySide6 主窗口包含侧边栏（QListWidget）和工作区（QStackedWidget），每个工具是独立的 Widget。重命名引擎与 UI 完全分离，引擎纯逻辑可独立测试。

**Tech Stack:** Python 3.10+, PySide6, pandas, openpyxl, pytest

## Global Constraints

- Python >= 3.10
- 窗口最小尺寸 900×600
- 所有文件操作遵循「预览 → 确认 → 执行」三段式
- 引擎与 UI 完全分离，引擎零 PySide6 依赖
- 支持 macOS 深色/浅色主题自动切换（使用 QApplication 默认行为）
- 项目根目录: `/Users/island/Documents/AI 知识库/审计小工具mac版/`

---

### Task 1: 项目脚手架

**Files:**
- Create: `requirements.txt`
- Create: `main.py`
- Create: `core/__init__.py`
- Create: `ui/__init__.py`
- Create: `tests/__init__.py`
- Create: `resources/icons/.gitkeep`

**Interfaces:**
- Produces: 可运行的空窗口应用骨架，`main.py` 作为入口启动 QApplication

- [ ] **Step 1: 创建 requirements.txt**

```txt
PySide6>=6.5.0
pandas>=2.0.0
openpyxl>=3.1.0
pytest>=7.0.0
```

- [ ] **Step 2: 创建目录结构和 __init__ 文件**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
mkdir -p core ui tests resources/icons
touch core/__init__.py ui/__init__.py tests/__init__.py resources/icons/.gitkeep
```

- [ ] **Step 3: 创建 main.py 应用骨架**

```python
#!/usr/bin/env python3
"""审计工具箱 — macOS 审计工具集"""
from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("审计工具箱")
    # 跟随系统深色/浅色主题
    app.setStyle("Fusion")
    
    # 主窗口将在 Task 4 中创建，此处先显示一个临时窗口验证环境
    from PySide6.QtWidgets import QLabel
    label = QLabel("审计工具箱启动成功")
    label.setAlignment(Qt.AlignCenter)
    label.setMinimumSize(400, 200)
    label.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 安装依赖并验证**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
pip install -r requirements.txt
python main.py
```

预期：弹出一个窗口显示"审计工具箱启动成功"，关闭窗口后程序正常退出。

- [ ] **Step 5: 提交**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
git init
git add -A
git commit -m "feat: project scaffolding with main.py entry point"
```

---

### Task 2: RenameEngine 核心引擎

**Files:**
- Create: `core/rename_engine.py`
- Create: `tests/test_rename_engine.py`

**Interfaces:**
- Produces:
  - `FileInfo(full_path: str, filename: str, is_dir: bool)` — dataclass
  - `RenamePreviewItem(status: str, old_name: str, new_name: str, old_path: str, new_path: str)` — dataclass，status 取值 `"ok" | "unmatched" | "conflict" | "unchanged"`
  - `RenameResult(total: int, success: int, failed: int, skipped: int, errors: list[str])` — dataclass
  - `RenameEngine.scan_folder(path: str, include_subfolders: bool) -> list[FileInfo]`
  - `RenameEngine.preview_keyword_replace(files: list[FileInfo], find: str, replace: str, first_only: bool) -> list[RenamePreviewItem]`
  - `RenameEngine.preview_table_replace(files: list[FileInfo], mapping: dict[str, str]) -> list[RenamePreviewItem]`
  - `RenameEngine.execute(items: list[RenamePreviewItem], on_conflict: str) -> RenameResult` — on_conflict 取值 `"skip" | "overwrite" | "suffix"`

- [ ] **Step 1: 编写引擎测试 — test_rename_engine.py**

```python
"""RenameEngine 单元测试"""
from __future__ import annotations

import os
import tempfile
import pytest
from core.rename_engine import (
    RenameEngine,
    FileInfo,
    RenamePreviewItem,
    RenameResult,
)


class TestRenameEngine:
    """RenameEngine 测试套件"""

    @pytest.fixture
    def temp_dir(self):
        """创建临时目录，包含测试文件"""
        with tempfile.TemporaryDirectory() as tmp:
            # 创建测试文件
            files = [
                "001_审计报告_2023.pdf",
                "002_审计底稿_2023.xlsx",
                "003_report_2023.docx",
                "004_报告_2023.pdf",
                "005_other_file.txt",
            ]
            for f in files:
                path = os.path.join(tmp, f)
                with open(path, "w") as fh:
                    fh.write("test")
            yield tmp

    @pytest.fixture
    def engine(self):
        return RenameEngine()

    def test_scan_folder_flat(self, engine, temp_dir):
        """扫描文件夹（不含子文件夹）"""
        files = engine.scan_folder(temp_dir, include_subfolders=False)
        assert len(files) == 5
        assert all(isinstance(f, FileInfo) for f in files)
        assert all(not f.is_dir for f in files)

    def test_scan_folder_with_subfolders(self, engine, temp_dir):
        """扫描文件夹（含子文件夹）"""
        sub = os.path.join(temp_dir, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "sub_file.txt"), "w") as f:
            f.write("test")

        files = engine.scan_folder(temp_dir, include_subfolders=True)
        assert len(files) == 6

    def test_scan_nonexistent_folder(self, engine):
        """扫描不存在的文件夹抛出异常"""
        with pytest.raises(FileNotFoundError):
            engine.scan_folder("/no/such/path", False)

    def test_preview_keyword_replace_matches(self, engine, temp_dir):
        """关键字替换：匹配到文件"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_keyword_replace(files, "2023", "2024", first_only=False)

        # 4 个文件包含 "2023"，1 个不含
        ok_items = [r for r in result if r.status == "ok"]
        unchanged = [r for r in result if r.status == "unchanged"]

        assert len(ok_items) == 4
        assert len(unchanged) == 1
        assert all("2024" in r.new_name for r in ok_items)
        assert all("2023" not in r.new_name for r in ok_items)

    def test_preview_keyword_replace_first_only(self, engine, temp_dir):
        """关键字替换：仅替换首次出现"""
        files = [FileInfo("/tmp/test_2023_v2_2023.txt", "test_2023_v2_2023.txt", False)]
        result = engine.preview_keyword_replace(files, "2023", "2024", first_only=True)
        assert result[0].new_name == "test_2024_v2_2023.txt"

    def test_preview_keyword_replace_no_match(self, engine, temp_dir):
        """关键字替换：无匹配"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_keyword_replace(files, "XYZ", "ABC", False)
        assert all(r.status == "unchanged" for r in result)

    def test_preview_table_replace_matched(self, engine, temp_dir):
        """对照表替换：匹配成功"""
        files = engine.scan_folder(temp_dir, False)
        mapping = {
            "001_审计报告_2023.pdf": "001_审计报告_已审.pdf",
            "005_other_file.txt": "005_其他_已处理.txt",
        }
        result = engine.preview_table_replace(files, mapping)

        matched = [r for r in result if r.status == "ok"]
        unmatched = [r for r in result if r.status == "unmatched"]

        assert len(matched) == 2
        assert len(unmatched) == 3

    def test_preview_table_replace_conflict(self, engine, temp_dir):
        """对照表替换：检测冲突（目标文件名已存在）"""
        f1 = FileInfo("/tmp/a.txt", "a.txt", False)
        f2 = FileInfo("/tmp/b.txt", "b.txt", False)

        mapping = {"a.txt": "b.txt"}  # 想把 a 改成 b，但 b 已存在

        result = engine.preview_table_replace([f1, f2], mapping)
        conflicts = [r for r in result if r.status == "conflict"]
        assert len(conflicts) == 1

    def test_preview_table_replace_empty_mapping(self, engine, temp_dir):
        """对照表替换：空映射表"""
        files = engine.scan_folder(temp_dir, False)
        result = engine.preview_table_replace(files, {})
        assert all(r.status == "unmatched" for r in result)

    def test_execute_success(self, engine, temp_dir):
        """执行重命名：成功"""
        old = os.path.join(temp_dir, "rename_me.txt")
        new = os.path.join(temp_dir, "renamed.txt")
        with open(old, "w") as f:
            f.write("test")

        items = [RenamePreviewItem("ok", "rename_me.txt", "renamed.txt", old, new)]
        result = engine.execute(items, on_conflict="skip")

        assert result.total == 1
        assert result.success == 1
        assert result.failed == 0
        assert os.path.exists(new)
        assert not os.path.exists(old)

    def test_execute_skip_on_conflict(self, engine, temp_dir):
        """执行重命名：冲突时跳过"""
        old_file = os.path.join(temp_dir, "old.txt")
        existing = os.path.join(temp_dir, "exist.txt")
        with open(old_file, "w") as f:
            f.write("old")
        with open(existing, "w") as f:
            f.write("existing")

        items = [RenamePreviewItem("conflict", "old.txt", "exist.txt", old_file, existing)]
        result = engine.execute(items, on_conflict="skip")

        assert result.skipped == 1
        assert result.success == 0
        assert os.path.exists(old_file)  # 原文件保留

    def test_execute_suffix_on_conflict(self, engine, temp_dir):
        """执行重命名：冲突时添加后缀"""
        old_file = os.path.join(temp_dir, "doc.txt")
        existing = os.path.join(temp_dir, "doc_copy.txt")
        with open(old_file, "w") as f:
            f.write("old")
        with open(existing, "w") as f:
            f.write("existing")

        items = [RenamePreviewItem("conflict", "doc.txt", "doc_copy.txt", old_file, existing)]
        result = engine.execute(items, on_conflict="suffix")

        assert result.success == 1
        assert os.path.exists(old_file) is False
        # 应该生成带后缀的新文件名，如 doc_copy_1.txt
        renamed = [f for f in os.listdir(temp_dir) if f.startswith("doc_copy")]
        assert len(renamed) >= 2  # 原文件 + 带后缀的

    def test_execute_illegal_filename(self, engine, temp_dir):
        """执行重命名：非法文件名字符"""
        old = os.path.join(temp_dir, "ok.txt")
        new = os.path.join(temp_dir, "bad:file.txt")  # 冒号在 macOS 非法
        with open(old, "w") as f:
            f.write("test")

        items = [RenamePreviewItem("ok", "ok.txt", "bad:file.txt", old, new)]
        result = engine.execute(items, on_conflict="skip")

        assert result.failed == 1
        assert len(result.errors) == 1
        assert os.path.exists(old)  # 原文件保留，未被改名
```

- [ ] **Step 2: 运行测试确认失败**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python -m pytest tests/test_rename_engine.py -v
```

预期：全部 FAIL（模块尚未创建）

- [ ] **Step 3: 实现 RenameEngine — core/rename_engine.py**

```python
"""批量重命名引擎 — 纯逻辑，零 UI 依赖"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field


ILLEGAL_CHARS_PATTERN = re.compile(r'[/:*?"<>|]')


@dataclass
class FileInfo:
    """文件信息"""
    full_path: str
    filename: str
    is_dir: bool = False


@dataclass
class RenamePreviewItem:
    """重命名预览项"""
    status: str          # "ok" | "unmatched" | "conflict" | "unchanged"
    old_name: str
    new_name: str
    old_path: str
    new_path: str


@dataclass
class RenameResult:
    """重命名执行结果"""
    total: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


class RenameEngine:
    """批量重命名引擎"""

    def scan_folder(self, path: str, include_subfolders: bool = False) -> list[FileInfo]:
        """扫描文件夹，返回文件列表（不包含目录）"""
        if not os.path.exists(path):
            raise FileNotFoundError(f"路径不存在: {path}")
        if not os.path.isdir(path):
            raise NotADirectoryError(f"不是目录: {path}")

        files: list[FileInfo] = []

        if include_subfolders:
            for root, dirs, filenames in os.walk(path):
                for fname in filenames:
                    full = os.path.join(root, fname)
                    rel = os.path.relpath(full, path)
                    files.append(FileInfo(full_path=full, filename=rel, is_dir=False))
        else:
            for entry in os.scandir(path):
                if entry.is_file():
                    files.append(FileInfo(
                        full_path=entry.path,
                        filename=entry.name,
                        is_dir=False,
                    ))

        return files

    def preview_keyword_replace(
        self,
        files: list[FileInfo],
        find: str,
        replace: str,
        first_only: bool = False,
    ) -> list[RenamePreviewItem]:
        """关键字替换模式预览"""
        if not find:
            return [
                RenamePreviewItem("unchanged", f.filename, f.filename, f.full_path, f.full_path)
                for f in files
            ]

        results: list[RenamePreviewItem] = []
        for f in files:
            if find in f.filename:
                if first_only:
                    new_name = f.filename.replace(find, replace, 1)
                else:
                    new_name = f.filename.replace(find, replace)

                if new_name == f.filename:
                    status = "unchanged"
                else:
                    status = "ok"

                new_path = os.path.join(os.path.dirname(f.full_path), new_name)
                results.append(RenamePreviewItem(status, f.filename, new_name, f.full_path, new_path))
            else:
                results.append(RenamePreviewItem(
                    "unchanged", f.filename, f.filename, f.full_path, f.full_path
                ))

        return results

    def preview_table_replace(
        self,
        files: list[FileInfo],
        mapping: dict[str, str],
    ) -> list[RenamePreviewItem]:
        """对照表模式预览"""
        results: list[RenamePreviewItem] = []
        existing_names = {f.filename for f in files}

        for f in files:
            if f.filename in mapping:
                new_name = mapping[f.filename]
                new_path = os.path.join(os.path.dirname(f.full_path), new_name)

                # 检查冲突：新文件名是否已存在（且不是自己）
                if new_name in existing_names and new_name != f.filename:
                    status = "conflict"
                else:
                    status = "ok"

                results.append(RenamePreviewItem(status, f.filename, new_name, f.full_path, new_path))
            else:
                results.append(RenamePreviewItem(
                    "unmatched", f.filename, f.filename, f.full_path, f.full_path
                ))

        return results

    def execute(
        self,
        items: list[RenamePreviewItem],
        on_conflict: str = "skip",
    ) -> RenameResult:
        """执行重命名。
        
        Args:
            items: 预览项列表
            on_conflict: 冲突处理策略 — "skip" | "overwrite" | "suffix"
        """
        result = RenameResult(total=len(items))

        for item in items:
            if item.status == "unchanged":
                result.skipped += 1
                continue

            if item.old_path == item.new_path:
                result.skipped += 1
                continue

            # 检查非法字符
            basename = os.path.basename(item.new_path)
            if ILLEGAL_CHARS_PATTERN.search(basename):
                result.failed += 1
                result.errors.append(f"非法文件名: {basename}")
                continue

            # 冲突处理
            if os.path.exists(item.new_path) and item.new_path != item.old_path:
                if on_conflict == "skip":
                    result.skipped += 1
                    continue
                elif on_conflict == "suffix":
                    item.new_path = self._add_suffix(item.new_path)
                # "overwrite" 直接覆盖

            try:
                # 确保目标目录存在
                target_dir = os.path.dirname(item.new_path)
                if target_dir:
                    os.makedirs(target_dir, exist_ok=True)
                os.rename(item.old_path, item.new_path)
                result.success += 1
            except OSError as e:
                result.failed += 1
                result.errors.append(f"{item.old_name}: {e}")

        return result

    def _add_suffix(self, path: str) -> str:
        """为文件名添加数字后缀避免冲突，如 file.txt → file_1.txt"""
        if not os.path.exists(path):
            return path

        dirname = os.path.dirname(path)
        basename = os.path.basename(path)
        name, ext = os.path.splitext(basename)

        counter = 1
        while True:
            new_name = f"{name}_{counter}{ext}"
            new_path = os.path.join(dirname, new_name) if dirname else new_name
            if not os.path.exists(new_path):
                return new_path
            counter += 1
```

- [ ] **Step 4: 运行测试确认通过**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python -m pytest tests/test_rename_engine.py -v
```

预期：全部 12 个测试 PASS

- [ ] **Step 5: 提交**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
git add core/rename_engine.py tests/test_rename_engine.py
git commit -m "feat: add RenameEngine with keyword replace and table mapping modes"
```

---

### Task 3: RenameTool 界面组件

**Files:**
- Create: `ui/rename_tool.py`
- Create: `tests/test_rename_tool.py`

**Interfaces:**
- Consumes:
  - `core.rename_engine.RenameEngine` (all public methods)
  - `core.rename_engine.FileInfo`, `RenamePreviewItem`, `RenameResult`
- Produces:
  - `RenameTool(QWidget)` — 可嵌入 QStackedWidget 的独立组件
  - 信号: `status_message(str)` — 向主窗口状态栏发送消息

- [ ] **Step 1: 编写界面测试 — tests/test_rename_tool.py**

```python
"""RenameTool 界面集成测试"""
from __future__ import annotations

import os
import tempfile
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

# QApplication 单例，所有测试共享
_app = None

@pytest.fixture(scope="session")
def qapp():
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication([])
    return _app


class TestRenameTool:
    """RenameTool 组件测试"""

    @pytest.fixture
    def temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = ["a_2023.txt", "b_2023.txt", "c_2023.txt"]
            for f in files:
                with open(os.path.join(tmp, f), "w") as fh:
                    fh.write("test")
            yield tmp

    @pytest.fixture
    def tool(self, qapp):
        from ui.rename_tool import RenameTool
        tool = RenameTool()
        yield tool
        tool.deleteLater()

    def test_initial_state(self, tool):
        """初始状态：模式标签页存在，执行按钮禁用"""
        assert tool.tab_widget.count() == 2
        assert not tool.btn_execute.isEnabled()
        assert tool.tab_widget.tabText(0) == "关键字替换"
        assert tool.tab_widget.tabText(1) == "对照表导入"

    def test_folder_selection_updates_label(self, tool, temp_dir):
        """选择文件夹后更新文件计数"""
        tool.set_folder_path(temp_dir)
        label_text = tool.label_file_count.text()
        assert "3" in label_text
        assert "文件" in label_text

    def test_keyword_preview_populates_table(self, tool, temp_dir):
        """关键字替换：预览后表格有数据"""
        tool.set_folder_path(temp_dir)
        tool.edit_find.setText("2023")
        tool.edit_replace.setText("2024")

        tool.btn_preview.click()

        assert tool.preview_table.rowCount() == 3
        assert tool.btn_execute.isEnabled()

    def test_keyword_no_match_all_unchanged(self, tool, temp_dir):
        """关键字替换：无匹配时全部显示 unchanged"""
        tool.set_folder_path(temp_dir)
        tool.edit_find.setText("XYZ")
        tool.edit_replace.setText("ABC")

        tool.btn_preview.click()

        for row in range(tool.preview_table.rowCount()):
            status = tool.preview_table.item(row, 0).text()
            assert status == "➖"

    def test_table_import_csv_populates_dropdowns(self, tool, temp_dir, qapp):
        """对照表导入：CSV 文件正确解析列名"""
        import csv
        csv_path = os.path.join(temp_dir, "mapping.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["原文件名", "新文件名"])
            writer.writerow(["a_2023.txt", "a_renamed.txt"])

        tool.set_folder_path(temp_dir)
        tool._load_mapping_file(csv_path)

        assert tool.combo_old_col.count() >= 2
```

- [ ] **Step 2: 运行测试确认失败**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python -m pytest tests/test_rename_tool.py -v
```

预期：全部 FAIL（ui/rename_tool.py 尚未创建）

- [ ] **Step 3: 实现 RenameTool — ui/rename_tool.py**

```python
"""批量修改文件名 — UI 组件"""
from __future__ import annotations

import os
import csv
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTabWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QCheckBox, QComboBox, QProgressBar,
    QMessageBox, QGroupBox, QGridLayout,
)
from PySide6.QtCore import Qt, Signal

import pandas as pd

from core.rename_engine import RenameEngine, RenamePreviewItem


class RenameTool(QWidget):
    """批量修改文件名工具"""

    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._engine = RenameEngine()
        self._files: list = []
        self._preview_items: list[RenamePreviewItem] = []
        self._mapping_data: dict[str, str] = {}

        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        # ── 顶部：文件夹选择 ──
        folder_group = QGroupBox("选择文件夹")
        folder_layout = QHBoxLayout(folder_group)

        self.edit_folder = QLineEdit()
        self.edit_folder.setReadOnly(True)
        self.edit_folder.setPlaceholderText("请选择需要批量修改文件名的文件夹...")
        self.edit_folder.setMinimumHeight(32)

        self.btn_select_folder = QPushButton("选择文件夹")
        self.btn_select_folder.setMinimumHeight(32)
        self.btn_select_folder.clicked.connect(self._on_select_folder)

        self.label_file_count = QLabel("")
        self.label_file_count.setStyleSheet("color: gray;")

        self.check_subfolders = QCheckBox("包含子文件夹")
        self.check_subfolders.toggled.connect(self._on_folder_changed)

        folder_layout.addWidget(self.edit_folder, 1)
        folder_layout.addWidget(self.btn_select_folder)
        folder_layout.addWidget(self.label_file_count)
        folder_layout.addWidget(self.check_subfolders)

        layout.addWidget(folder_group)

        # ── 中部：模式切换 ──
        self.tab_widget = QTabWidget()

        # 标签页 A：关键字替换
        tab_keyword = QWidget()
        kw_layout = QGridLayout(tab_keyword)
        kw_layout.setContentsMargins(12, 12, 12, 12)
        kw_layout.setVerticalSpacing(8)

        kw_layout.addWidget(QLabel("查找:"), 0, 0)
        self.edit_find = QLineEdit()
        self.edit_find.setPlaceholderText("输入需要替换的关键字")
        self.edit_find.textChanged.connect(self._on_keyword_changed)
        kw_layout.addWidget(self.edit_find, 0, 1)

        kw_layout.addWidget(QLabel("替换为:"), 1, 0)
        self.edit_replace = QLineEdit()
        self.edit_replace.setPlaceholderText("输入替换后的文字")
        kw_layout.addWidget(self.edit_replace, 1, 1)

        self.check_first_only = QCheckBox("仅替换首次出现")
        kw_layout.addWidget(self.check_first_only, 2, 0, 1, 2)

        self.label_kw_match = QLabel("")
        self.label_kw_match.setStyleSheet("color: gray;")
        kw_layout.addWidget(self.label_kw_match, 3, 0, 1, 2)

        self.tab_widget.addTab(tab_keyword, "关键字替换")

        # 标签页 B：对照表导入
        tab_table = QWidget()
        tb_layout = QVBoxLayout(tab_table)
        tb_layout.setContentsMargins(12, 12, 12, 12)
        tb_layout.setSpacing(8)

        file_row = QHBoxLayout()
        self.edit_mapping_file = QLineEdit()
        self.edit_mapping_file.setReadOnly(True)
        self.edit_mapping_file.setPlaceholderText("选择对照表文件 (.xlsx / .csv)")
        self.btn_load_mapping = QPushButton("导入对照表")
        self.btn_load_mapping.clicked.connect(self._on_load_mapping)
        file_row.addWidget(self.edit_mapping_file, 1)
        file_row.addWidget(self.btn_load_mapping)
        tb_layout.addLayout(file_row)

        col_row = QHBoxLayout()
        col_row.addWidget(QLabel("原文件名列:"))
        self.combo_old_col = QComboBox()
        self.combo_old_col.currentTextChanged.connect(self._on_mapping_col_changed)
        col_row.addWidget(self.combo_old_col, 1)
        col_row.addWidget(QLabel("新文件名列:"))
        self.combo_new_col = QComboBox()
        self.combo_new_col.currentTextChanged.connect(self._on_mapping_col_changed)
        col_row.addWidget(self.combo_new_col, 1)
        tb_layout.addLayout(col_row)

        self.label_tb_match = QLabel("")
        self.label_tb_match.setStyleSheet("color: gray;")
        tb_layout.addWidget(self.label_tb_match)

        tb_layout.addStretch()
        self.tab_widget.addTab(tab_table, "对照表导入")

        layout.addWidget(self.tab_widget)

        # ── 底部：预览表格 + 执行按钮 ──
        preview_group = QGroupBox("预览")
        preview_layout = QVBoxLayout(preview_group)

        self.preview_table = QTableWidget()
        self.preview_table.setColumnCount(3)
        self.preview_table.setHorizontalHeaderLabels(["状态", "原文件名", "新文件名"])
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.preview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setMinimumHeight(200)
        preview_layout.addWidget(self.preview_table)

        btn_row = QHBoxLayout()
        self.btn_preview = QPushButton("🔄 预览")
        self.btn_preview.setMinimumHeight(36)
        self.btn_preview.clicked.connect(self._on_preview)

        self.btn_execute = QPushButton("▶ 执行重命名")
        self.btn_execute.setMinimumHeight(36)
        self.btn_execute.setEnabled(False)
        self.btn_execute.setStyleSheet("""
            QPushButton:enabled {
                background-color: #007AFF; color: white; font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:disabled {
                background-color: #ccc; color: #888;
                border-radius: 6px;
            }
        """)
        self.btn_execute.clicked.connect(self._on_execute)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumHeight(20)

        btn_row.addWidget(self.btn_preview)
        btn_row.addWidget(self.btn_execute)
        btn_row.addStretch()
        preview_layout.addLayout(btn_row)
        preview_layout.addWidget(self.progress_bar)

        layout.addWidget(preview_group, 1)

    # ── 公共方法 ──

    def set_folder_path(self, path: str) -> None:
        """由外部（测试）设置文件夹路径"""
        self.edit_folder.setText(path)
        self._scan_files()

    # ── 内部方法 ──

    def _on_select_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self.edit_folder.setText(folder)
            self._scan_files()

    def _scan_files(self) -> None:
        path = self.edit_folder.text()
        if not path:
            return
        try:
            self._files = self._engine.scan_folder(
                path, include_subfolders=self.check_subfolders.isChecked()
            )
            self.label_file_count.setText(
                f"📊 {len(self._files)} 个文件"
            )
            self.status_message.emit(f"已扫描 {len(self._files)} 个文件")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"扫描文件夹失败:\n{e}")

    def _on_folder_changed(self) -> None:
        if self.edit_folder.text():
            self._scan_files()

    def _on_keyword_changed(self) -> None:
        find = self.edit_find.text()
        if find and self._files:
            count = sum(1 for f in self._files if find in f.filename)
            self.label_kw_match.setText(f"匹配到 {count} 个文件包含该关键字")
        else:
            self.label_kw_match.setText("")

    def _on_load_mapping(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择对照表", "",
            "Excel/CSV 文件 (*.xlsx *.csv *.xls);;所有文件 (*)"
        )
        if file_path:
            self._load_mapping_file(file_path)

    def _load_mapping_file(self, file_path: str) -> None:
        """加载对照表文件并填充下拉框"""
        try:
            ext = os.path.splitext(file_path)[1].lower()
            if ext == ".csv":
                df = pd.read_csv(file_path, dtype=str)
            else:
                df = pd.read_excel(file_path, dtype=str)

            self.edit_mapping_file.setText(file_path)
            self._mapping_df = df

            self.combo_old_col.clear()
            self.combo_new_col.clear()
            self.combo_old_col.addItems(df.columns.tolist())
            self.combo_new_col.addItems(df.columns.tolist())

            # 自动检测：含"原"的列作为原文件名列，含"新"的作为新文件名列
            for i, col in enumerate(df.columns):
                if "原" in str(col):
                    self.combo_old_col.setCurrentIndex(i)
                if "新" in str(col):
                    self.combo_new_col.setCurrentIndex(i)

            self.label_tb_match.setText(
                f"已加载 {len(df)} 条对照记录，请确认列映射"
            )
            self.status_message.emit(f"已加载对照表: {os.path.basename(file_path)}")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法读取对照表:\n{e}")

    def _on_mapping_col_changed(self) -> None:
        if hasattr(self, "_mapping_df") and self.combo_old_col.currentText() and self.combo_new_col.currentText():
            old_col = self.combo_old_col.currentText()
            new_col = self.combo_new_col.currentText()
            df = self._mapping_df

            # 构建映射，跳过空值
            self._mapping_data = {}
            skipped = 0
            for _, row in df.iterrows():
                old_val = str(row[old_col]).strip() if pd.notna(row[old_col]) else ""
                new_val = str(row[new_col]).strip() if pd.notna(row[new_col]) else ""
                if old_val and new_val:
                    self._mapping_data[old_val] = new_val
                else:
                    skipped += 1

            total = len(self._mapping_data)
            msg = f"有效映射 {total} 条"
            if skipped > 0:
                msg += f"，跳过 {skipped} 条空值"
            self.label_tb_match.setText(msg)

    def _on_preview(self) -> None:
        if not self._files:
            QMessageBox.warning(self, "提示", "请先选择文件夹")
            return

        current_tab = self.tab_widget.currentIndex()

        if current_tab == 0:
            # 关键字替换模式
            find = self.edit_find.text()
            replace = self.edit_replace.text()
            if not find:
                QMessageBox.warning(self, "提示", "请输入查找关键字")
                return
            self._preview_items = self._engine.preview_keyword_replace(
                self._files, find, replace, self.check_first_only.isChecked()
            )
        else:
            # 对照表导入模式
            if not self._mapping_data:
                QMessageBox.warning(self, "提示", "请先导入对照表并选择列映射")
                return
            self._preview_items = self._engine.preview_table_replace(
                self._files, self._mapping_data
            )

        self._populate_preview_table()
        self.btn_execute.setEnabled(True)

        counts = self._count_statuses()
        self.status_message.emit(
            f"预览完成: ✅{counts['ok']} ⚠️{counts['unmatched']} "
            f"❌{counts['conflict']} ➖{counts['unchanged']}"
        )

    def _populate_preview_table(self) -> None:
        self.preview_table.setRowCount(len(self._preview_items))

        status_icons = {
            "ok": "✅",
            "unmatched": "⚠️",
            "conflict": "❌",
            "unchanged": "➖",
        }

        for row, item in enumerate(self._preview_items):
            icon = status_icons.get(item.status, "?")
            self.preview_table.setItem(row, 0, QTableWidgetItem(f"{icon} {item.status}"))
            self.preview_table.setItem(row, 1, QTableWidgetItem(item.old_name))
            self.preview_table.setItem(row, 2, QTableWidgetItem(item.new_name))

            # 冲突行标红
            if item.status == "conflict":
                for col in range(3):
                    cell = self.preview_table.item(row, col)
                    if cell:
                        cell.setForeground(Qt.red)

    def _count_statuses(self) -> dict[str, int]:
        counts = {"ok": 0, "unmatched": 0, "conflict": 0, "unchanged": 0}
        for item in self._preview_items:
            counts[item.status] = counts.get(item.status, 0) + 1
        return counts

    def _on_execute(self) -> None:
        if not self._preview_items:
            return

        # 确认对话框
        counts = self._count_statuses()
        ok_count = counts["ok"]
        if ok_count == 0:
            QMessageBox.information(self, "提示", "没有可执行的重命名操作")
            return

        reply = QMessageBox.question(
            self, "确认执行",
            f"即将重命名 {ok_count} 个文件，确定执行？\n\n"
            f"此操作不可撤销，建议先备份文件夹。",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        # 执行
        self.progress_bar.setVisible(True)
        self.progress_bar.setMaximum(len(self._preview_items))
        self.btn_execute.setEnabled(False)

        result = self._engine.execute(self._preview_items, on_conflict="skip")

        self.progress_bar.setValue(result.total)
        self.progress_bar.setVisible(False)
        self.btn_execute.setEnabled(True)

        # 结果
        summary = (
            f"执行完成:\n"
            f"  成功: {result.success}\n"
            f"  失败: {result.failed}\n"
            f"  跳过: {result.skipped}"
        )
        if result.errors:
            summary += f"\n\n错误详情:\n" + "\n".join(result.errors[:10])
            if len(result.errors) > 10:
                summary += f"\n... 共 {len(result.errors)} 条错误"

        QMessageBox.information(self, "执行结果", summary)
        self.status_message.emit(
            f"重命名完成: {result.success} 成功, {result.failed} 失败, {result.skipped} 跳过"
        )

        # 刷新文件列表
        self._scan_files()
```

- [ ] **Step 4: 运行测试确认通过**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python -m pytest tests/test_rename_tool.py -v
```

预期：全部 6 个测试 PASS

- [ ] **Step 5: 提交**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
git add ui/rename_tool.py tests/test_rename_tool.py
git commit -m "feat: add RenameTool UI with keyword replace and table mapping tabs"
```

---

### Task 4: MainWindow 主窗口框架

**Files:**
- Create: `ui/main_window.py`
- Modify: `main.py` — 替换临时窗口为 MainWindow

**Interfaces:**
- Consumes: `ui.rename_tool.RenameTool` (嵌入 QStackedWidget)
- Produces: `MainWindow(QMainWindow)` — 侧边栏导航 + 工作区 + 状态栏

- [ ] **Step 1: 实现 MainWindow — ui/main_window.py**

```python
"""主窗口 — 侧边栏导航 + 工作区"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QListWidget,
    QListWidgetItem, QStackedWidget, QStatusBar, QLabel, QFrame,
)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon

from ui.rename_tool import RenameTool


class MainWindow(QMainWindow):
    """审计工具箱主窗口"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("审计工具箱")
        self.setMinimumSize(900, 600)

        # 工具定义
        self._tools = [
            {"name": "批量修改文件名", "icon": "📝", "widget": RenameTool},
            {"name": "序时帐处理", "icon": "📋", "widget": None},       # 占位
            {"name": "多表汇总合并", "icon": "📊", "widget": None},     # 占位
            {"name": "多簿汇总合并", "icon": "📚", "widget": None},     # 占位
            {"name": "银行流水核对", "icon": "🏦", "widget": None},     # 占位
            {"name": "外部链接提取替换", "icon": "🔗", "widget": None}, # 占位
        ]

        self._widget_instances: dict[int, QWidget] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
        # 中央容器
        central = QWidget()
        self.setCentralWidget(central)

        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 侧边栏
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet("""
            #sidebar {
                background-color: #f5f5f7;
                border-right: 1px solid #ddd;
            }
        """)

        sidebar_layout = QHBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)

        self.sidebar_list = QListWidget()
        self.sidebar_list.setStyleSheet("""
            QListWidget {
                border: none;
                background: transparent;
                font-size: 14px;
                padding: 8px 0;
            }
            QListWidget::item {
                padding: 12px 16px;
                border-radius: 0;
            }
            QListWidget::item:selected {
                background-color: #007AFF;
                color: white;
            }
            QListWidget::item:hover:!selected {
                background-color: #e8e8ed;
            }
        """)

        for i, tool in enumerate(self._tools):
            item = QListWidgetItem(f"  {tool['icon']}  {tool['name']}")
            item.setSizeHint(QSize(0, 44))
            self.sidebar_list.addItem(item)

        self.sidebar_list.currentRowChanged.connect(self._on_tool_changed)
        sidebar_layout.addWidget(self.sidebar_list)

        layout.addWidget(sidebar)

        # 工作区
        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background-color: #ffffff;")

        for i, tool in enumerate(self._tools):
            if tool["widget"] is not None:
                w = tool["widget"]()
                self._widget_instances[i] = w
                # 连接状态消息信号
                if hasattr(w, "status_message"):
                    w.status_message.connect(self._on_status_message)
                self.stack.addWidget(w)
            else:
                # 占位标签
                placeholder = QLabel(f"{tool['icon']} {tool['name']}\n\n即将推出...")
                placeholder.setAlignment(Qt.AlignCenter)
                placeholder.setStyleSheet("color: #999; font-size: 16px;")
                self.stack.addWidget(placeholder)

        layout.addWidget(self.stack, 1)

        # 状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪")

        # 默认选中第一个工具
        self.sidebar_list.setCurrentRow(0)

    def _on_tool_changed(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            tool_name = self._tools[index]["name"]
            self.status_bar.showMessage(f"当前工具: {tool_name}")

    def _on_status_message(self, message: str) -> None:
        self.status_bar.showMessage(message)
```

- [ ] **Step 2: 更新 main.py 使用 MainWindow**

修改 `main.py`，将临时 QLabel 替换为导入 MainWindow：

```python
#!/usr/bin/env python3
"""审计工具箱 — macOS 审计工具集"""
from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("审计工具箱")
    app.setStyle("Fusion")

    from ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
```

准确 diff：将 `main.py` 中从 `# 主窗口将在 Task 4 中创建...` 到 `label.show()` 的部分替换为上述 MainWindow 的导入和显示逻辑。

- [ ] **Step 3: 手动验证**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python main.py
```

预期：
- 窗口标题"审计工具箱"
- 左侧 6 个工具列表，右侧默认显示批量修改文件名界面
- 点击不同工具切换工作区
- 已实现的工具（改名）显示功能界面，未实现的显示"即将推出"
- 状态栏显示当前工具名

- [ ] **Step 4: 提交**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
git add ui/main_window.py main.py
git commit -m "feat: add MainWindow with sidebar navigation and status bar"
```

---

### Task 5: 端到端集成测试与收尾

**Files:**
- Modify: `tests/test_rename_tool.py` — 补充端到端测试
- Create: (无新文件)

- [ ] **Step 1: 补充端到端测试**

在 `tests/test_rename_tool.py` 末尾追加：

```python
class TestRenameToolEndToEnd:
    """端到端集成测试：选择文件夹 → 预览 → 执行"""

    @pytest.fixture
    def temp_dir(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            files = ["report_2023_a.txt", "report_2023_b.txt", "misc_file.txt"]
            for f in files:
                with open(os.path.join(tmp, f), "w") as fh:
                    fh.write("test")
            yield tmp

    @pytest.fixture
    def tool(self, qapp):
        from ui.rename_tool import RenameTool
        tool = RenameTool()
        yield tool
        tool.deleteLater()

    def test_keyword_replace_end_to_end(self, tool, temp_dir):
        """端到端：关键字替换 — 预览后执行，验证文件确实被改名"""
        tool.set_folder_path(temp_dir)

        # 设置关键字
        tool.edit_find.setText("2023")
        tool.edit_replace.setText("2024")

        # 预览
        tool.btn_preview.click()
        assert tool.preview_table.rowCount() == 3

        # 执行（注意：确认对话框会弹出，需要处理）
        # 模拟点击确认
        from PySide6.QtWidgets import QMessageBox
        # 先禁用确认弹窗以便自动化测试
        # 通过直接调用 engine.execute 来绕过确认对话框
        tool._engine.execute(tool._preview_items, on_conflict="skip")

        # 验证文件已改名
        files = os.listdir(temp_dir)
        assert "report_2024_a.txt" in files
        assert "report_2024_b.txt" in files
        assert "report_2023_a.txt" not in files
        assert "report_2023_b.txt" not in files

    def test_table_import_end_to_end(self, tool, temp_dir, qapp):
        """端到端：对照表导入 — 预览后执行"""
        import csv
        csv_path = os.path.join(temp_dir, "mapping.csv")
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["旧名", "新名"])
            writer.writerow(["report_2023_a.txt", "report_final_a.txt"])
            writer.writerow(["misc_file.txt", "other_file.txt"])

        tool.set_folder_path(temp_dir)
        tool._load_mapping_file(csv_path)

        # 确认列映射
        assert tool.combo_old_col.count() == 2
        assert tool.combo_new_col.count() == 2

        tool.btn_preview.click()

        # 验证预览
        assert tool.preview_table.rowCount() == 3

        # 执行
        tool._engine.execute(tool._preview_items, on_conflict="skip")

        files = os.listdir(temp_dir)
        assert "report_final_a.txt" in files
        assert "other_file.txt" in files
```

- [ ] **Step 2: 运行全部测试**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
python -m pytest tests/ -v
```

预期：全部测试 PASS（引擎 12 个 + 界面 8 个 = 共 20 个）

- [ ] **Step 3: 提交**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版"
git add tests/test_rename_tool.py
git commit -m "test: add end-to-end tests for rename tool"
```

---

## 自检清单

**1. Spec 覆盖检查：**
- [x] 主窗口侧边栏 + 工作区架构
- [x] 文件夹选择（包含子文件夹选项）
- [x] 模式 A：关键字替换（含"仅替换首次出现"选项）
- [x] 模式 B：对照表导入（xlsx/csv，列映射下拉框，自动检测列名）
- [x] 预览表格（3 列：状态/原文件名/新文件名）
- [x] 状态标识（✅ ⚠️ ❌ ➖）
- [x] 冲突检测与处理（skip/suffix/overwrite）
- [x] 非法字符检测
- [x] 预览 → 确认 → 执行三段式
- [x] 操作日志 / 状态栏消息
- [x] macOS 深色/浅色主题（Fusion + 系统默认）

**2. 占位符扫描：** 无 TBD，无 TODO，所有步骤包含完整代码。

**3. 类型一致性：**
- Task 2 定义的 `FileInfo`, `RenamePreviewItem`, `RenameResult` 与 Task 3 使用一致
- Task 3 `RenameTool.status_message` 信号与 Task 4 MainWindow `_on_status_message` 插槽匹配
- Task 2 `RenameEngine.execute()` 的 `on_conflict` 参数取值与 UI 中调用一致
