"""通用后台线程 WorkerThread 的行为测试。"""
from __future__ import annotations

import time

from PySide6.QtCore import QCoreApplication, QTimer

from ui._worker_base import WorkerThread


def _wait_until(predicate, timeout=5.0):
    """在事件循环里轮询，直到条件成立或超时。
    必须让事件循环转动，否则 queued 信号永远收不到。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class TestWorkerThread:
    def test_success_delivers_result(self, qapp):
        """正常执行应通过 succeeded 信号带回结果"""
        got = []
        worker = WorkerThread(lambda: 42)
        worker.succeeded.connect(got.append)
        worker.start()

        assert _wait_until(lambda: got), "应收到 succeeded 信号"
        assert got[0] == 42

    def test_failure_delivers_message(self, qapp):
        """operation 抛异常时应走 failed 信号，而不是让线程崩溃"""
        got = []

        def boom():
            raise ValueError("读取失败：文件损坏")

        worker = WorkerThread(boom)
        worker.failed.connect(got.append)
        worker.start()

        assert _wait_until(lambda: got), "应收到 failed 信号"
        assert "读取失败" in got[0]

    def test_result_is_thread_safe_via_signal(self, qapp):
        """结果必须经信号回主线程：断言回调在主线程执行"""
        import threading
        main_thread = threading.current_thread()
        seen = []

        worker = WorkerThread(lambda: "ok")

        def on_ok(_value):
            seen.append(threading.current_thread())

        worker.succeeded.connect(on_ok)
        worker.start()

        assert _wait_until(lambda: seen)
        assert seen[0] is main_thread, "结果回调必须在主线程，否则操作控件会崩溃"

    def test_worker_has_no_parent_by_default(self, qapp):
        """默认不设 parent，避免与 deleteLater 叠加导致 double-delete"""
        worker = WorkerThread(lambda: None)
        assert worker.parent() is None

    def test_finished_signal_emitted(self, qapp):
        """finished 必须发出，供调用方 deleteLater"""
        done = []
        worker = WorkerThread(lambda: 1)
        worker.finished.connect(lambda: done.append(True))
        worker.start()

        assert _wait_until(lambda: done)

    def test_long_running_operation_does_not_block_main_thread(self, qapp):
        """耗时操作不应阻塞主线程：worker 运行期间主线程仍能处理事件"""
        ticks = []

        def slow():
            time.sleep(0.3)
            return "done"

        worker = WorkerThread(slow)
        worker.start()

        # 主线程立刻放一个定时器，如果主线程被阻塞，这个定时器不会触发
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(50)

        assert _wait_until(lambda: ticks), "主线程在 worker 运行期间仍应能处理事件"
        assert _wait_until(lambda: not worker.isRunning())
