"""主题管理 — 亮色 / 暗色 / 跟随系统

实现思路：
- 使用 QPalette 设置主要前景/背景
- 使用 stylesheet 处理需要精细控制的控件（QListWidget、QComboBox 等）
- 跟随系统：监听 QEvent.ApplicationStateChange 或轮询 QStyleHints.colorScheme()
"""
from __future__ import annotations

from enum import Enum

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QTableWidgetItem


class ThemeMode(Enum):
    LIGHT = "light"
    DARK = "dark"
    AUTO = "auto"


# ── 主题定义 ──

LIGHT_PALETTE = {
    "Window": "#ffffff",
    "WindowText": "#000000",
    "Base": "#ffffff",
    "AlternateBase": "#f5f5f7",
    "Text": "#000000",
    "Button": "#f5f5f7",
    "ButtonText": "#1d1d1f",
    "Highlight": "#2d6a4f",
    "HighlightedText": "#ffffff",
    "ToolTipBase": "#fff8dc",
    "ToolTipText": "#1d1d1f",
    "PlaceholderText": "#999",
    "Border": "#ddd",
}

DARK_PALETTE = {
    "Window": "#1e1e1e",
    "WindowText": "#e6e6e6",
    "Base": "#2a2a2a",
    "AlternateBase": "#333333",
    "Text": "#e6e6e6",
    "Button": "#3a3a3a",
    "ButtonText": "#e6e6e6",
    "Highlight": "#40916c",
    "HighlightedText": "#ffffff",
    "ToolTipBase": "#3a3a3a",
    "ToolTipText": "#e6e6e6",
    "PlaceholderText": "#888",
    "Border": "#555",
}


def apply_palette(palette_dict: dict[str, str]) -> None:
    """根据主题色字典设置应用调色板"""
    app = QApplication.instance()
    if not app:
        return
    pal = QPalette()
    color_map = {
        "Window": QPalette.Window,
        "WindowText": QPalette.WindowText,
        "Base": QPalette.Base,
        "AlternateBase": QPalette.AlternateBase,
        "Text": QPalette.Text,
        "Button": QPalette.Button,
        "ButtonText": QPalette.ButtonText,
        "Highlight": QPalette.Highlight,
        "HighlightedText": QPalette.HighlightedText,
        "ToolTipBase": QPalette.ToolTipBase,
        "ToolTipText": QPalette.ToolTipText,
        "PlaceholderText": QPalette.PlaceholderText,
    }
    for name, role in color_map.items():
        if name in palette_dict:
            pal.setColor(role, QColor(palette_dict[name]))
    app.setPalette(pal)


def get_stylesheet(palette_dict: dict[str, str], combo_dark: bool = False) -> str:
    """生成全局样式表，匹配当前主题"""
    fg = palette_dict["WindowText"]
    base = palette_dict["Base"]
    btn = palette_dict["Button"]
    btn_text = palette_dict["ButtonText"]
    hl = palette_dict["Highlight"]
    hl_text = palette_dict["HighlightedText"]
    border = palette_dict["Border"]

    return f"""
        QListWidget {{
            border: 1px solid {border};
            background: {base};
            color: {fg};
        }}
        QListWidget::item {{
            padding: 12px 16px;
            border-radius: 0;
        }}
        QListWidget::item:selected {{
            background-color: {hl};
            color: {hl_text};
        }}
        QListWidget::item:hover:!selected {{
            background-color: {palette_dict["AlternateBase"]};
            color: {fg};
        }}

        QComboBox {{
            color: {fg};
            background-color: {base};
            border: 1px solid {border};
            border-radius: 4px;
            padding: 4px 8px;
        }}
        QComboBox QAbstractItemView {{
            color: {fg};
            background-color: {base};
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}
        QComboBox::drop-down {{
            border: none;
        }}

        QLineEdit, QTextEdit, QPlainTextEdit {{
            color: {fg};
            background-color: {base};
            border: 1px solid {border};
            border-radius: 4px;
            padding: 4px;
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}

        QTableWidget, QTableView {{
            color: {fg};
            background-color: {base};
            gridline-color: {border};
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}

        QHeaderView::section {{
            background-color: {palette_dict["AlternateBase"]};
            color: {fg};
            padding: 6px;
            border: 1px solid {border};
        }}

        QGroupBox {{
            color: {fg};
            border: 1px solid {border};
            border-radius: 4px;
            margin-top: 12px;
            padding-top: 12px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
        }}

        QPushButton {{
            color: {btn_text};
            background-color: {btn};
            border: 1px solid {border};
            border-radius: 4px;
            padding: 6px 16px;
        }}
        QPushButton:hover {{
            background-color: {hl};
            color: {hl_text};
        }}
        QPushButton:pressed {{
            background-color: {hl};
            opacity: 0.8;
        }}

        QLabel {{
            color: {fg};
        }}

        QRadioButton, QCheckBox {{
            color: {fg};
        }}

        QTabWidget::pane {{
            border: 1px solid {border};
            background: {base};
        }}
        QTabBar::tab {{
            background: {palette_dict["AlternateBase"]};
            color: {fg};
            padding: 8px 16px;
            border: 1px solid {border};
        }}
        QTabBar::tab:selected {{
            background: {base};
            border-bottom: 2px solid {hl};
        }}

        QProgressBar {{
            color: {fg};
            background: {palette_dict["AlternateBase"]};
            border: 1px solid {border};
            border-radius: 4px;
            text-align: center;
        }}
        QProgressBar::chunk {{
            background: {hl};
            border-radius: 3px;
        }}

        QStatusBar {{
            color: {fg};
            background: {palette_dict["AlternateBase"]};
            border-top: 1px solid {border};
        }}

        QSplitter::handle {{
            background: {border};
        }}
    """


# ── 主题应用入口 ──

class ThemeManager:
    """主题管理器 - 单例"""

    def __init__(self):
        self._mode = ThemeMode.AUTO
        self._auto_poll_timer: QTimer | None = None
        self._on_change_callbacks: list = []

    def apply(self, mode: ThemeMode) -> None:
        """应用指定主题"""
        self._mode = mode

        if mode == ThemeMode.AUTO:
            self._start_auto_polling()
            effective = self._detect_system()
        else:
            self._stop_auto_polling()
            effective = mode

        self._apply_effective(effective)

    def current_mode(self) -> ThemeMode:
        return self._mode

    def current_effective(self) -> ThemeMode:
        if self._mode == ThemeMode.AUTO:
            return self._detect_system()
        return self._mode

    def on_change(self, callback) -> None:
        """主题变化回调"""
        self._on_change_callbacks.append(callback)

    def _detect_system(self) -> ThemeMode:
        """检测系统主题（macOS / Windows / Linux）"""
        try:

            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return ThemeMode.DARK
            return ThemeMode.LIGHT
        except Exception:
            return ThemeMode.LIGHT

    def _apply_effective(self, mode: ThemeMode) -> None:
        palette = LIGHT_PALETTE if mode == ThemeMode.LIGHT else DARK_PALETTE
        apply_palette(palette)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(palette))

        # 通知所有回调（让 main_window 更新 sidebar 等）
        for cb in self._on_change_callbacks:
            try:
                cb(mode)
            except Exception:
                pass

    def _start_auto_polling(self) -> None:
        """跟随系统：轮询检测系统主题变化"""
        if self._auto_poll_timer is None:
            self._auto_poll_timer = QTimer()
            self._auto_poll_timer.setInterval(2000)
            self._auto_poll_timer.timeout.connect(self._check_system_change)
            self._auto_poll_timer.start()
        self._last_system = self._detect_system()

    def _stop_auto_polling(self) -> None:
        if self._auto_poll_timer:
            self._auto_poll_timer.stop()
            self._auto_poll_timer = None

    def _check_system_change(self) -> None:
        current = self._detect_system()
        if current != self._last_system:
            self._last_system = current
            self._apply_effective(current)


PRIMARY_BUTTON_STYLE = """
    QPushButton:enabled {
        background-color: #2d6a4f; color: white; font-weight: bold;
        border-radius: 6px;
    }
    QPushButton:disabled {
        background-color: #ccc; color: #888;
        border-radius: 6px;
    }
"""

# 全局单例
theme_manager = ThemeManager()


def get_text_color() -> QColor:
    """返回当前主题下的主文字颜色（亮→纯黑，暗→浅白）"""
    if theme_manager.current_effective() == ThemeMode.DARK:
        return QColor("#e6e6e6")
    return QColor("#000000")


def get_subtle_color() -> QColor:
    """次要文字颜色（亮→灰色，暗→浅灰）"""
    if theme_manager.current_effective() == ThemeMode.DARK:
        return QColor("#999999")
    return QColor("#666666")


def get_warning_bg_color() -> QColor:
    """警告背景色（如未匹配行）"""
    if theme_manager.current_effective() == ThemeMode.DARK:
        return QColor("#5a3a1e")  # 深棕
    return QColor("#fff5e6")  # 浅橙


def enable_table_copy(table):
    """让只读预览表格支持快捷键和右键复制。"""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QMenu

    def selection_text(include_header: bool = False) -> str:
        items = table.selectedItems()
        if not items:
            return ""
        rows = sorted({item.row() for item in items})
        columns = sorted({item.column() for item in items})
        cells = {(item.row(), item.column()): item.text() for item in items}
        lines = []
        if include_header:
            lines.append("\t".join(
                table.horizontalHeaderItem(column).text()
                if table.horizontalHeaderItem(column) else ""
                for column in columns
            ))
        for row in rows:
            lines.append("\t".join(cells.get((row, column), "") for column in columns))
        return "\n".join(lines)

    def copy_selection(include_header: bool = False) -> None:
        text = selection_text(include_header)
        if text:
            QApplication.clipboard().setText(text)

    class CopyFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.KeyPress and event.matches(QKeySequence.Copy):
                copy_selection()
                return True
            return False

    if getattr(table, "_copy_filter_installed", False):
        return
    table._copy_filter_installed = True
    table.installEventFilter(CopyFilter(table))
    table.setContextMenuPolicy(Qt.CustomContextMenu)

    def show_copy_menu(pos):
        if not table.selectedItems():
            return
        menu = QMenu(table)
        copy_action = menu.addAction("复制")
        header_action = menu.addAction("复制（含表头）")
        action = menu.exec(table.viewport().mapToGlobal(pos))
        if action is copy_action:
            copy_selection()
        elif action is header_action:
            copy_selection(include_header=True)

    table.customContextMenuRequested.connect(show_copy_menu)


def populate_table(table, df, max_rows: int = 50, amount_col: str = ""):
    """填充 QTableWidget 预览表格（公共函数）

    Args:
        table: QTableWidget 实例
        df: 要显示的 DataFrame
        max_rows: 最多显示行数
        amount_col: 金额列名（自动格式化为千分位）
    """
    import pandas as pd
    df_show = df.head(max_rows)
    cols = list(df_show.columns)
    table.setColumnCount(len(cols))
    table.setHorizontalHeaderLabels(cols)
    table.setRowCount(len(df_show))

    dark = theme_manager.current_effective() == ThemeMode.DARK
    for r in range(len(df_show)):
        for c, col in enumerate(cols):
            val = df_show.iloc[r, c]
            if pd.isna(val):
                text = ""
            elif amount_col and col == amount_col:
                try:
                    text = f"{float(val):,.2f}"
                except (ValueError, TypeError):
                    text = str(val)
            else:
                text = str(val)
            item = QTableWidgetItem(text)
            item.setForeground(QColor(0, 0, 0) if not dark else QColor("#f0f0f0"))
            item.setToolTip(text)
            table.setItem(r, c, item)

    table.resizeColumnsToContents()
    for c in range(len(cols)):
        if table.columnWidth(c) > 250:
            table.setColumnWidth(c, 250)
