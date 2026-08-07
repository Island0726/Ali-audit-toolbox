"""支持拖放文件加载的工具基类

将文件拖入工作区 → 自动加载 → 通过回调通知外部
"""
from __future__ import annotations

from pathlib import Path
from PySide6.QtWidgets import QWidget, QFrame, QVBoxLayout, QLabel
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent


class DropZone(QFrame):
    """拖放区 - 放在工具顶部，提示用户可拖入文件

    可作为 QFrame 子类直接拖入文件检测；发出 file_dropped(path) 信号
    """

    file_dropped = Signal(str)  # 拖入的文件绝对路径

    def __init__(self, hint: str = "拖拽文件到此处", parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setObjectName("drop_zone")
        self.setMinimumHeight(60)
        self._build_ui(hint)
        self._drag_active = False

    def _build_ui(self, hint: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        self._label = QLabel(hint)
        self._label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._label)
        self._set_style(False)

    def set_hint(self, text: str) -> None:
        self._label.setText(text)

    def _set_style(self, active: bool) -> None:
        if active:
            self.setStyleSheet("""
                #drop_zone {
                    border: 2px dashed #34C759;
                    background: rgba(0, 122, 255, 0.1);
                    border-radius: 6px;
                }
            """)
        else:
            self.setStyleSheet("""
                #drop_zone {
                    border: 1px dashed #999;
                    border-radius: 6px;
                }
            """)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if any(self._accept_url(u) for u in urls):
                event.acceptProposedAction()
                self._drag_active = True
                self._set_style(True)
                return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_active = False
        self._set_style(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drag_active = False
        self._set_style(False)
        if not event.mimeData().hasUrls():
            return
        for url in event.mimeData().urls():
            if self._accept_url(url):
                local = url.toLocalFile()
                if local:
                    self.file_dropped.emit(local)
                    event.acceptProposedAction()
                    return
        event.ignore()

    @staticmethod
    def _accept_url(url) -> bool:
        if not url.isLocalFile():
            return False
        path = url.toLocalFile()
        if not path:
            return False
        return Path(path).is_file() or Path(path).is_dir()


# 全局 Mixin 让任意 QWidget 支持拖放
class FileDropMixin:
    """让 QWidget 支持文件拖放

    子类需要：
    - 重写 handle_dropped_file(path) 处理文件
    - 调用 setAcceptDrops(True)
    """

    def init_drop_support(self, accept_extensions: tuple[str, ...] = ()) -> None:
        """初始化拖放支持"""
        self.setAcceptDrops(True)
        self._accept_ext = tuple(e.lower() for e in accept_extensions)
        self._drag_over = False

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and any(
            self._accept_path(u.toLocalFile()) for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
            self._drag_over = True
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._drag_over = False

    def dropEvent(self, event) -> None:
        self._drag_over = False
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if self._accept_path(path):
                self.handle_dropped_file(path)
                event.acceptProposedAction()
                return
        event.ignore()

    def _accept_path(self, path: str) -> bool:
        if not path:
            return False
        p = Path(path)
        is_dir = p.is_dir()
        is_file = p.is_file()
        if not (is_dir or is_file):
            return False
        # 目录永远接受（无后缀概念）
        if is_dir:
            return True
        # 文件按扩展名过滤
        if self._accept_ext:
            return p.suffix.lower() in self._accept_ext
        return True

    def handle_dropped_file(self, path: str) -> None:
        """子类重写此方法处理拖入的文件"""
        raise NotImplementedError