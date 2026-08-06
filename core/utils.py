"""通用工具函数 — 跨模块共享"""
from __future__ import annotations

import os
import re
import pandas as pd


HEADER_KEYWORDS = [
    "日期", "凭证", "借", "贷", "科目", "摘要", "金额",
    "代码", "名称", "余额", "类型", "编号", "对手", "账户",
    "date", "voucher", "debit", "credit", "code", "name", "amount",
]


def smart_header_row(file_path: str, max_check: int = 15) -> int:
    """智能检测表头行：返回得分最高的行号（0-based）

    扫描前 max_check 行，每行打分 = 包含 HEADER_KEYWORDS 中任一关键词的非空 cell 数。
    最高分行作为表头；之前行视为标题/前置元数据。
    """
    try:
        raw = _read_raw(file_path, header=None)
    except Exception:
        return 0

    if raw.empty or len(raw.columns) < 2:
        return 0

    best_row = 0
    best_score = -1
    for i in range(min(len(raw), max_check)):
        score = 0
        for c in raw.iloc[i]:
            if pd.isna(c):
                continue
            s = str(c)
            for kw in HEADER_KEYWORDS:
                if kw in s:
                    score += 1
                    break
        if score > best_score:
            best_score = score
            best_row = i

    return best_row if best_score > 0 else 0


def _read_raw(file_path: str, **kwargs) -> pd.DataFrame:
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        for enc in ["utf-8", "gbk", "gb18030", "utf-8-sig"]:
            try:
                return pd.read_csv(file_path, encoding=enc, dtype=str, **kwargs)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(file_path, dtype=str, **kwargs)
    return pd.read_excel(file_path, dtype=str, **kwargs)