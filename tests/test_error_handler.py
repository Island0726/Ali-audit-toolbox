"""P2-4：全局异常兜底与错误日志测试。"""
from __future__ import annotations

import sys

from core.error_handler import install_excepthook, write_error_log


def _make_exc():
    """制造一组真实的 exc_type/exc_value/exc_tb"""
    try:
        raise ValueError("模拟崩溃：无法读取底稿")
    except ValueError:
        return sys.exc_info()


class TestWriteErrorLog:
    def test_creates_log_file(self, tmp_path):
        """应生成日志文件"""
        path = tmp_path / "error.log"
        exc = _make_exc()
        result = write_error_log(*exc, log_path=path)
        assert result.exists()

    def test_log_contains_exception_info(self, tmp_path):
        """日志应含异常类型、消息与堆栈，便于定位"""
        path = tmp_path / "error.log"
        write_error_log(*_make_exc(), log_path=path)
        content = path.read_text(encoding="utf-8")
        assert "ValueError" in content
        assert "模拟崩溃" in content
        assert "Traceback" in content

    def test_appends_not_overwrites(self, tmp_path):
        """多次异常应追加，不能覆盖历史日志"""
        path = tmp_path / "error.log"
        write_error_log(*_make_exc(), log_path=path)
        write_error_log(*_make_exc(), log_path=path)
        content = path.read_text(encoding="utf-8")
        assert content.count("未捕获异常") == 2

    def test_creates_parent_dirs(self, tmp_path):
        """日志目录不存在时应自动创建"""
        path = tmp_path / "深层" / "目录" / "error.log"
        write_error_log(*_make_exc(), log_path=path)
        assert path.exists()


class TestInstallExcepthook:
    def test_installs_hook(self, tmp_path):
        """安装后 sys.excepthook 应被替换"""
        original = sys.excepthook
        try:
            install_excepthook(log_path=tmp_path / "e.log")
            assert sys.excepthook is not original
        finally:
            sys.excepthook = original

    def test_hook_writes_log_and_chains(self, tmp_path):
        """钩子应先写日志，再调用原处理器"""
        path = tmp_path / "e.log"
        original = sys.excepthook
        called = []

        def fake_previous(exc_type, exc_value, exc_tb):
            called.append(True)

        sys.excepthook = fake_previous
        try:
            install_excepthook(log_path=path)
            sys.excepthook(*_make_exc())
            assert path.exists(), "钩子应写日志"
            assert called, "钩子应调用原处理器，保持默认崩溃行为"
        finally:
            sys.excepthook = original

    def test_hook_survives_log_failure(self, tmp_path):
        """日志写入失败时不能掩盖原始异常（钩子不应再抛错）"""
        original = sys.excepthook
        called = []

        def fake_previous(exc_type, exc_value, exc_tb):
            called.append(True)

        sys.excepthook = fake_previous
        try:
            # 用一个非法路径（目录名是已存在的文件）让写日志失败
            blocker = tmp_path / "blocker"
            blocker.write_text("x")
            install_excepthook(log_path=blocker / "sub" / "e.log")
            sys.excepthook(*_make_exc())  # 不应抛异常
            assert called
        finally:
            sys.excepthook = original
