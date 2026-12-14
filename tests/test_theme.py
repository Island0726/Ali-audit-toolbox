"""主题管理测试"""
from __future__ import annotations

from PySide6.QtWidgets import QGroupBox, QPushButton

from core.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemeMode,
    apply_palette,
    get_stylesheet,
    make_card,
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
        assert isinstance(card, QGroupBox)
        assert card.objectName() == "card"
        assert card.title() == "① 数据源"

    def test_make_card_clears_layout_margins(self, qapp):
        """卡片 layout 的边距必须被清零（由 QSS 的 padding 统一控制内边距）

        注意：要在**同一个对象**上断言。QGroupBox 构造后 layout() 恒为 None，
        make_card() 不预装 layout，所以边距是 showEvent 里清的——
        测试需要先把 layout 装上、把卡片显示出来，再断言。
        如果在另一个新建卡片上断言，那个新卡片不管实现怎么写边距都是 0，
        断言就成了恒真的摆设（审查曾发现过这个 bug）。
        """
        from PySide6.QtWidgets import QHBoxLayout

        from core.theme import make_card
        card = make_card("测试")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)  # 模拟调用方自己设的边距
        card.show()
        qapp.processEvents()
        assert card.layout() is layout, "卡片实际使用的不是调用方装的 layout"
        assert card.layout().contentsMargins().left() == 0, "layout 边距没被清零"

    def test_make_card_does_not_preinstall_layout(self, qapp):
        """make_card() 绝不能预装 layout

        如果预装了，调用方后续的 QHBoxLayout(card) 会被 Qt 丢弃，
        卡片就变成空卡片（有标题、无内容）。这条测试守住这个约定。
        """
        from PySide6.QtWidgets import QHBoxLayout

        from core.theme import make_card
        card = make_card("测试")
        assert card.layout() is None, "make_card 不该预装 layout"

        # 模拟 Task 5 的替换写法：调用方自己装 layout
        layout = QHBoxLayout(card)
        btn = QPushButton("按钮")
        layout.addWidget(btn)
        assert card.layout() is layout, "调用方装的 layout 被丢弃了"
        assert card.layout().count() == 1, "卡片内容丢失"
        assert card.layout().indexOf(btn) >= 0

    def test_make_card_supports_setlayout(self, qapp):
        """setLayout(QFormLayout) 写法也要能用（journal_tool.py:82 就是这种）"""
        from PySide6.QtWidgets import QFormLayout, QLineEdit

        from core.theme import make_card
        card = make_card("测试")
        form = QFormLayout()
        form.addRow("标签:", QLineEdit())
        card.setLayout(form)
        assert card.layout() is form, "setLayout 被忽略了"
        assert card.layout().count() > 0, "表单内容丢失"

    def test_make_card_shadow_follows_theme(self, qapp):
        """卡片阴影必须跟随主题切换：暗色不加阴影，亮色必须有阴影"""
        theme_manager.apply(ThemeMode.LIGHT)
        card = make_card("测试")
        assert card.graphicsEffect() is not None, "亮色主题应有阴影"

        theme_manager.apply(ThemeMode.DARK)
        assert card.graphicsEffect() is None, "暗色主题不应有阴影"

        theme_manager.apply(ThemeMode.LIGHT)
        assert card.graphicsEffect() is not None, "切回亮色应恢复阴影"

    def test_make_card_shadow_does_not_block_mouse_events(self, qapp):
        """卡片带阴影时，里面的控件必须还能被「真实命中点击」点到

        这是 Review Focus 第 4 条：若阴影拦截事件，整页不可用。

        为什么不能直接 QTest.mouseClick(btn, ...)：那是把事件直接
        派发给 btn，不做命中测试——就算按钮被遮挡控件盖住（用户
        真实点击会被遮挡控件吃掉），它照样报成功（假绿），
        而且阴影根本不在事件派发路径上，测试无鉴别力。

        正确写法是从顶层窗口的全局坐标发起：
        1) QApplication.widgetAt() 查这个全局点命中的到底是谁；
        2) 确认命中的是按钮才派发点击，验证 clicked 真的触发。
        若将来有人往卡片上加了会拦截事件的东西（比如盖一个遮挡控件），
        widgetAt 就命中不到按钮 → 测试变红。

        离屏环境两个坑（本机实测结论，不写会踩）：
        - 卡片必须放进顶层窗口并 resize+show，否则 widgetAt/全局坐标不可信；
        - QWidget.mapFrom(跨控件) 走全局坐标往返，窗口未真正映射到屏幕时
          会算出荒谬坐标，所以 childAt 的坐标用 btn.pos()+按钮中心自己拼。
        """
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget  # noqa: F401  # QApplication 供 widgetAt 命中测试用

        theme_manager.apply(ThemeMode.LIGHT)

        # 卡片装进顶层窗口并 show，让几何真正生效
        window = QWidget()
        outer = QVBoxLayout(window)
        card = make_card("测试")
        inner = QHBoxLayout(card)
        btn = QPushButton("按钮")
        inner.addWidget(btn)
        outer.addWidget(card)
        window.resize(300, 200)
        window.show()
        qapp.processEvents()

        # 1) 真实命中测试：从全局坐标看这个点命中的是谁。
        #    阴影是 QGraphicsEffect 不是控件，不会出现在命中结果里；
        #    但任何「会拦截事件的遮挡控件」都会被它抓出来。
        global_pos = btn.mapToGlobal(btn.rect().center())
        hit = QApplication.widgetAt(global_pos)
        assert hit is btn, (
            f"按钮被 {type(hit).__name__} 挡住了，用户真实点击会被它吃掉"
            if hit is not None
            else "按钮中心的全局坐标没命中任何控件（窗口几何未生效，写法有误）"
        )

        # 2) 命中确认后再派发点击，验证事件真的送达按钮
        clicked = []
        btn.clicked.connect(lambda: clicked.append(1))
        QTest.mouseClick(hit, Qt.LeftButton, Qt.NoModifier,
                         hit.mapFromGlobal(global_pos))
        qapp.processEvents()
        assert len(clicked) == 1, "命中按钮后点击，clicked 信号没触发——事件被拦截"

        # 3) childAt 命中双保险：卡片内坐标能命中测试到按钮，
        #    说明按钮在卡片的事件路由路径上没被遮挡
        btn_center_in_card = btn.pos() + btn.rect().center()
        assert card.childAt(btn_center_in_card) is btn, \
            "卡片的 childAt 找不到按钮，按钮被遮挡（事件路由路径断了）"

        window.close()

    def test_theme_apply_survives_deleted_card(self, qapp):
        """卡片被析构后切主题，theme_manager 绝不能抛异常

        注册表存弱引用 + shiboken6.isValid() 过滤。如果误改回强引用：
        卡片 deleteLater() 析构后，_refresh_cards 一碰悬空对象就抛
        RuntimeError，且异常发生在 on_change 回调之前——侧边栏刷新等
        回调全不执行；theme_manager 是模块级单例，之后每次 apply() 都抛，
        污染是永久的（连主窗口构造都会炸）。这条测试钉住这条底线。
        """
        from PySide6.QtCore import QTimer

        theme_manager.apply(ThemeMode.LIGHT)
        card = make_card("析构实验卡片")
        try:
            # deleteLater() 只是「标记待删」，要进一次事件循环
            # DeferredDelete 才真正落地，C++ 对象才真正析构
            card.deleteLater()
            QTimer.singleShot(50, qapp.quit)
            qapp.exec()

            # 关键断言：析构之后连续切两次主题都必须安然无恙
            theme_manager.apply(ThemeMode.DARK)
            theme_manager.apply(ThemeMode.LIGHT)
        finally:
            # theme_manager 是模块级单例，注册表里可能残留本测试
            # 或之前测试析构卡片留下的死引用；清空防止污染后续测试
            theme_manager._card_refs.clear()

    def test_make_card_has_shadow_in_light_theme(self, qapp):
        """亮色主题卡片应有阴影（暗色下用边框代替）"""
        theme_manager.apply(ThemeMode.LIGHT)
        card = make_card("测试")
        assert card.graphicsEffect() is not None

    def test_make_card_no_shadow_in_dark_theme(self, qapp):
        """暗色主题卡片不加阴影（深底上不可见），靠边框表达层次"""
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
        from core.theme import get_subtle_color
        theme_manager.apply(ThemeMode.LIGHT)
        light = get_subtle_color()
        theme_manager.apply(ThemeMode.DARK)
        dark = get_subtle_color()
        assert light != dark

    def test_subtle_text_contrast_meets_wcag_aa(self):
        """次要文字在卡片上必须达到 WCAG AA 正文对比度（4.5:1）

        这些文字承载「匹配数量」「推断层级」等审计辅助信息，
        对比度不够会直接影响审计判断，所以这是硬指标。
        """

        def luminance(hex_color: str) -> float:
            # WCAG 相对亮度公式：先把各通道线性化再加权求和
            h = hex_color.lstrip("#")
            chans = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            adjusted = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                        for c in chans]
            return 0.2126 * adjusted[0] + 0.7152 * adjusted[1] + 0.0722 * adjusted[2]

        def contrast(a: str, b: str) -> float:
            la, lb = luminance(a), luminance(b)
            hi, lo = max(la, lb), min(la, lb)
            return (hi + 0.05) / (lo + 0.05)

        assert contrast(LIGHT_PALETTE["SubtleText"], LIGHT_PALETTE["Card"]) >= 4.5, \
            "亮色次要文字对比度不足 4.5:1"
        assert contrast(DARK_PALETTE["SubtleText"], DARK_PALETTE["Card"]) >= 4.5, \
            "暗色次要文字对比度不足 4.5:1"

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


class TestMainWindowLayout:
    """主窗口布局测试：深色侧边栏 + 顶部标题区

    这一组测试守的是 Task 4 的改造点：
    - 侧边栏改纯文字（去掉 emoji）；
    - 侧边栏列表必须带 objectName="sidebar_list"（QSS 靠它精确限定样式）；
    - 每个工具都要有一句说明（标题区要显示）；
    - 标题区要有标题与说明两个标签；
    - 切换工具时标题区要同步更新。
    """

    def test_sidebar_has_no_emoji(self, qapp):
        """侧边栏改为纯文字，不再有 emoji 图标"""
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            for i in range(w.sidebar_list.count()):
                text = w.sidebar_list.item(i).text()
                assert not any(ord(ch) > 0x1F000 for ch in text), \
                    f"侧边栏第 {i} 项仍含 emoji: {text}"
        finally:
            w.close()
            w.deleteLater()

    def test_tool_registry_has_no_emoji(self, qapp):
        """工具登记表里的 name / icon 字段都不能含 emoji

        为什么要单独测这一条：
        上一条测试只检查「渲染到侧边栏里的文字」，
        而实现里创建列表项用的是 `QListWidgetItem(tool["name"])`，
        icon 字段根本没被引用——只测渲染结果，icon 里藏了 emoji 也测不出来。
        登记表的 icon 是「将来可能真会拿来画图标」的字段，
        所以这里直接查登记表本身。
        """
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            for tool in w._tools:
                for field in ("name", "icon"):
                    value = tool.get(field, "")
                    assert not any(ord(ch) > 0x1F000 for ch in value), \
                        f"工具 {tool['name']} 的 {field} 字段仍含 emoji: {value!r}"
        finally:
            w.close()
            w.deleteLater()

    def test_theme_callback_not_accumulated(self, qapp):
        """反复创建 + 销毁主窗口，主题回调列表不应增长（防内存泄漏）

        MainWindow 在 __init__ 里订阅了主题变化回调，销毁时必须退订。
        退订写法有个坑：如果把绑定方法先存成局部变量再传给 lambda 默认参数，
        PySide6 的绑定方法在宿主析构后 __eq__ 比较会失效，
        theme_manager.off_change 里的「in list」判定为 False，退订就失败了，
        每次开关窗口都会往回调列表里追加一个死回调。
        """
        from PySide6.QtCore import QTimer

        from core.theme import theme_manager
        from ui.main_window import MainWindow

        before = len(theme_manager._on_change_callbacks)
        for _ in range(3):
            w = MainWindow()
            w.deleteLater()
        # deleteLater() 只是预约删除，要等事件循环跑起来才会真正析构，
        # destroyed 信号（退订）才会触发
        QTimer.singleShot(50, qapp.quit)
        qapp.exec()
        after = len(theme_manager._on_change_callbacks)
        assert after <= before, f"主题回调累积了：{before} → {after}"

    def test_sidebar_object_name(self, qapp):
        """侧边栏列表必须有 objectName，QSS 靠它精确限定样式

        少了它，全局样式表里 `QListWidget#sidebar_list` 那几条规则就落空，
        侧边栏会被当成普通列表（白底），卡片里的文件列表也会被误伤。
        """
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert w.sidebar_list.objectName() == "sidebar_list"
        finally:
            w.close()
            w.deleteLater()

    def test_all_tools_have_description(self, qapp):
        """每个工具都必须有一句说明文字（标题区要显示）"""
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            for tool in w._tools:
                assert tool.get("desc"), f"工具 {tool['name']} 缺少说明文字"
                assert len(tool["desc"]) <= 30, f"工具 {tool['name']} 说明过长"
        finally:
            w.close()
            w.deleteLater()

    def test_header_widgets_exist(self, qapp):
        """顶部标题区应有标题与说明两个标签"""
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert w.header_title is not None
            assert w.header_desc is not None
        finally:
            w.close()
            w.deleteLater()

    def test_header_updates_on_tool_switch(self, qapp):
        """切换工具时标题区应同步更新"""
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            w.sidebar_list.setCurrentRow(0)
            assert w.header_title.text() == w._tools[0]["name"]
            w.sidebar_list.setCurrentRow(1)
            assert w.header_title.text() == w._tools[1]["name"]
            assert w.header_desc.text() == w._tools[1]["desc"]
        finally:
            w.close()
            w.deleteLater()


class TestMainWindowContentArea:
    """内容区视觉：浅灰底 + 白色卡片浮起来（改版的核心视觉目标）

    这一组测试分两块：
    1. 「视觉结果」：内容区有浅灰底、卡片内列表有白底——
       这是改版真正要的效果，也是 C-1 的回归网；
    2. 「#root 规则是否真的生效」：中央控件的底色必须由
       QSS 的 `QWidget#root` 规则画出来，而不是调色板兜底。
    """

    def _dominant_colors(self, widget, step: int = 1, top: int = 3):
        """统计控件渲染图里出现最多的几种颜色（像素级，不靠猜）"""
        from collections import Counter

        from PySide6.QtGui import QColor
        img = widget.grab().toImage()
        cnt = Counter()
        for yy in range(0, img.height(), step):
            for xx in range(0, img.width(), step):
                cnt[QColor(img.pixel(xx, yy)).name().lower()] += 1
        return [c for c, _ in cnt.most_common(top)]

    def _central_widget_background(self, object_name: str = "root") -> str:
        """量中央控件**自己**的底色（子控件藏起来后采样）

        为什么不能直接采样整个窗口：
        滚动区会用调色板 Window 色盖住中央控件的底色，
        整窗采样根本看不到 #root 规则的效果（测了也白测）。
        把中央控件的子控件临时藏起来，它自己的底色就露出来了。

        测法必须满足三个条件，否则没有鉴别力：
        1. 红色调色板要在 MainWindow **构造之后**再设——
           因为 MainWindow.__init__ 末尾会 theme_manager.apply(AUTO)，
           它会用标准色板把 app 的调色板整个冲掉，提前设的红色就没了；
        2. 主题要显式锁成 LIGHT——
           否则系统是暗色时 apply(AUTO) 会切到暗色，
           采样像素变成 #0d0d0f，断言在别的机器上会挂；
        3. 调色板颜色要与 #root 规则的颜色明显不同（红 vs 浅灰），
           这样「规则画的」与「调色板兜底的」才能区分开。
        """
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtWidgets import QApplication, QWidget

        from core.theme import ThemeMode, get_stylesheet, theme_manager
        from ui.main_window import MainWindow

        app = QApplication.instance()
        old_palette = app.palette()
        old_stylesheet = app.styleSheet()
        old_mode = theme_manager.current_mode()
        try:
            # 1. 先构造窗口（它内部会 apply(AUTO)，会冲掉调色板）
            w = MainWindow()
            w.resize(1000, 700)
            if object_name != "root":
                w.centralWidget().setObjectName(object_name)

            # 2. 锁定亮色主题（保证断言值跨机器一致）
            theme_manager.apply(ThemeMode.LIGHT)

            # 3. 构造之后才设红色调色板 + 样式表
            palette = QPalette()
            palette.setColor(QPalette.Window, QColor("#ff0000"))
            palette.setColor(QPalette.Base, QColor("#ff0000"))
            app.setPalette(palette)
            app.setStyleSheet(get_stylesheet(LIGHT_PALETTE))

            w.show()
            qapp_process = QApplication.processEvents
            qapp_process()

            # 4. 藏起中央控件的子控件，让它自己的底色露出来
            central = w.centralWidget()
            children = [c for c in central.children() if isinstance(c, QWidget)]
            for child in children:
                child.hide()
            qapp_process()
            try:
                pixel = central.grab().toImage().pixelColor(500, 350).name().lower()
            finally:
                for child in children:
                    child.show()
                qapp_process()
                w.close()
                w.deleteLater()
            return pixel
        finally:
            app.setPalette(old_palette)
            app.setStyleSheet(old_stylesheet)
            theme_manager.apply(old_mode)

    def test_central_widget_has_root_object_name(self, qapp):
        """中央控件保留 objectName="root"（与设计文档的命名约定一致）"""
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert w.centralWidget().objectName() == "root"
        finally:
            w.close()
            w.deleteLater()

    def test_content_area_uses_root_background_rule(self, qapp):
        """中央控件的底色必须来自 QSS 的 #root 规则，而不是调色板兜底

        测法有鉴别力：把 objectName 改成 "not_root" 后，规则落空，
        底色会退回调色板的红色 → 像素从 #f6f6f7 变成 #ff0000 → 测试变红。
        """
        pixel = self._central_widget_background("root")
        expected = LIGHT_PALETTE["Window"].lower()
        assert pixel == expected, (
            f"中央控件底色是 {pixel}，不是 #root 规则规定的 {expected}"
            "——#root 规则没生效"
        )
        # 反向确认：像素确实不是调色板的红色，否则说明没测到 #root 规则
        assert pixel != "#ff0000", (
            "中央控件底色等于调色板色，说明底色不是 #root 规则画的，测法无效"
        )

    def test_root_rule_measurement_is_discriminating(self, qapp):
        """自检：上面那条测法必须真的能分辨「规则生效」与「规则落空」

        如果把 objectName 换成 not_root 之后采样结果不变，
        说明采样点没落在 #root 规则能影响的地方，那条测试就是假阳性。
        """
        with_root = self._central_widget_background("root")
        without_root = self._central_widget_background("not_root")
        assert with_root != without_root, (
            f"采样点无法区分 #root 规则是否生效（两种情况都是 {with_root}），"
            "测法没有鉴别力"
        )

    def test_content_area_has_light_gray_background(self, qapp):
        """内容区（滚动区）必须出现设计稿的浅灰底色"""
        from core.theme import ThemeMode, theme_manager
        from ui.main_window import MainWindow
        old_mode = theme_manager.current_mode()
        try:
            theme_manager.apply(ThemeMode.LIGHT)
            w = MainWindow()
            w.resize(1000, 700)
            w.show()
            qapp.processEvents()
            try:
                from PySide6.QtWidgets import QScrollArea
                scroll = w.findChild(QScrollArea)
                colors = self._dominant_colors(scroll, step=2, top=5)
            finally:
                w.close()
                w.deleteLater()
            assert LIGHT_PALETTE["Window"].lower() in colors, (
                f"内容区没出现浅灰底 {LIGHT_PALETTE['Window']}，实际主色: {colors}"
            )
        finally:
            theme_manager.apply(old_mode)

    def test_cards_keep_white_background(self, qapp):
        """卡片内的列表/表格必须保持白底——不能被任何内联样式级联打掉

        这是 Task 4 审查 C-1 的回归网：当时 ui/main_window.py 给滚动区视口
        设了内联 `background: transparent`，Qt 的内联样式会级联到全部后代，
        把卡片里的文件列表白底打成了透明（内容区与卡片同色，卡片浮不起来）。
        """
        from PySide6.QtWidgets import QListWidget

        from core.theme import ThemeMode, theme_manager
        from ui.main_window import MainWindow
        old_mode = theme_manager.current_mode()
        try:
            theme_manager.apply(ThemeMode.LIGHT)
            w = MainWindow()
            w.resize(1000, 700)
            w.show()
            # 切到「阿里TBD打标」页，它卡片里有文件列表
            tbd_idx = next(i for i, t in enumerate(w._tools) if "TBD打标" in t["name"])
            w.sidebar_list.setCurrentRow(tbd_idx)
            qapp.processEvents()
            try:
                inner_lists = [lw for lw in w.stack.findChildren(QListWidget)
                               if lw.objectName() != "sidebar_list"]
                assert inner_lists, "TBD 页应至少有一个卡片内文件列表"
                colors = self._dominant_colors(inner_lists[0], step=1, top=3)
                # 视口不能带任何内联样式（那就是 C-1 的根源）
                from PySide6.QtWidgets import QScrollArea
                scroll = w.findChild(QScrollArea)
                vp_stylesheet = scroll.viewport().styleSheet()
            finally:
                w.close()
                w.deleteLater()
            assert vp_stylesheet == "", (
                f"滚动区视口带了内联样式 '{vp_stylesheet}'，会级联打掉卡片白底"
            )
            assert "#ffffff" in colors, (
                f"卡片内列表不是白底，实际主色: {colors}"
            )
        finally:
            theme_manager.apply(old_mode)

    def test_sidebar_frame_has_no_stylesheet_and_no_wa_styled(self, qapp):
        """侧边栏外框不能用内联样式、也不能设 WA_StyledBackground

        两者都会让 Qt 走样式表绘制路径，把手动设的调色板盖掉
        （Task 4 审查 I-5：之前用 paintEvent 自绘绕开了这个问题，但代价是
        完全跳过 QSS 绘制，以后想加边框都加不上）。现在改用调色板，所以要守住这两点。
        """
        from PySide6.QtCore import Qt

        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            frame = w._sidebar_frame
            assert frame.styleSheet() == "", "侧边栏外框带了内联样式"
            assert not frame.testAttribute(Qt.WA_StyledBackground), \
                "侧边栏外框设了 WA_StyledBackground，会让调色板底色失效"
            assert frame.autoFillBackground(), "侧边栏外框应开 autoFillBackground 让调色板生效"
        finally:
            w.close()
            w.deleteLater()


class TestMainWindowSidebarStyle:
    """侧边栏样式不能写死，必须交给全局样式表控制"""

    def test_sidebar_has_no_inline_stylesheet(self, qapp):
        """侧边栏相关控件不能有内联样式表

        内联样式会盖掉全局样式表里 #sidebar_list 的规则：
        侧边栏底色会变成写死的颜色，亮暗主题切换时不会跟着变。
        """
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert w.sidebar_list.styleSheet() == "", \
                "侧边栏列表带了内联样式表，会盖掉 QSS 的 #sidebar_list 规则"
            assert w._sidebar_frame.styleSheet() == "", \
                "侧边栏外框带了内联样式表，会盖掉 QSS 规则"
        finally:
            w.close()
            w.deleteLater()

    def test_workspace_stack_has_no_inline_stylesheet(self, qapp):
        """工作区不能有内联底色（旧版写死过 background-color: #ffffff）

        写死白底会把 #root 的浅灰底色挡住，内容区看上去还是一片白，
        白色卡片就「陷」在白底里、浮不起来。
        """
        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert "background" not in w.stack.styleSheet().lower(), \
                f"工作区写了内联底色：{w.stack.styleSheet()!r}"
        finally:
            w.close()
            w.deleteLater()

    def test_theme_combo_lives_in_header(self, qapp):
        """主题切换控件必须搬进顶部标题区（不再挂在 QToolBar 上）"""
        from PySide6.QtWidgets import QToolBar

        from ui.main_window import MainWindow
        w = MainWindow()
        try:
            assert w._theme_combo is not None, "主题下拉框没创建"
            # 工具栏已经不存在了（原来的空工具栏占着顶部一大片空白）
            toolbars = w.findChildren(QToolBar)
            assert not toolbars, f"主窗口不该再有工具栏，实际有 {[t.windowTitle() for t in toolbars]}"
            # 下拉框的祖先链里必须有 objectName="header" 的标题区
            ancestors = w._theme_combo.parentWidget()
            found_header = False
            while ancestors is not None:
                if ancestors.objectName() == "header":
                    found_header = True
                    break
                ancestors = ancestors.parentWidget()
            assert found_header, "主题下拉框不在标题区里"
        finally:
            w.close()
            w.deleteLater()


class TestCardsAcrossTools:
    """所有工具里的分组框都应换成卡片（make_card）"""

    def test_no_bare_qgroupbox_in_ui(self):
        """ui/ 下不应再有裸 QGroupBox( 构造（除了 make_card 内部）"""
        import pathlib
        ui_dir = pathlib.Path(__file__).resolve().parent.parent / "ui"
        offenders = []
        for py in ui_dir.glob("*.py"):
            for lineno, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("#"):
                    continue
                if "QGroupBox(" in stripped and "make_card" not in stripped:
                    offenders.append(f"{py.name}:{lineno}")
        assert offenders == [], f"仍有裸 QGroupBox 构造: {offenders}"

    def test_all_tool_cards_are_cards(self, qapp):
        """卡片化后，每个工具里的卡片 objectName 都是 card"""
        from PySide6.QtWidgets import QGroupBox

        from ui.journal_tool import JournalTool
        tool = JournalTool()
        try:
            cards = tool.findChildren(QGroupBox)
            assert len(cards) >= 4
            for card in cards:
                assert card.objectName() == "card"
        finally:
            tool.deleteLater()
