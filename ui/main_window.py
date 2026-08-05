"""主窗口 — 侧边栏导航 + 工作区"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QListWidget,
    QListWidgetItem, QStackedWidget, QStatusBar, QLabel, QFrame,
)
from PySide6.QtCore import Qt, QSize

from ui.rename_tool import RenameTool
from ui.link_tool import LinkTool
from ui.journal_tool import JournalTool
from ui.bankflow_tool import BankflowTool


class MainWindow(QMainWindow):
    """审计工具箱主窗口"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("审计工具箱")
        self.setMinimumSize(900, 600)

        self._tools = [
            {"name": "批量修改文件名", "icon": "📝", "widget": RenameTool},
            {"name": "序时帐处理", "icon": "📋", "widget": JournalTool},
            {"name": "多表汇总合并", "icon": "📊", "widget": None},
            {"name": "多簿汇总合并", "icon": "📚", "widget": None},
            {"name": "银行流水核对", "icon": "🏦", "widget": BankflowTool},
            {"name": "外部链接提取替换", "icon": "🔗", "widget": LinkTool},
        ]

        self._widget_instances: dict[int, QWidget] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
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
                color: #1d1d1f;
            }
            QListWidget::item:selected {
                background-color: #007AFF;
                color: white;
            }
            QListWidget::item:hover:!selected {
                background-color: #e8e8ed;
                color: #1d1d1f;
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
                if hasattr(w, "status_message"):
                    w.status_message.connect(self._on_status_message)
                self.stack.addWidget(w)
            else:
                placeholder = QLabel(f"{tool['icon']} {tool['name']}\n\n即将推出...")
                placeholder.setAlignment(Qt.AlignCenter)
                placeholder.setStyleSheet("color: #999; font-size: 16px;")
                self.stack.addWidget(placeholder)

        layout.addWidget(self.stack, 1)

        # 状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪")

        self.sidebar_list.setCurrentRow(0)

    def _on_tool_changed(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            tool_name = self._tools[index]["name"]
            self.status_bar.showMessage(f"当前工具: {tool_name}")

    def _on_status_message(self, message: str) -> None:
        self.status_bar.showMessage(message)
