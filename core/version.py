"""应用版本号读取（纯逻辑，零 UI 依赖）。

版本号统一放在 core/VERSION 文件里，由本模块读取。
界面层（ui/）与打包脚本都从这里取，避免多处硬编码不一致。
"""
from __future__ import annotations

from pathlib import Path

# 读不到 VERSION 文件时的回退版本（应与 core/VERSION 保持一致）
FALLBACK_VERSION = "1.2.0"


def get_version() -> str:
    """读取 core/VERSION 的内容作为版本号；读不到用回退值。"""
    try:
        return Path(__file__).with_name("VERSION").read_text(encoding="utf-8").strip()
    except Exception:
        return FALLBACK_VERSION


APP_VERSION = get_version()
