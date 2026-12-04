# -*- coding: utf-8 -*-
"""拆分核心：按法人公司拆分打标后数据（提取自 notebook Cell 1，改为索引表驱动）。"""
from __future__ import annotations

import threading
from pathlib import Path

import pandas as pd

from core.tbd_tagger import TaggerError

REQUIRED_COLS = ["公司代码", "法人公司代码", "法人公司名称", "项目负责人"]


def split_by_company(tagged_csv, index_table_path, project_period,
                     output_dir, log=None, progress=None, stop_event=None):
    """
    按法人公司拆分打标后 CSV（索引表驱动，按公司代码匹配）。

    tagged_csv       : 打标后 TBD CSV 路径（tag_tbd 的输出）
    index_table_path : 法人公司名称索引表 xlsx（4 列：公司代码、法人公司代码、法人公司名称、项目负责人）
    project_period   : 项目周期（如 "202513-4"）
    output_dir       : 输出目录（自动创建「按公司拆分_CSV」「按公司拆分_XLSX」子目录）

    返回生成的文件路径列表；失败抛 TaggerError（中文消息）。
    """
    log = log or (lambda msg: None)
    progress = progress or (lambda pct, msg: None)
    stop_event = stop_event or threading.Event()
    output_dir = Path(output_dir)
    csv_out = output_dir / "按公司拆分_CSV"
    xlsx_out = output_dir / "按公司拆分_XLSX"
    csv_out.mkdir(parents=True, exist_ok=True)
    xlsx_out.mkdir(parents=True, exist_ok=True)

    # 1. 读打标后 CSV
    progress(5, "正在读取打标数据...")
    try:
        df = pd.read_csv(tagged_csv, dtype={"法人公司名称": str, "会计科目代码": str,
                                            "报表科目": str, "公司代码": str}, low_memory=False)
    except Exception as e:
        raise TaggerError(f"读取打标数据失败：{e}") from e
    if "公司代码" not in df.columns:
        raise TaggerError("打标数据中缺少'公司代码'列，无法按索引表拆分")
    log(f"[信息] 读取打标数据完成，共 {len(df)} 行")

    # 2. 读索引表并校验 4 列
    progress(15, "正在读取法人公司名称索引表...")
    try:
        index_df = pd.read_excel(index_table_path, dtype=str)
    except Exception as e:
        raise TaggerError(f"读取索引表失败：{e}") from e
    missing = [c for c in REQUIRED_COLS if c not in index_df.columns]
    if missing:
        raise TaggerError(f"索引表缺少必需列：{missing}（需要 4 列：公司代码、法人公司代码、法人公司名称、项目负责人）")

    # 3. 匹配与分组：按公司代码匹配
    progress(30, "正在按公司代码匹配索引表...")
    code_to_info = dict(zip(index_df["公司代码"].astype(str).str.strip(),
                            zip(index_df["法人公司代码"].astype(str),
                                index_df["法人公司名称"].astype(str),
                                index_df["项目负责人"].astype(str))))
    df["_公司代码_str"] = df["公司代码"].astype(str).str.strip()
    matched = df["_公司代码_str"].isin(code_to_info)
    unmatched_codes = sorted(df.loc[~matched, "_公司代码_str"].unique())
    if unmatched_codes:
        shown = unmatched_codes[:10]
        log(f"[警告] {len(unmatched_codes)} 个公司代码在索引表中未找到，已跳过：{shown}{'...' if len(unmatched_codes) > 10 else ''}")
    df = df[matched].copy()

    # 4. 分组输出
    excel_max_rows = 1048576
    files = []
    total = df["_公司代码_str"].nunique()
    for i, (code, group) in enumerate(df.groupby("_公司代码_str")):
        if stop_event.is_set():
            raise TaggerError("用户已请求停止")
        fcode, fname, manager = code_to_info[code]
        group = group.drop(columns=["_公司代码_str"])
        group.insert(0, "项目负责人", manager)
        from core.utils import safe_name as _safe
        safe_name = _safe(f"{fcode}_{fname}_{project_period}")
        csv_file = csv_out / f"{safe_name}.csv"
        # 原子写：先写临时文件再替换，中途强制退出不会留下损坏的半成品底稿
        from core.utils import write_dataframe_atomic
        write_dataframe_atomic(group, csv_file, encoding="utf-8-sig")
        files.append(csv_file)
        if len(group) < excel_max_rows:
            xlsx_file = xlsx_out / f"{safe_name}.xlsx"
            write_dataframe_atomic(group, xlsx_file)
            files.append(xlsx_file)
        else:
            log(f"[警告] {safe_name} 行数 {len(group)} 超过 Excel 上限，跳过 XLSX")
        progress(30 + int(70 * (i + 1) / max(total, 1)), f"拆分中... ({i + 1}/{total})")

    progress(100, "拆分完成！")
    return files
