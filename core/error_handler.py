"""全局异常兜底与错误日志。

P2-4：此前程序没有 sys.excepthook，也没有日志文件。
审计人员遇到崩溃时无任何痕迹可报障，问题无法复现定位。

这里把未捕获异常写入本地日志文件，再交还给系统默认处理器。
日志只记录异常类型/消息/堆栈，不主动写入金额、单位名等业务数据。
"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path


def default_log_path() -> Path:
    """日志路径：macOS 放 ~/Library/Logs，其他平台放家目录下同名目录"""
    return Path.home() / "Library" / "Logs" / "审计九部小工具" / "error.log"


def write_error_log(exc_type, exc_value, exc_tb, log_path: Path | None = None) -> Path:
    """把一次未捕获异常追加写入日志文件，返回日志路径。

    参数:
        exc_type / exc_value / exc_tb: 来自 sys.excepthook 的三个参数
        log_path: 可指定日志路径（测试用）；None 用默认路径
    """
    path = log_path or default_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n{'=' * 60}\n[{stamp}] 未捕获异常\n{lines}\n")
    return path


def install_excepthook(log_path: Path | None = None) -> None:
    """安装全局异常钩子：先记日志，再调用系统默认处理器（保持原有崩溃行为）。"""
    previous_hook = sys.excepthook

    def hook(exc_type, exc_value, exc_tb):
        try:
            write_error_log(exc_type, exc_value, exc_tb, log_path)
        except Exception:
            pass  # 记日志本身失败不能再抛异常，否则会掩盖原始错误
        previous_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = hook
