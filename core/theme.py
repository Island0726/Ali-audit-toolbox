"""主题管理 — 亮色 / 暗色 / 跟随系统

实现思路：
- 使用 QPalette 设置主要前景/背景
- 使用 stylesheet 处理需要精细控制的控件（QListWidget、QComboBox 等）
- 跟随系统：监听 QEvent.ApplicationStateChange 或轮询 QStyleHints.colorScheme()
"""
from __future__ import annotations

import weakref
from enum import Enum

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsDropShadowEffect,
    QGroupBox,
    QTableWidgetItem,
    QWidget,
)


class ThemeMode(Enum):
    LIGHT = "light"
    DARK = "dark"
    AUTO = "auto"


# 卡片视觉参数（规格 5.5 固定值，改动需同步设计文档）
# CARD_SHADOW_BLUR / CARD_SHADOW_OFFSET 供后续卡片工厂（Task 2）用
# QGraphicsDropShadowEffect 实现阴影——QSS 不支持 box-shadow，只能在 Python 层画。
CARD_RADIUS = 10
CARD_SPACING = 16
CARD_SHADOW_BLUR = 14
CARD_SHADOW_OFFSET = (0, 2)


# ── 主题定义（石墨琥珀风格）──
# 命名说明：Sidebar* 是左侧导航栏专用色；Card* 是内容卡片专用色；
# Success*/Warn*/Danger* 是表格状态语义色（亮暗各一套，跟随主题变化）。

LIGHT_PALETTE = {
    # 基础框架
    "Window": "#f6f6f7",          # 内容区底色（浅灰，让白色卡片浮起来）
    "WindowText": "#18181b",
    "Base": "#ffffff",
    "AlternateBase": "#fafafa",   # 表头底色
    "Text": "#18181b",
    "Button": "#ffffff",
    "ButtonText": "#3f3f46",
    "Highlight": "#f59e0b",        # 选中行底 / 焦点边框（琥珀主色）
    "HighlightedText": "#1c1917",  # 琥珀底上的文字必须是近黑，否则看不清
    "ToolTipBase": "#ffffff",
    "ToolTipText": "#18181b",
    "PlaceholderText": "#a1a1aa",
    "Border": "#e4e4e7",
    # 侧边栏（石墨黑，与内容区形成强烈对比）
    "SidebarBg": "#18181b",
    "SidebarText": "#8b8b93",
    "SidebarHoverBg": "#232326",
    "SidebarSelBg": "#2a2a2e",
    "SidebarSelText": "#ffffff",
    # 内容卡片
    "Card": "#ffffff",
    "CardBorder": "#eeeef0",
    "SubtleText": "#71717a",       # 次要说明文字（对白卡片对比度 4.83:1，达 WCAG AA）
    # 状态语义色（表格里的成功/警告/失败标记）
    "SuccessBg": "#e7f6ed", "SuccessFg": "#137333",
    "WarnBg": "#fef3c7", "WarnFg": "#92400e",
    "DangerBg": "#fee2e2", "DangerFg": "#b42318",
}

DARK_PALETTE = {
    "Window": "#0d0d0f",
    "WindowText": "#ededee",
    "Base": "#1a1a1d",
    "AlternateBase": "#232326",
    "Text": "#ededee",
    "Button": "#212124",
    "ButtonText": "#c4c4c9",
    "Highlight": "#f59e0b",
    "HighlightedText": "#1c1917",
    "ToolTipBase": "#232326",
    "ToolTipText": "#ededee",
    "PlaceholderText": "#63636b",
    "Border": "#2e2e33",
    "SidebarBg": "#121214",
    "SidebarText": "#7c7c85",
    "SidebarHoverBg": "#232326",
    "SidebarSelBg": "#2a2a2e",
    "SidebarSelText": "#ffffff",
    "Card": "#1a1a1d",
    "CardBorder": "#2a2a2e",
    "SubtleText": "#8b8b93",
    "SuccessBg": "#12261a", "SuccessFg": "#4ade80",
    "WarnBg": "#2e2209", "WarnFg": "#fbbf24",
    "DangerBg": "#2c1517", "DangerFg": "#f87171",
}


class CardGroupBox(QGroupBox):
    """卡片控件：白底 + 圆角 + 阴影，标题在卡片内左上角。

    之所以做成子类而不是工厂函数，是因为要等调用方把 layout 装好之后
    才能拿到它并清零边距——而调用方是在 make_card() 返回之后才设 layout 的。
    如果在工厂函数里就预装 layout，调用方后续的 QHBoxLayout(card)
    会被 Qt 丢弃（Qt 发现控件已有 layout 就不要新的了），
    后续 addWidget 加的控件全部落进被丢弃的 layout，卡片变成空白。
    """

    def __init__(self, title: str = "", parent: QWidget | None = None):
        super().__init__(title, parent)
        # QSS 靠 objectName="card" 匹配卡片样式（圆角、底色、内边距）
        self.setObjectName("card")

    def showEvent(self, event) -> None:
        # 显示时 layout 已经由调用方装好了，这时清零边距。
        # 注意每次 show 都要清：像 journal_tool 有先隐藏后补设 layout 的卡片，
        # 二次显示时也要保证边距归零（内边距统一交给 QSS 的 padding 控制）。
        lay = self.layout()
        if lay is not None:
            lay.setContentsMargins(0, 0, 0, 0)
        super().showEvent(event)


def make_card(title: str = "") -> CardGroupBox:
    """创建一个「卡片」控件。

    卡片 = 白底 + 圆角 + 阴影，标题在卡片内左上角。
    之所以包一层工厂函数，是因为 Qt 样式表（QSS）不支持 box-shadow，
    阴影只能用 QGraphicsDropShadowEffect 在代码层面实现，
    分散到各个工具文件里写既重复又容易漏，所以统一在这里做。

    **不要在这里装 layout**——调用方会在拿到返回值之后自己设 layout
    （QHBoxLayout(card) 或 setLayout(...) 两种写法都要能用），
    提前装会被 Qt 丢弃。边距的清零改由 CardGroupBox 在 showEvent 里做。
    """
    card = CardGroupBox(title)
    # 登记到主题管理器：用户切换主题时由 _refresh_cards 统一刷新阴影，
    # 否则亮色建的卡片切到暗色后还带着阴影（违反「暗色不加阴影」）。
    theme_manager.register_card(card)

    # 亮色主题加阴影；暗色主题深底上阴影看不见，改由 QSS 的边框表达层次
    if theme_manager.current_effective() == ThemeMode.DARK:
        return card

    shadow = QGraphicsDropShadowEffect(card)
    shadow.setBlurRadius(CARD_SHADOW_BLUR)
    shadow.setOffset(*CARD_SHADOW_OFFSET)
    shadow.setColor(QColor(16, 24, 40, 48))  # 约 19% 透明度，肉眼可见但不脏
    card.setGraphicsEffect(shadow)
    return card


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
    """生成全局样式表，匹配当前主题（石墨琥珀风格）"""
    fg = palette_dict["WindowText"]
    base = palette_dict["Base"]
    btn = palette_dict["Button"]
    btn_text = palette_dict["ButtonText"]
    hl = palette_dict["Highlight"]
    hl_text = palette_dict["HighlightedText"]
    border = palette_dict["Border"]
    card = palette_dict["Card"]
    card_border = palette_dict["CardBorder"]
    subtle = palette_dict["SubtleText"]
    alt = palette_dict["AlternateBase"]
    # 暗色主题的判断用「值」而不是「对象身份」：
    # 传进来的如果只是 DARK_PALETTE 的副本（dict(DARK_PALETTE)），
    # 身份判断会失效，暗色卡片会错误地退回亮色样式（无边框）。
    # 因此比较 Window 底色值（忽略大小写，容忍 #0D0D0F 这类写法）。
    is_dark = palette_dict.get("Window", "").lower() == DARK_PALETTE["Window"].lower()

    # 卡片阴影只在亮色主题用；暗色主题下深底上阴影看不见，改用边框表达层次
    if is_dark:
        card_style = f"""
        QGroupBox#card {{
            background: {card};
            border: 1px solid {card_border};
            border-radius: {CARD_RADIUS}px;
            margin-top: 0px;
            padding: 26px 16px 16px 16px;
        }}"""
    else:
        card_style = f"""
        QGroupBox#card {{
            background: {card};
            border: none;
            border-radius: {CARD_RADIUS}px;
            margin-top: 0px;
            padding: 26px 16px 16px 16px;
        }}"""

    return f"""
        QWidget#root {{
            background: {palette_dict["Window"]};
        }}
        QLabel {{
            color: {fg};
            background: transparent;
        }}

        /* ── 卡片 ── */
        {card_style}
        QGroupBox#card::title {{
            subcontrol-origin: padding;
            subcontrol-position: top left;
            left: 16px;
            top: 8px;
            padding: 0px;
            color: {fg};
            font-weight: 700;
            font-size: 12pt;
        }}

        /* ── 顶部标题区 ── */
        QWidget#header {{
            background: {palette_dict["Window"]};
            border-bottom: 1px solid {border};
        }}
        QLabel#header_title {{
            color: {fg};
            font-size: 15pt;
            font-weight: 700;
        }}
        QLabel#header_desc {{
            color: {subtle};
            font-size: 9pt;
        }}
        QLabel#page_title {{
            color: {fg};
            font-size: 15pt;
            font-weight: 700;
        }}
        QLabel#sidebar_brand {{
            color: #ffffff;
            font-size: 14pt;
            font-weight: 700;
        }}

        /* ── 侧边栏（只作用于 #sidebar_list，卡片内的文件列表不受影响）── */
        QListWidget#sidebar_list {{
            background: {palette_dict["SidebarBg"]};
            border: none;
            outline: none;
            padding: 4px 8px 8px 8px;
        }}
        QListWidget#sidebar_list::item {{
            color: {palette_dict["SidebarText"]};
            background: transparent;
            padding: 9px 12px 9px 15px;
            border-radius: 6px;
            margin: 1px 0;
            border: none;
        }}
        QListWidget#sidebar_list::item:hover:!selected {{
            background: {palette_dict["SidebarHoverBg"]};
            color: #c4c4c9;
        }}
        QListWidget#sidebar_list::item:selected {{
            background: {palette_dict["SidebarSelBg"]};
            color: {palette_dict["SidebarSelText"]};
            font-weight: 600;
            /* 左侧 3px 琥珀竖条：border 画在 item 内部，所以文字要多留 15px 左边距 */
            border-left: 3px solid {hl};
        }}

        /* ── 卡片内的普通列表（保持浅色，与卡片融合）── */
        QListWidget {{
            background: {base};
            border: 1px solid {border};
            border-radius: 6px;
            color: {fg};
        }}
        QListWidget::item {{
            padding: 4px 6px;
        }}

        /* ── 下拉框 ── */
        QComboBox {{
            color: {fg};
            background-color: {base};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 5px 10px;
            min-height: 18px;
        }}
        QComboBox:hover {{ border-color: {hl}; }}
        QComboBox QAbstractItemView {{
            color: {fg};
            background-color: {base};
            border: 1px solid {border};
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}
        QComboBox::drop-down {{ border: none; width: 20px; }}

        /* ── 输入框 ── */
        QLineEdit, QTextEdit, QPlainTextEdit {{
            color: {fg};
            background-color: {base};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 5px 8px;
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}
        QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
            border: 1px solid {hl};
        }}

        /* ── 按钮 ── */
        QPushButton {{
            color: {btn_text};
            background-color: {btn};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 6px 14px;
            font-weight: 600;
            min-height: 18px;
        }}
        QPushButton:hover {{ background-color: {alt}; }}
        QPushButton:disabled {{ color: {subtle}; background-color: {alt}; }}

        /* ── 主操作按钮：实心琥珀 + 近黑字（与警告色靠饱和度区分）── */
        QPushButton#primary {{
            background-color: {hl};
            color: {hl_text};
            border: 1px solid {hl};
            border-radius: 6px;
            padding: 6px 14px;
            font-weight: 700;
            min-height: 18px;
        }}
        QPushButton#primary:hover {{ background-color: #fbbf24; }}
        QPushButton#primary:disabled {{
            background-color: {alt};
            color: {subtle};
            border-color: {border};
        }}

        /* ── 表格（禁止写 item{{background}}，会盖掉 setBackground）── */
        QTableWidget, QTableView {{
            color: {fg};
            background-color: {base};
            border: 1px solid {card_border};
            border-radius: 6px;
            gridline-color: {card_border};
            /* 斑马纹：必须用 alternate-background-color，且取值要区别于普通行底色，
               否则两行同色等于没有斑马纹。alt = AlternateBase（亮色 #fafafa / 暗色 #232326）*/
            alternate-background-color: {alt};
            selection-background-color: {hl};
            selection-color: {hl_text};
        }}
        QHeaderView::section {{
            background-color: {alt};
            color: {palette_dict["ButtonText"]};
            padding: 7px;
            border: none;
            border-bottom: 1px solid {card_border};
            font-weight: 600;
        }}

        /* ── 分组框（非卡片场景，保留基础样式）── */
        QGroupBox {{
            color: {fg};
            border: 1px solid {border};
            border-radius: 8px;
            margin-top: 12px;
            padding-top: 12px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
        }}

        QRadioButton, QCheckBox {{ color: {fg}; }}

        /* ── 页签 ── */
        QTabWidget::pane {{
            border: 1px solid {border};
            border-radius: 8px;
            background: {base};
            top: -1px;
        }}
        QTabBar::tab {{
            background: {alt};
            color: {fg};
            padding: 8px 16px;
            border: none;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
        }}
        QTabBar::tab:selected {{
            background: {base};
            color: {fg};
            font-weight: 600;
        }}

        QProgressBar {{
            color: {fg};
            background-color: {alt};
            border: 1px solid {border};
            border-radius: 6px;
            text-align: center;
        }}
        QProgressBar::chunk {{ background: {hl}; border-radius: 5px; }}

        QStatusBar {{
            color: {palette_dict["ButtonText"]};
            background-color: {alt};
            border-top: 1px solid {border};
        }}
        QSplitter::handle {{ background: {border}; }}
        QScrollArea {{ border: none; }}
    """


# ── 主题应用入口 ──

class ThemeManager:
    """主题管理器 - 单例"""

    def __init__(self):
        self._mode = ThemeMode.AUTO
        self._auto_poll_timer: QTimer | None = None
        self._on_change_callbacks: list = []
        # 已创建卡片的弱引用注册表，主题切换时刷新阴影。
        # 为什么用弱引用：卡片（控件）会随窗口关闭被析构，
        # 如果这里存强引用，析构后注册表里就留下悬空对象，
        # 主题一切换就去碰它 → RuntimeError，而且 theme_manager
        # 是模块级单例，污染是永久的（之后每次 apply() 都抛）。
        self._card_refs: list = []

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

    def off_change(self, callback) -> None:
        """取消主题变化回调订阅

        工具页订阅了主题变化后，必须在销毁时退订，
        否则每次打开工具都会往列表里追加一个死回调，
        列表无限增长（内存泄漏）。
        """
        if callback in self._on_change_callbacks:
            self._on_change_callbacks.remove(callback)

    def register_card(self, card) -> None:
        """登记卡片，主题切换时统一更新阴影

        存弱引用（weakref.ref）而不是控件本身：卡片被销毁后
        注册表里的引用会自动「查无此人」，不会长期攥着已析构的对象。
        """
        self._card_refs.append(weakref.ref(card))

    def _alive_cards(self) -> list:
        """取出仍然有效的卡片，并顺手剔除已销毁的死引用。

        为什么不只用 weakref 判断：PySide6 的弱引用代理在 C++ 对象
        析构后，调用 ref() 本身就会抛 RuntimeError（不是返回 None），
        所以必须先 try/except 再用 shiboken6.isValid() 二次确认——
        isValid 遇到已析构对象不会抛异常，只会返回 False。
        两关都过了才敢碰这个对象。
        """
        alive = []
        dead = []
        for ref in self._card_refs:
            try:
                obj = ref()  # 解出弱引用；C++ 已析构时这里会抛 RuntimeError
            except RuntimeError:
                dead.append(ref)
                continue
            if obj is None or not shiboken6.isValid(obj):
                dead.append(ref)
                continue
            alive.append(obj)
        if dead:
            # 顺手清掉死引用，注册表不会越积越肥
            self._card_refs = [r for r in self._card_refs if r not in dead]
        return alive

    def _refresh_cards(self, mode: ThemeMode) -> None:
        """按新主题刷新所有卡片的阴影（暗色不加阴影，靠边框）

        没有这个刷新通道的话，卡片阴影只由创建瞬间的主题决定：
        亮色建的卡片切到暗色后仍带阴影、暗色建的卡片切到亮色后没有阴影，
        两个方向都违反规格。
        """
        for card in self._alive_cards():
            # 只处理本模块创建的卡片，防止外部塞进来的控件出意外
            if not isinstance(card, CardGroupBox):
                continue
            # 先摘掉旧阴影（setGraphicsEffect(None) 会顺带删除旧 effect）；
            # Qt 运行时完全支持传 None，只是 PySide6 的类型存根没标 None，
            # 所以这里要显式忽略类型检查
            card.setGraphicsEffect(None)  # type: ignore[arg-type]
            if mode == ThemeMode.DARK:
                continue
            shadow = QGraphicsDropShadowEffect(card)
            shadow.setBlurRadius(CARD_SHADOW_BLUR)
            shadow.setOffset(*CARD_SHADOW_OFFSET)
            shadow.setColor(QColor(16, 24, 40, 48))
            card.setGraphicsEffect(shadow)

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

        # 主题一变就刷新所有卡片的阴影（要在通知回调之前完成，
        # 这样回调里拿到的卡片已经是新主题的样子）
        self._refresh_cards(mode)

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


# 主操作按钮样式（实心琥珀 + 近黑字）。
# 注意：QSS 里的 QPushButton#primary 规则已经能覆盖大部分场景，
# 这个常量保留给不方便设 objectName 的地方，属于兜底。
PRIMARY_BUTTON_STYLE = """
    QPushButton {
        background-color: #f59e0b;
        color: #1c1917;
        font-weight: bold;
        border: none;
        border-radius: 6px;
    }
    QPushButton:disabled {
        background-color: #ccc;
        color: #888;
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
    """次要文字颜色（亮→#71717a，暗→#8b8b93）

    之前各工具文件里到处写死 "color: gray;" / "#888"，
    在暗色主题下会变成深灰卡在深色卡片上，几乎看不见。
    统一走这个函数，主题切换后颜色自动跟着变。
    """
    palette = DARK_PALETTE if theme_manager.current_effective() == ThemeMode.DARK else LIGHT_PALETTE
    return QColor(palette["SubtleText"])


def get_state_colors() -> dict[str, tuple[str, str]]:
    """返回表格状态语义色：{"success": (底色, 字色), "warn": ..., "danger": ...}

    这三个是审计业务语义色（成功/警告/失败），与界面风格无关，
    但亮暗两套主题要用各自的版本，否则暗色下会看不清。
    """
    palette = DARK_PALETTE if theme_manager.current_effective() == ThemeMode.DARK else LIGHT_PALETTE
    return {
        "success": (palette["SuccessBg"], palette["SuccessFg"]),
        "warn": (palette["WarnBg"], palette["WarnFg"]),
        "danger": (palette["DangerBg"], palette["DangerFg"]),
    }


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

    # 前景色不写死：交给 QSS 的 QTableWidget { color: ... } 统一接管，
    # 这样切换亮/暗主题时文字颜色自动跟随，不会出现黑底黑字。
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
            item.setToolTip(text)
            table.setItem(r, c, item)

    table.resizeColumnsToContents()
    for c in range(len(cols)):
        if table.columnWidth(c) > 250:
            table.setColumnWidth(c, 250)
