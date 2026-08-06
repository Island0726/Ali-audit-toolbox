"""主题管理测试"""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from core.theme import (
    ThemeMode, theme_manager, apply_palette,
    LIGHT_PALETTE, DARK_PALETTE, get_stylesheet,
)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    return app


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
        ss = get_stylesheet(DARK_PALETTE)
        assert "#1e1e1e" in ss or "#2a2a2a" in ss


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
        from PySide6.QtGui import QColor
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