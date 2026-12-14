"""主题管理测试"""
from __future__ import annotations

from core.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemeMode,
    apply_palette,
    get_stylesheet,
    theme_manager,
)


class TestThemePalettes:
    def test_light_palette_has_required_colors(self):
        for key in ["Window", "WindowText", "Base", "Text", "Button",
                     "ButtonText", "Highlight", "HighlightedText"]:
            assert key in LIGHT_PALETTE
            assert LIGHT_PALETTE[key].startswith("#")

    def test_dark_palette_has_required_colors(self):
        for key in ["Window", "WindowText", "Base", "Text", "Button",
                     "ButtonText", "Highlight", "HighlightedText"]:
            assert key in DARK_PALETTE

    def test_apply_palette_doesnt_crash(self, qapp):
        apply_palette(DARK_PALETTE)
        apply_palette(LIGHT_PALETTE)


class TestStylesheet:
    def test_stylesheet_contains_key_widgets(self):
        ss = get_stylesheet(LIGHT_PALETTE)
        for selector in ["QListWidget", "QComboBox", "QPushButton",
                         "QLineEdit", "QTableWidget", "QGroupBox"]:
            assert selector in ss, f"Missing stylesheet for {selector}"

    def test_stylesheet_dark_uses_dark_colors(self):
        """暗色样式表必须包含暗色侧边栏底色与暗色卡片底色"""
        ss = get_stylesheet(DARK_PALETTE)
        assert DARK_PALETTE["SidebarBg"] in ss
        assert DARK_PALETTE["Card"] in ss

    def test_stylesheet_dark_uses_new_dark_palette(self):
        """新暗色色板必须包含侧边栏底色（推翻旧断言 #1e1e1e/#2a2a2a）"""
        ss = get_stylesheet(DARK_PALETTE)
        assert DARK_PALETTE["SidebarBg"] in ss

    def test_stylesheet_never_sets_item_background(self):
        """QSS 绝不能写 item{background}，否则会盖掉 setBackground 的状态标记"""
        ss = get_stylesheet(LIGHT_PALETTE)
        assert "QTableWidget::item {" not in ss.replace(" ", "")
        assert "QTableWidget::item{" not in ss.replace(" ", "")

    def test_palettes_have_new_design_tokens(self):
        """新设计令牌必须齐备"""
        for palette in (LIGHT_PALETTE, DARK_PALETTE):
            for key in ["Card", "CardBorder", "SubtleText", "SuccessBg",
                        "SuccessFg", "WarnBg", "WarnFg", "DangerBg", "DangerFg",
                        "SidebarBg", "SidebarText", "SidebarSelBg",
                        "SidebarSelText", "SidebarHoverBg"]:
                assert key in palette, f"缺少设计令牌 {key}"
                assert palette[key].startswith("#")

    def test_light_and_dark_palettes_differ(self):
        """两套主题的侧边栏底色必须不同"""
        assert LIGHT_PALETTE["SidebarBg"] != DARK_PALETTE["SidebarBg"]
        assert LIGHT_PALETTE["Card"] != DARK_PALETTE["Card"]


class TestThemeManager:
    def test_apply_light(self, qapp):
        theme_manager.apply(ThemeMode.LIGHT)
        assert theme_manager.current_effective() == ThemeMode.LIGHT

    def test_apply_dark(self, qapp):
        theme_manager.apply(ThemeMode.DARK)
        assert theme_manager.current_effective() == ThemeMode.DARK

    def test_apply_auto(self, qapp):
        theme_manager.apply(ThemeMode.AUTO)
        assert theme_manager.current_effective() in (ThemeMode.LIGHT, ThemeMode.DARK)

    def test_callback_fires_on_change(self, qapp):
        received = []
        theme_manager.on_change(lambda m: received.append(m))
        theme_manager.apply(ThemeMode.LIGHT)
        theme_manager.apply(ThemeMode.DARK)
        assert ThemeMode.DARK in received

    def test_detect_system_returns_valid_mode(self, qapp):
        mode = theme_manager._detect_system()
        assert mode in (ThemeMode.LIGHT, ThemeMode.DARK)

    def test_text_color_adapts_to_theme(self, qapp):
        from core.theme import get_text_color

        theme_manager.apply(ThemeMode.LIGHT)
        light = get_text_color()
        theme_manager.apply(ThemeMode.DARK)
        dark = get_text_color()
        assert light != dark
        # 亮色应该偏暗，暗色应该偏亮
        assert light.lightness() < dark.lightness()

    def test_warning_bg_adapts(self, qapp):
        from core.theme import get_warning_bg_color
        theme_manager.apply(ThemeMode.LIGHT)
        light = get_warning_bg_color()
        theme_manager.apply(ThemeMode.DARK)
        dark = get_warning_bg_color()
        assert light != dark
