"""主窗口 — 侧边栏导航 + 工作区 + 主题切换 + 拖放接收"""
from __future__ import annotations

import os
from typing import TypedDict

from PySide6.QtCore import QObject, QSize, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core.theme import ThemeMode, theme_manager
from ui.ali_journal_tool import AliCounterpartTool
from ui.bankflow_tool import BankflowTool
from ui.journal_tool import JournalTool
from ui.link_tool import LinkTool
from ui.rename_tool import RenameTool
from ui.sample_tool import SampleTool
from ui.tbd_merge_tool import TBDMergeTool
from ui.tbd_tool import TBDTool


class _ToolDef(TypedDict):
    name: str
    icon: str
    widget: type[QWidget] | None

# 各工具支持的拖放文件类型
TOOL_FILE_FILTERS = {
    "RenameTool": (".pdf", ".docx", ".txt", ".xlsx", ".jpg", ".png", ""),
    "LinkTool": (".xlsx", ".xlsm", ".xltx", ".xltm", ""),
    "JournalTool": (".xlsx", ".xls", ".xlsm", ".csv", ""),
    "BankflowTool": (".xlsx", ".xls", ".xlsm", ".csv", ""),
}


class MainWindow(QMainWindow):
    """审计工具箱主窗口"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("心动tool")
        self.setMinimumSize(900, 600)

        self.setAcceptDrops(True)   # 主窗口接收拖放

        self._tools: list[_ToolDef] = [
            {"name": "批量修改文件名", "icon": "📝", "widget": RenameTool},
            {"name": "序时帐处理", "icon": "📋", "widget": JournalTool},
            {"name": "阿里TBD打标", "icon": "🏷️", "widget": TBDTool},
            {"name": "阿里TBD对方科目", "icon": "🔀", "widget": AliCounterpartTool},
            {"name": "阿里TBD合并汇总", "icon": "🧩", "widget": TBDMergeTool},
            {"name": "凭证抽查", "icon": "🎯", "widget": SampleTool},
            {"name": "多表汇总合并", "icon": "📊", "widget": None},
            {"name": "银行流水核对", "icon": "🏦", "widget": BankflowTool},
            {"name": "外部链接提取替换", "icon": "🔗", "widget": LinkTool},
        ]

        self._widget_instances: dict[int, QWidget] = {}
        self._setup_ui()

        # 主题
        self._theme_toolbar: QToolBar | None = None
        self._theme_combo: QComboBox | None = None
        self._setup_theme_toolbar()
        assert self._theme_combo is not None
        theme_manager.on_change(self._on_theme_changed)
        theme_manager.apply(ThemeMode.AUTO)

    # ── UI 构建 ──

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 侧边栏
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(200)
        sidebar.setAttribute(Qt.WA_StyledBackground, True)

        sidebar_layout = QHBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)

        self.sidebar_list = QListWidget()
        self.sidebar_list.setObjectName("sidebar_list")
        self.sidebar_list.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

        for _i, tool in enumerate(self._tools):
            item = QListWidgetItem(f"  {tool['icon']}  {tool['name']}")
            item.setSizeHint(QSize(0, 44))
            self.sidebar_list.addItem(item)

        self.sidebar_list.currentRowChanged.connect(self._on_tool_changed)
        sidebar_layout.addWidget(self.sidebar_list)

        layout.addWidget(sidebar)

        # 工作区
        self.stack = QStackedWidget()
        self.stack.setObjectName("workspace")

        for i, tool in enumerate(self._tools):
            if tool["widget"] is not None:
                w = tool["widget"]()
                self._widget_instances[i] = w
                if hasattr(w, "status_message"):
                    w.status_message.connect(self._on_status_message)
                self.stack.addWidget(w)
            else:
                placeholder = QLabel(f"{tool['icon']} {tool['name']}\n\n即将推出...")
                placeholder.setAlignment(Qt.AlignCenter)
                placeholder.setObjectName("placeholder")
                self.stack.addWidget(placeholder)

        # 用滚动区域包裹，内容多时自动出滚动条
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.stack)
        scroll.setFrameShape(QFrame.NoFrame)

        layout.addWidget(scroll, 1)
        outer.addLayout(layout)

        # 状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪")

        self.sidebar_list.setCurrentRow(0)

    def _setup_theme_toolbar(self) -> None:
        """在标题栏下添加主题切换下拉框"""
        tb = QToolBar("主题")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(16, 16))

        # 添加一个 spacer 让组合框靠右
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)

        tb.addWidget(QLabel(" 主题: "))
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("☀️ 亮色", ThemeMode.LIGHT)
        self._theme_combo.addItem("🌙 暗色", ThemeMode.DARK)
        self._theme_combo.addItem("🖥️ 跟随系统", ThemeMode.AUTO)
        self._theme_combo.setCurrentIndex(2)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        tb.addWidget(self._theme_combo)
        self.addToolBar(Qt.TopToolBarArea, tb)
        self._theme_toolbar = tb

    # ── 主题切换 ──

    def _on_theme_combo_changed(self, _idx: int) -> None:
        combo = self._theme_combo
        assert combo is not None
        mode = combo.currentData()
        theme_manager.apply(mode)
        self._apply_sidebar_style(theme_manager.current_effective())

    def _on_theme_changed(self, mode: ThemeMode) -> None:
        self._apply_sidebar_style(mode)

    def _apply_sidebar_style(self, mode: ThemeMode) -> None:
        """侧边栏背景色单独控制（不依赖全局 stylesheet）"""
        sidebar = self.sidebar_list.parentWidget()
        stack_parent = self.stack.parentWidget()
        if sidebar is None or stack_parent is None:
            return
        if mode == ThemeMode.DARK:
            sidebar.setStyleSheet("""
                QFrame#sidebar {
                    background-color: #2a2a2a;
                    border-right: 1px solid #555;
                }
                QLabel { color: #e6e6e6; }
            """)
            self.stack.setStyleSheet("background-color: #1e1e1e;")
            stack_parent.setStyleSheet("QScrollArea { border: none; }")
        else:
            sidebar.setStyleSheet("""
                QFrame#sidebar {
                    background-color: #f5f5f7;
                    border-right: 1px solid #ddd;
                }
                QLabel { color: #1d1d1f; }
            """)
            self.stack.setStyleSheet("background-color: #ffffff;")

    # ── 拖放接收 ──

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if not path:
                continue
            self._dispatch_file_to_active_tool(path)
            event.acceptProposedAction()
            return
        event.ignore()

    def _dispatch_file_to_active_tool(self, path: str) -> None:
        """把拖入的文件分发给当前激活的工具"""
        idx = self.sidebar_list.currentRow()
        w = self._widget_instances.get(idx)
        if not w:
            self.status_bar.showMessage("当前工具不支持文件拖放")
            return
        # 工具需要有 set_path_from_drop 或 handle_dropped_file 接口
        if hasattr(w, "handle_dropped_file"):
            try:
                w.handle_dropped_file(path)
                self.status_bar.showMessage(f"已加载文件: {os.path.basename(path) if hasattr(os, 'path') else path}")
            except Exception as e:
                self.status_bar.showMessage(f"处理失败: {e}")
        else:
            self.status_bar.showMessage(
                f"当前工具（{self._tools[idx]['name']}）暂不支持拖放加载"
            )

    # ── 工具切换 ──

    def _on_tool_changed(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            tool_name = self._tools[index]["name"]
            self.status_bar.showMessage(f"当前工具: {tool_name}")

    def _on_status_message(self, message: str) -> None:
        self.status_bar.showMessage(message)


# ── 全局禁用 QComboBox 滚轮响应 ──

def install_no_wheel_combos(app):
    # 使用事件过滤器方案（兼容所有已创建的 QComboBox）
    class Filter(QObject):
        def eventFilter(self, obj, event):
            if isinstance(obj, QComboBox) and event.type() == 31:
                if not obj.view().isVisible():
                    return True
            return False
    app.installEventFilter(Filter())
