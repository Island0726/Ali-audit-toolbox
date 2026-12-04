"""P0-3：TBD 打标的工作线程不得读取 UI 控件。

背景：`core/tbd_app.py` 的 `_run` 在 `threading.Thread` 的 worker 内调用
`self.standard_combo.currentText()`。跨线程读 Qt 控件是未定义行为，
且在主线程读完（用于日志）到 worker 真正执行之间，用户切换下拉框会导致
日志口径与实际打标口径不一致——打标错了不报错，产出错误底稿。
"""
from __future__ import annotations

import inspect


def _worker_source():
    """取 `_run` 中 `def worker():` 之后的源码（即真正跑在子线程的部分）"""
    from ui.tbd_app_widget import TBDMainWidget
    src = inspect.getsource(TBDMainWidget._run)
    assert "def worker():" in src, "_run 结构变化，请同步更新本测试"
    return src.split("def worker():", 1)[1]

class TestWorkerDoesNotTouchWidgets:
    def test_worker_does_not_read_standard_combo(self, qapp):
        """worker 子线程内不得出现 standard_combo 控件读取"""
        body = _worker_source()
        assert "standard_combo" not in body, (
            "worker 线程仍在读取 standard_combo 控件，存在跨线程访问风险"
        )

    def test_standard_captured_before_thread_start(self, qapp):
        """报表口径 standard 必须在线程启动前（主线程）捕获"""
        from ui.tbd_app_widget import TBDMainWidget
        src = inspect.getsource(TBDMainWidget._run)
        before_worker = src.split("def worker():", 1)[0]
        assert "standard" in before_worker, (
            "standard 未在主线程预先读取，worker 仍可能去摸控件"
        )

    def test_worker_does_not_touch_other_combos(self, qapp):
        """worker 内不得读取任何 QComboBox / 文本框控件"""
        body = _worker_source()
        for widget in ("standard_combo", "sector_name", "project_period",
                       "split_check", "output_dir_edit"):
            # 控件本身不应出现在 worker 里；但闭包变量名 files/sector/period 是允许的值快照
            assert f"self.{widget}" not in body, (
                f"worker 线程仍在读取控件 self.{widget}"
            )
