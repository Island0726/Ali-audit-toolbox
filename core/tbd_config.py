# -*- coding: utf-8 -*-
"""配比表记忆管理：把用户上传的配比表复制存档，启动时供"沿用上次"使用。"""
from __future__ import annotations

import datetime
import json
import shutil
from pathlib import Path

_MEMORY_ROOT = Path.home() / ".tbd_tagger"
CONFIG_FILE_NAME = "config.json"
KIND_ACCT = "acct"          # 科目代码汇总表
KIND_INDEX = "index"        # 法人公司名称索引表
KIND_DIRS = {KIND_ACCT: "科目代码汇总表", KIND_INDEX: "法人公司名称索引表"}

# 记忆目录最多保留的份数。配比表是被审计单位的敏感财务数据，
# 不能无限堆积在 ~/.tbd_tagger/，只留最近几份供「沿用上次」使用。
MAX_REMEMBERED = 5


def get_remember_dir() -> Path:
    """记忆根目录（~/.tbd_tagger/），自动创建。"""
    _MEMORY_ROOT.mkdir(parents=True, exist_ok=True)
    return _MEMORY_ROOT


def _config_path() -> Path:
    return get_remember_dir() / CONFIG_FILE_NAME


def _load_config() -> dict:
    try:
        if _config_path().exists():
            with open(_config_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def _save_config(cfg: dict) -> None:
    try:
        with open(_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def remember_table(kind: str, src_path: Path) -> dict:
    """把配比表文件复制到记忆目录，记录文件名与上传时间，返回记录 dict。"""
    src_path = Path(src_path)
    sub = get_remember_dir() / KIND_DIRS[kind]
    sub.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = sub / f"{src_path.stem}_{stamp}{src_path.suffix}"
    shutil.copy2(src_path, dst)
    rec = {
        "file_name": src_path.name,
        "upload_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "saved_path": str(dst),
    }
    cfg = _load_config()
    cfg[kind] = rec
    _save_config(cfg)
    _prune_remembered(kind)
    return rec


def _prune_remembered(kind: str) -> None:
    """只保留最近 MAX_REMEMBERED 份，删除更旧的，避免敏感数据无限堆积。

    当前「沿用上次」正在指向的那份绝不能删，否则界面会指向一个不存在的文件。
    """
    sub = get_remember_dir() / KIND_DIRS[kind]
    if not sub.exists():
        return
    current = _load_config().get(kind, {}).get("saved_path")
    # 按修改时间从新到旧排序；时间相同则按文件名保证稳定
    files = sorted(
        (p for p in sub.glob("*") if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    for old in files[MAX_REMEMBERED:]:
        if current and str(old) == str(current):
            continue  # 保护正在使用的那份
        try:
            old.unlink()
        except OSError:
            pass  # 删不掉就跳过，不影响主流程


def get_remembered(kind: str) -> dict | None:
    cfg = _load_config()
    rec = cfg.get(kind)
    if rec and Path(rec.get("saved_path", "")).exists():
        return rec
    return None


def clear_remembered(kind: str) -> None:
    cfg = _load_config()
    cfg.pop(kind, None)
    _save_config(cfg)


def remember_last_dir(kind: str, directory: str) -> None:
    """记住某类配比表上次打开的目录（用于下次打开对话框定位）。"""
    cfg = _load_config()
    cfg.setdefault(kind, {})["last_dir"] = str(directory)
    _save_config(cfg)


def get_last_dir(kind: str) -> str:
    """取回上次打开的目录；无记忆返回空串。"""
    cfg = _load_config()
    rec = cfg.get(kind) or {}
    return str(rec.get("last_dir", ""))
