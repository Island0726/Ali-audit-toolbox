"""通用后台工作线程 — 把耗时操作移出 GUI 主线程，避免界面假死。

背景（P1-1）：除账龄工具外，其余工具都在主线程同步执行文件读取、
Excel 解析、数据库查询、批量重命名等耗时操作，大文件下界面必然假死。

设计要点：
1. worker 内**绝不触碰 UI 控件**，只跑纯函数；
2. 结果通过 Qt 信号回主线程（queued connection，线程安全）；
3. 生命周期由调用方管理：保存引用 → 连接信号 → finished 后 deleteLater；
   **不要给 QThread 设 parent**——否则 Qt 会在父对象销毁时自动 delete，
   与显式 deleteLater 叠加可能 double-delete（P1-6）。

典型用法：
    worker = WorkerThread(lambda: engine.run())
    worker.succeeded.connect(self._on_done)
    worker.failed.connect(self._on_error)
    worker.finished.connect(worker.deleteLater)
    self._worker = worker
    worker.start()
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal


class WorkerThread(QThread):
    """在子线程执行 operation，成功/失败通过信号回主线程。

    operation 应是不依赖 UI 控件的纯计算/IO 函数；所有参数必须在
    主线程捕获好后通过闭包传入，禁止在 operation 里读取控件。
    """

    succeeded = Signal(object)   # 携带 operation 的返回值
    failed = Signal(str)         # 携带异常消息（中文）

    def __init__(self, operation: Callable[[], object], parent=None):
        super().__init__(parent)
        self._operation = operation

    def run(self) -> None:
        """QThread 入口：在子线程执行，异常不向外抛（避免 Qt 静默吞掉）"""
        try:
            result = self._operation()
        except Exception as exc:  # noqa: BLE001 - 子线程内必须兜住所有异常
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(result)
