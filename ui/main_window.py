"""主窗口 — 深色侧边栏 + 顶部标题区 + 工作区 + 主题切换 + 拖放接收"""
from __future__ import annotations

import os
from typing import TypedDict

from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QFontMetrics,
    QPainter,
    QPalette,
)
from PySide6.QtWidgets import (
    QApplication,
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
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from core.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    ThemeMode,
    get_subtle_color,
    theme_manager,
)
from ui.aging_tool import AgingTool
from ui.ali_journal_tool import AliCounterpartTool
from ui.ali_report_merge_tool import AliReportMergeTool
from ui.bankflow_tool import BankflowTool
from ui.journal_tool import JournalTool
from ui.link_tool import LinkTool
from ui.rename_tool import RenameTool
from ui.sample_tool import SampleTool
from ui.tbd_merge_tool import TBDMergeTool
from ui.tbd_tool import TBDTool


class _ToolDef(TypedDict):
    """一个工具的注册信息

    name   —— 侧边栏与标题区显示的名字
    icon   —— 保留字段（侧边栏已改纯文字，不再画图标），目前统一填空字符串
    widget —— 工具界面类；None 表示「还没做出来」，侧边栏里用次要色区分
    desc   —— 一句话说明，显示在顶部标题区，让用户一眼知道这个工具干什么用
    """

    name: str
    icon: str
    widget: type[QWidget] | None
    desc: str


class _SidebarFrame(QFrame):
    """侧边栏外框（含顶部「审计九部小工具」品牌字）

    底色用调色板 setPalette() + setAutoFillBackground(True)，不用 QSS 也不用自绘：
    - QSS 内联样式会级联到后代，把全局样式表里 #sidebar_list 的规则盖掉；
    - 自绘 paintEvent 会完全跳过 QSS 绘制路径，以后想加边框/圆角都加不上。

    一个关键细节：**不能**给这个 QFrame 设 WA_StyledBackground。
    那个属性会让 Qt 走样式表绘制路径，把手动设的调色板盖掉——
    之前实测「show 之后调色板被冲掉」就是这个原因，不是 polish 的问题。
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAutoFillBackground(True)
        self.set_background_color(QColor(LIGHT_PALETTE["SidebarBg"]))

    def set_background_color(self, color: QColor) -> None:
        """设置底色（切主题时调用）"""
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, color)
        self.setPalette(pal)
        self.update()


class _SidebarItemDelegate(QStyledItemDelegate):
    """侧边栏列表项的绘制委托：给「还没推出的工具」画次要色 + 小字标注

    为什么需要专门写一个委托：
    全局样式表里有这么一条规则——
        QListWidget#sidebar_list::item { color: ...; }
    QSS 的 ::item{color} 优先级**高于** item.setForeground()，
    实测（见 AI产出文件/scripts/probe_real_qss_foreground.py）：
    设了 setForeground 的项照样渲染成 QSS 规定的颜色，两项完全一样。
    所以「未推出的工具用次要色」靠 setForeground 是看不出来的，
    只能自己画文字。

    绘制分工：
    - 背景、选中底色、左侧琥珀竖条 → 仍然交给 QSS 画（opt.text 置空即可）；
    - 文字 → 自己用指定的颜色画，位置按 QSS 的 padding 与焦点边距算，
      保证与普通项（走默认绘制）的文字起点完全对齐（实测都是 x=20.5）。
    - 「（即将推出）」小字标注 → 未选中、选中两种状态都画，
      免得用户一点击这行、标注就消失了。
    """

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        # 没设颜色 = 普通项，交给默认绘制（QSS 说了算）
        if brush is None or brush.style() == Qt.BrushStyle.NoBrush:
            super().paint(painter, option, index)
            return

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        # 复制一份 option，原地改会影响 Qt 内部的绘制流程
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()

        if selected:
            # 选中态整个交给 QSS：白字加粗 + 选中底色 + 琥珀竖条都由它画
            super().paint(painter, option, index)
        else:
            # 未选中：让样式只画背景与竖条，文字我们自己用次要色画
            opt.text = ""
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        # 文字区域：QSS 的 padding-left 已经体现在 SE_ItemViewItemText 里，
        # 再加上焦点框边距（PM_FocusFrameHMargin），才是样式真正下笔的位置
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin)
        text_rect = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemText, opt, widget)
        text_rect = text_rect.adjusted(margin, 0, 0, 0)

        painter.save()
        painter.setFont(opt.font)

        # 「工具名占多宽」决定了标注从哪儿开始画，这里必须跟 QSS 实际
        # 画名字时用的字体一致：
        # - 选中态的 QSS 写的是 font-weight: 600（加粗），加粗后字更宽；
        # - 若拿普通字重的度量去算，算出来的名字右边界偏小，
        #   标注就会画到名字上面（两者重叠）。
        # 所以选中态改用加粗字体的度量（600 与 QSS 的 font-weight: 600 对齐）。
        if selected:
            bold_font = QFont(opt.font)
            bold_font.setWeight(QFont.Weight.DemiBold)
            name_fm = QFontMetrics(bold_font)
        else:
            name_fm = painter.fontMetrics()

        name_width = name_fm.horizontalAdvance(text)
        name_rect = QRect(text_rect.left(), text_rect.top(),
                          name_width, text_rect.height())

        if not selected:
            painter.setPen(brush.color())
            painter.drawText(
                name_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                text,
            )
        # 选中态的名字已经由 QSS 画过了，这里只用 name_rect 定位标注

        # 右边补一句小字标注，说明这个工具还没上线
        small_font = QFont(opt.font)
        small_font.setPointSize(8)
        painter.setFont(small_font)
        annot_rect = QRect(
            name_rect.right() + 1, text_rect.top(),
            text_rect.right() - name_rect.right() - 1, text_rect.height(),
        )
        painter.setPen(QColor(get_subtle_color()))
        painter.drawText(
            annot_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            "（即将推出）",
        )
        painter.restore()


class MainWindow(QMainWindow):
    """审计工具箱主窗口"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("审计九部小工具")
        self.setMinimumSize(900, 600)

        self.setAcceptDrops(True)   # 主窗口接收拖放

        # 工具注册表：说明文案放在这里，各工具界面文件一行都不用改
        self._tools: list[_ToolDef] = [
            {"name": "批量修改文件名", "icon": "", "widget": RenameTool,
             "desc": "批量替换文件名中的关键字，支持自定义对照表"},
            {"name": "序时帐处理", "icon": "", "widget": JournalTool,
             "desc": "科目余额表与序时帐的层级匹配与对方科目分析"},
            {"name": "账龄分析", "icon": "", "widget": AgingTool,
             "desc": "应收应付往来款按账龄分段，生成审计辅助表"},
            {"name": "阿里TBD打标", "icon": "", "widget": TBDTool,
             "desc": "按规则给 TBD 明细打标，拆分到各法人公司"},
            {"name": "阿里TBD对方科目", "icon": "", "widget": AliCounterpartTool,
             "desc": "提取并统计 TBD 明细的对方科目口径"},
            {"name": "阿里TBD合并汇总", "icon": "", "widget": TBDMergeTool,
             "desc": "合并历次 TBD 文件，汇总输出税务四费"},
            {"name": "凭证抽查", "icon": "", "widget": SampleTool,
             "desc": "按科目与金额特征抽样，导出抽查凭证清单"},
            {"name": "阿里报表汇总", "icon": "", "widget": AliReportMergeTool,
             "desc": "把各 OU 的财务报表汇总成一张总表"},
            {"name": "银行流水核对", "icon": "", "widget": BankflowTool,
             "desc": "银行流水与序时帐多级递进匹配"},
            {"name": "外部链接提取替换", "icon": "", "widget": LinkTool,
             "desc": "批量提取并替换文档中的外部链接"},
        ]

        self._widget_instances: dict[int, QWidget] = {}

        # 主题：切换控件在 _build_header() 里创建（原来挂在顶部工具栏上，
        # 现在搬进标题区，顶部那片空白就是这么腾出来的）
        # 主题切换下拉框（在 _build_header 里创建）
        self._theme_combo: QComboBox | None = None

        self._setup_ui()

        # 订阅主题变化：切主题时要把侧边栏的颜色重新刷一遍。
        # 用 destroyed 信号自动退订，避免回调列表里累积死对象。
        #
        # 写法要点：lambda 里**不要**把 self._on_theme_changed 先存成局部变量再捕获，
        # 而是调用时才去 self 上取。原因是 PySide6 的绑定方法在宿主 C++ 对象
        # 析构后 __eq__ 比较会失效，提前捕获的话 off_change 里的「in list」
        # 判定为 False，退订就失败了（rename_tool.py 用的也是调用时取的写法）。
        theme_manager.on_change(self._on_theme_changed)
        self.destroyed.connect(
            lambda: theme_manager.off_change(self._on_theme_changed)
        )

        theme_manager.apply(ThemeMode.AUTO)

    # ── UI 构建 ──

    def _setup_ui(self) -> None:
        central = QWidget()
        # 内容区底色由全局样式表的 `QWidget#root { background: ... }` 规则决定，
        # 所以这个 objectName 必须设：不设规则就落空，底色会退回 Qt 默认的
        # #efefef，而不是设计稿的浅灰 #f6f6f7（暗色主题则是 #0d0d0f）
        central.setObjectName("root")
        self.setCentralWidget(central)

        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部标题区：工具名 + 一句话说明 + 主题切换（放在最上面）
        outer.addWidget(self._build_header())

        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 侧边栏：石墨黑底 + 纯文字（无 emoji），选中项用左侧琥珀竖条标识
        self._sidebar_frame = _SidebarFrame()
        self._sidebar_frame.setFixedWidth(190)

        sidebar_layout = QVBoxLayout(self._sidebar_frame)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        # 品牌字：软件名放在侧边栏顶部，起到「标题」作用
        brand = QLabel("审计九部小工具")
        brand.setObjectName("sidebar_brand")
        brand.setFixedHeight(56)
        brand.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        brand.setContentsMargins(20, 0, 0, 0)
        sidebar_layout.addWidget(brand)

        self.sidebar_list = QListWidget()
        # objectName 必须叫 sidebar_list：全局样式表靠它精确限定侧边栏样式，
        # 卡片里的文件列表（tbd_app_widget / tbd_merge_tool）不能被染成石墨黑
        self.sidebar_list.setObjectName("sidebar_list")
        self.sidebar_list.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        # 用自定义委托画「未推出工具」的次要色（QSS 的 ::item{color} 会盖掉 setForeground）
        self.sidebar_list.setItemDelegate(_SidebarItemDelegate(self.sidebar_list))

        for tool in self._tools:
            item = QListWidgetItem(tool["name"])
            item.setSizeHint(QSize(0, 40))
            # 未推出的工具用次要色，暗示「还不可用」
            if tool["widget"] is None:
                item.setForeground(QBrush(get_subtle_color()))
            self.sidebar_list.addItem(item)

        self.sidebar_list.currentRowChanged.connect(self._on_tool_changed)
        sidebar_layout.addWidget(self.sidebar_list)

        layout.addWidget(self._sidebar_frame)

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
                placeholder = QLabel(f"{tool['name']}\n\n即将推出...")
                placeholder.setAlignment(Qt.AlignCenter)
                placeholder.setObjectName("placeholder")
                self.stack.addWidget(placeholder)

        # 用滚动区域包裹，内容多时自动出滚动条
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.stack)
        scroll.setFrameShape(QFrame.NoFrame)
        # 注意：这里不要再给视口设 setStyleSheet("background: transparent")。
        # Qt 的内联样式会级联到视口下的**全部后代**，会把卡片、文件列表、
        # 表格的白底规则全部覆盖掉，让它们变成透明（内容区与卡片同色，
        # 卡片浮不起来）。实测不设这行，#root 的浅灰底依然能正常透出来。

        layout.addWidget(scroll, 1)
        outer.addLayout(layout)

        # 状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪")

        self.sidebar_list.setCurrentRow(0)

    def _build_header(self) -> QWidget:
        """构建顶部标题区：左侧工具名与说明，右侧主题切换下拉框"""
        header = QWidget()
        header.setObjectName("header")
        header.setFixedHeight(64)

        layout = QHBoxLayout(header)
        layout.setContentsMargins(24, 0, 24, 0)
        layout.setSpacing(16)

        # 左边：工具名（大字）+ 说明（小字）
        text_box = QWidget()
        text_layout = QVBoxLayout(text_box)
        text_layout.setContentsMargins(0, 8, 0, 8)
        text_layout.setSpacing(2)

        self.header_title = QLabel("")
        self.header_title.setObjectName("header_title")
        text_layout.addWidget(self.header_title)

        self.header_desc = QLabel("")
        self.header_desc.setObjectName("header_desc")
        text_layout.addWidget(self.header_desc)

        layout.addWidget(text_box)
        layout.addStretch()

        # 右边：主题切换（原来挂在顶部工具栏上，现在搬到标题区）
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("☀️ 亮色", ThemeMode.LIGHT)
        self._theme_combo.addItem("🌙 暗色", ThemeMode.DARK)
        self._theme_combo.addItem("🖥️ 跟随系统", ThemeMode.AUTO)
        self._theme_combo.setCurrentIndex(2)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        layout.addWidget(self._theme_combo)

        return header

    # ── 主题切换 ──

    def _on_theme_combo_changed(self, _idx: int) -> None:
        combo = self._theme_combo
        assert combo is not None
        mode = combo.currentData()
        theme_manager.apply(mode)
        self._apply_sidebar_style()

    def _on_theme_changed(self, mode: ThemeMode) -> None:
        """主题变了：把侧边栏相关的颜色重新刷一遍"""
        self._apply_sidebar_style()
        self._apply_sidebar_frame_color(mode)

    def _apply_sidebar_style(self) -> None:
        """侧边栏样式现在完全由全局样式表（core/theme.py）控制。

        这里只做一件事：给未推出的工具重新上一次次要色——
        因为侧边栏项的文字色是在创建列表项时设置的，
        而次要色随主题变化，切换主题时需要重新设置。

        这里不需要「主题模式」参数：次要色由 get_subtle_color() 自己去查当前主题，
        传一个用不上的参数会让人误以为颜色是按传入模式取的。
        """
        subtle = QBrush(get_subtle_color())
        for i, tool in enumerate(self._tools):
            item = self.sidebar_list.item(i)
            if item is None:
                continue
            if tool["widget"] is None:
                item.setForeground(subtle)
            else:
                item.setForeground(QBrush())  # 空 brush = 交给 QSS 决定颜色

    def _apply_sidebar_frame_color(self, mode: ThemeMode) -> None:
        """给侧边栏外框（品牌字那一块）刷上石墨黑底色。

        为什么需要单独处理：全局样式表只写了 #sidebar_list 的底色，
        而侧边栏顶部「审计九部小工具」品牌字所在的框架是 QFrame#sidebar，
        样式表里没有它的规则。若不管它，这块会继承应用底色
        （亮色主题下是浅灰 #f6f6f7），而品牌字是白字——
        白字压在浅灰底上，等于看不见。
        """
        palette = DARK_PALETTE if mode == ThemeMode.DARK else LIGHT_PALETTE
        self._sidebar_frame.set_background_color(QColor(palette["SidebarBg"]))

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
                self.status_bar.showMessage(f"已加载文件: {os.path.basename(path)}")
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
            tool = self._tools[index]
            # 标题区跟着当前工具变：左边大字是工具名，下面小字是一句话说明
            self.header_title.setText(tool["name"])
            self.header_desc.setText(tool["desc"])
            self.status_bar.showMessage(f"当前工具: {tool['name']}")

    def _on_status_message(self, message: str) -> None:
        self.status_bar.showMessage(message)


# ── 全局禁用 QComboBox 滚轮响应 ──

class _ComboWheelBlocker(QObject):
    """事件过滤器：QComboBox 收合状态下滚轮不改变选中项"""
    def eventFilter(self, obj, event):
        if isinstance(obj, QComboBox) and event.type() == QEvent.Type.Wheel:
            if not obj.view().isVisible():
                return True
        return False


def install_no_wheel_combos(app):
    # 保存引用，防止被 GC 回收导致悬垂指针
    app._combo_wheel_blocker = _ComboWheelBlocker()
    app.installEventFilter(app._combo_wheel_blocker)
