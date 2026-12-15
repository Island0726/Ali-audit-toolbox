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
    """把配比表文件复制到记忆目录，记录文件名与上传时间，返回记录 dict。

    记录里同时保存两处路径：
      - src_path  ：用户上传的**原文件路径**，界面显示用（让人认得出是哪个文件）
      - saved_path：记忆目录里的**副本路径**，程序实际读取用
    这样界面不会出现“路径变了、文件名多一串日期”的困惑。
    """
    src_path = Path(src_path)
    sub = get_remember_dir() / KIND_DIRS[kind]
    sub.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = sub / f"{src_path.stem}_{stamp}{src_path.suffix}"
    shutil.copy2(src_path, dst)
    cfg = _load_config()
    # 保留同类型的其他字段（如 last_dir 上次打开目录），
    # 之前这里直接覆盖整个 cfg[kind]，把 last_dir 冲掉了，
    # 导致老配置无法反查原文件路径
    old = cfg.get(kind) or {}
    rec = dict(old)
    rec.update({
        "file_name": src_path.name,
        "upload_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "saved_path": str(dst),
        # 记下原文件路径（用绝对路径，换目录后仍然认得出）
        # 老版本写的配置没有这一项，读取时用 .get("src_path", "") 兜底
        "src_path": str(src_path.resolve()),
    })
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
    """取回记忆记录；副本文件不存在时视为无记忆。

    老版本（2026-12-15 之前）写的配置没有 `src_path`（原文件路径），
    这里会自动尝试补全：拿原文件名去「上次打开目录」里找。
    找到就写回配置，下次启动就不用再算了；找不到就保持空串，
    界面会退回显示副本路径，不影响使用。
    """
    cfg = _load_config()
    rec = cfg.get(kind)
    if rec and Path(rec.get("saved_path", "")).exists():
        # 老版本配置没有 src_path，补一个空串，界面据此回退显示副本路径
        rec.setdefault("src_path", "")
        if not rec["src_path"]:
            found = _find_original_file(rec)
            if found:
                rec["src_path"] = found
                # 写回配置，持久化这次补全的结果
                cfg[kind] = rec
                _save_config(cfg)
        return rec
    return None


def _find_original_file(rec: dict) -> str:
    """在老配置里反查原文件路径。

    思路：老配置里有原文件名（file_name）和「上次打开的目录」（last_dir），
    把两者拼起来就是原路径。目录记不准时找不到就算了，不报错。
    """
    file_name = rec.get("file_name", "")
    last_dir = rec.get("last_dir", "")
    if not file_name or not last_dir:
        return ""
    candidate = Path(last_dir) / file_name
    try:
        if candidate.is_file():
            return str(candidate.resolve())
    except OSError:
        pass
    return ""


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
