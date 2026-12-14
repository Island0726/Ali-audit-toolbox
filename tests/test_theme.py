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
        """暗色样式表的卡片与侧边栏规则内部必须用暗色值

        不能只断言「色值字符串出现在 QSS 里」——那太弱，同一个色值可能来自任何一条规则。
        这里要抓出具体的规则块，断言块内含正确的颜色。
        """
        import re

        ss = get_stylesheet(DARK_PALETTE)
        card_block = re.search(r"QGroupBox#card\s*\{[^}]*\}", ss, re.S)
        assert card_block is not None, "找不到卡片规则块"
        assert f"background: {DARK_PALETTE['Card']}" in card_block.group(0), \
            "暗色卡片的 background 不是暗色卡片底色"
        # 暗色主题用边框代替阴影（深底上阴影看不见）
        assert f"border: 1px solid {DARK_PALETTE['CardBorder']}" in card_block.group(0), \
            "暗色卡片应用 1px 边框代替阴影"

        side_block = re.search(r"QListWidget#sidebar_list\s*\{[^}]*\}", ss, re.S)
        assert side_block is not None, "找不到侧边栏规则块"
        assert f"background: {DARK_PALETTE['SidebarBg']}" in side_block.group(0), \
            "暗色侧边栏的 background 不是暗色侧边栏底色"

    def test_stylesheet_light_card_uses_border_none(self):
        """亮色主题卡片不画边框（靠阴影表达层次）"""
        import re

        ss = get_stylesheet(LIGHT_PALETTE)
        card_block = re.search(r"QGroupBox#card\s*\{[^}]*\}", ss, re.S)
        assert card_block is not None, "找不到卡片规则块"
        assert "border: none" in card_block.group(0), "亮色卡片应不画边框"
        assert f"background: {LIGHT_PALETTE['Card']}" in card_block.group(0)

    def test_dark_card_border_survives_palette_copy(self):
        """传 DARK_PALETTE 的副本也必须按暗色渲染（暗色判断按值不按身份）

        防回归点：如果 is_dark 用「对象身份」（is DARK_PALETTE）判断，
        传 dict(DARK_PALETTE) 副本时判断失效，暗色卡片会错误地
        退化成亮色样式（丢边框）。审查曾发现过这个 bug。
        """
        import re

        ss = get_stylesheet(dict(DARK_PALETTE))  # 故意传副本，模拟调用方复制色板的场景
        card_block = re.search(r"QGroupBox#card\s*\{[^}]*\}", ss, re.S)
        assert card_block is not None, "找不到卡片规则块"
        assert f"border: 1px solid {DARK_PALETTE['CardBorder']}" in card_block.group(0), (
            "副本传入时暗色卡片丢了边框：is_dark 被写成了对象身份判断"
        )

    def test_stylesheet_never_sets_item_background(self):
        """QSS 绝不能给 item 规则设 background，否则会盖掉 setBackground 的状态标记

        不只禁 QTableWidget::item{background}——QTableWidget::item:selected、
        QTableWidget::item:hover、QTableView::item 这几种写法同样会覆盖
        setBackground 设的底色，所以要用正则把整个 item 伪状态族都堵上。
        """
        import re

        for palette in (LIGHT_PALETTE, DARK_PALETTE):
            ss = get_stylesheet(palette)
            offender = re.search(
                r"QTable(?:View|Widget)::item[^{]*\{[^}]*background", ss, re.S
            )
            assert offender is None, (
                f"QSS 里有 item 背景规则，会盖掉 setBackground: {offender.group(0) if offender else ''}"
            )

    def test_stylesheet_zebra_stripes_actually_visible(self, qapp):
        """斑马纹必须真的可见：相邻两行渲染出的底色像素必须不同

        防回归点：如果 alternate-background-color 误写成普通行底色 base，
        两行渲染颜色一样，斑马纹静默失效（审查曾发现过这个 bug）。
        这里直接渲染真实像素验证，改坏了必失败。
        """
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

        # 造一个 4 行 2 列的小表格，并打开斑马纹开关（6 个工具页都开了它）
        table = QTableWidget(4, 2)
        for r in range(4):
            for c in range(2):
                table.setItem(r, c, QTableWidgetItem("数据"))
        table.setAlternatingRowColors(True)
        table.setStyleSheet(get_stylesheet(LIGHT_PALETTE))
        table.resize(300, 200)
        table.show()
        qapp.processEvents()  # 让样式表和布局真正生效后再渲染

        # 只截 viewport（不含表头），这样坐标系与 visualRect 一致。
        # 注意 Retina 屏下 grab() 得到的是物理分辨率图像，
        # visualRect 返回的逻辑坐标必须乘 devicePixelRatio 才能对上。
        dpr = table.devicePixelRatioF()
        image = table.viewport().grab().toImage()

        def sample_cell_bg(row: int):
            """取指定行单元格底色像素

            取右下角内缩点：避开居左的文字和贴行边界的网格线，
            保证取到的是纯底色而不是文字/网格线颜色。
            """
            rect = table.visualRect(table.model().index(row, 0))
            x = int((rect.right() - 4) * dpr)
            y = int((rect.bottom() - 4) * dpr)
            return image.pixelColor(x, y)

        # 偶数行（第 0 行）用普通底色，奇数行（第 1 行）用斑马纹底色
        c_even = sample_cell_bg(0)
        c_odd = sample_cell_bg(1)
        table.close()
        assert c_even != c_odd, (
            f"偶数行({c_even.name()})与奇数行({c_odd.name()})渲染同色，斑马纹已失效"
        )
        # 顺带锁定颜色值：偶数行应为普通行白底，奇数行应为 AlternateBase 浅灰
        assert c_even.name().lower() == LIGHT_PALETTE["Base"].lower(), (
            f"偶数行底色 {c_even.name()} 应为普通行底色 {LIGHT_PALETTE['Base']}"
        )
        assert c_odd.name().lower() == LIGHT_PALETTE["AlternateBase"].lower(), (
            f"奇数行底色 {c_odd.name()} 应为斑马纹底色 {LIGHT_PALETTE['AlternateBase']}"
        )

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


class TestMakeCard:
    def test_make_card_returns_groupbox_with_object_name(self, qapp):
        from core.theme import make_card
        card = make_card("① 数据源")
        assert card.objectName() == "card"
        assert card.title() == "① 数据源"

    def test_make_card_clears_layout_margins(self, qapp):
        """卡片内边距必须由 QSS 统一控制，layout 自带 margins 要清零"""
        from PySide6.QtWidgets import QHBoxLayout

        from core.theme import make_card
        card = make_card("测试")
        layout = card.layout()
        if layout is None:
            layout = QHBoxLayout(card)
            card.setLayout(layout)
        layout.setContentsMargins(12, 10, 12, 10)
        card2 = make_card("测试2")
        assert card2.layout() is not None
        assert card2.layout().contentsMargins().left() == 0

    def test_make_card_has_shadow_in_light_theme(self, qapp):
        """亮色主题卡片应有阴影（暗色下用边框代替）"""
        from core.theme import ThemeMode, make_card, theme_manager
        theme_manager.apply(ThemeMode.LIGHT)
        card = make_card("测试")
        assert card.graphicsEffect() is not None

    def test_make_card_no_shadow_in_dark_theme(self, qapp):
        """暗色主题卡片不加阴影（深底上不可见），靠边框表达层次"""
        from core.theme import ThemeMode, make_card, theme_manager
        theme_manager.apply(ThemeMode.DARK)
        card = make_card("测试")
        assert card.graphicsEffect() is None

    def test_make_card_is_reusable_without_layout(self, qapp):
        """make_card 返回的控件应可直接交给 setLayout 使用"""
        from core.theme import make_card
        card = make_card()
        assert card.objectName() == "card"
        assert card.title() == ""


class TestStateColors:
    def test_get_subtle_color_adapts_to_theme(self, qapp):
        from core.theme import ThemeMode, get_subtle_color, theme_manager
        theme_manager.apply(ThemeMode.LIGHT)
        light = get_subtle_color()
        theme_manager.apply(ThemeMode.DARK)
        dark = get_subtle_color()
        assert light != dark

    def test_get_state_colors_has_three_states(self, qapp):
        from core.theme import get_state_colors
        colors = get_state_colors()
        for key in ("success", "warn", "danger"):
            assert key in colors
            bg, fg = colors[key]
            assert bg.startswith("#") and fg.startswith("#")

    def test_state_colors_adapt_to_theme(self, qapp):
        from core.theme import ThemeMode, get_state_colors, theme_manager
        theme_manager.apply(ThemeMode.LIGHT)
        light = get_state_colors()
        theme_manager.apply(ThemeMode.DARK)
        dark = get_state_colors()
        assert light["warn"] != dark["warn"]
