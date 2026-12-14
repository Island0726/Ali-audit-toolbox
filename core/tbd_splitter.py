# -*- coding: utf-8 -*-
"""拆分/合并核心：按法人公司拆（并）打标后数据（提取自 notebook Cell 1，改为索引表驱动）。

两种模式：
1. 传了索引表 → 按「法人公司代码」分组合并。同一法人公司下的各分公司
   （公司代码不同、法人公司代码相同）合进同一个文件，文件名带项目负责人。
2. 没传索引表 → 按「公司代码」拆开，每家公司一个文件，不合并。

两种模式都不会往数据里插「项目负责人」列（负责人只体现在文件夹名和文件名上），
并且都会做行数守恒校验，防止静默丢数据。
"""
from __future__ import annotations

import threading
from pathlib import Path

import pandas as pd

from core.tbd_tagger import TaggerError

REQUIRED_COLS = ["公司代码", "法人公司代码", "法人公司名称", "项目负责人"]


def split_by_company(tagged_csv, index_table_path, project_period,
                     output_dir, log=None, progress=None, stop_event=None):
    """
    按法人公司拆分/合并打标后 CSV。

    tagged_csv       : 打标后 TBD CSV 路径（tag_tbd 的输出）
    index_table_path : 法人公司名称索引表 xlsx（4 列：公司代码、法人公司代码、法人公司名称、项目负责人）；
                       传 None 则不合并，按公司代码拆分
    project_period   : 项目周期（如 "202513-4"）
    output_dir       : 输出目录（自动创建「按公司拆分_CSV」「按公司拆分_XLSX」子目录；
                        传了索引表时，里面再按「项目负责人」建一层文件夹存放该负责人的文件）

    分组规则：
      - 有索引表：按「法人公司代码」分组，同一法人公司下的分公司合进同一个文件；
        文件名 = 法人公司代码_法人公司名称_期间
      - 无索引表：按「公司代码」分组，每家公司一个文件；
        文件名 = 公司代码_法人公司名称_期间

    文件名不带项目负责人：负责人已经单独建文件夹体现了，再塞进文件名属于重复，
    且负责人换岗改名时文件名会跟着变。

    「法人公司名称」列：传了索引表时按索引表改写（方案 B），
    即每行的名称改成该行公司代码对应的索引表名称；无索引表时保持原样。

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

    # 2. 读索引表并校验 4 列（没传索引表就跳过这一步，走「按公司代码拆」模式）
    code_to_info: dict[str, tuple[str, str, str]] = {}
    code_to_name: dict[str, str] = {}      # 公司代码 → 法人公司名称（用于改写数据列）
    use_index = index_table_path is not None
    if use_index:
        progress(15, "正在读取法人公司名称索引表...")
        try:
            index_df = pd.read_excel(index_table_path, dtype=str)
        except Exception as e:
            raise TaggerError(f"读取索引表失败：{e}") from e
        missing = [c for c in REQUIRED_COLS if c not in index_df.columns]
        if missing:
            raise TaggerError(f"索引表缺少必需列：{missing}（需要 4 列：公司代码、法人公司代码、法人公司名称、项目负责人）")
        # 索引表每行：公司代码 → (法人公司代码, 法人公司名称, 项目负责人)
        code_to_info = {
            str(code).strip(): (str(fc).strip(), str(fname).strip(), str(mgr).strip())
            for code, fc, fname, mgr in zip(
                index_df["公司代码"], index_df["法人公司代码"],
                index_df["法人公司名称"], index_df["项目负责人"],
            )
        }
        code_to_name = {code: info[1] for code, info in code_to_info.items()}

    # 3. 匹配与分组
    df["_公司代码_str"] = df["公司代码"].astype(str).str.strip()
    if use_index:
        progress(30, "正在按公司代码匹配索引表...")
        matched = df["_公司代码_str"].isin(code_to_info)
        unmatched_codes = sorted(df.loc[~matched, "_公司代码_str"].unique())
        if unmatched_codes:
            shown = unmatched_codes[:10]
            log(f"[警告] {len(unmatched_codes)} 个公司代码在索引表中未找到，已跳过：{shown}{'...' if len(unmatched_codes) > 10 else ''}")
        df = df[matched].copy()
        # 分组键：法人公司代码（同一法人下的分公司合进同一个文件）
        df["_法人公司代码"] = df["_公司代码_str"].map(lambda c: code_to_info[c][0])
    else:
        progress(30, "未提供索引表，按公司代码拆分...")
        # 分组键：公司代码本身（每家公司一个文件，不合并）
        df["_法人公司代码"] = df["_公司代码_str"]

    # 3.5 改写「法人公司名称」列（方案 B）：按索引表把每行改成对应的名称
    if use_index and "法人公司名称" in df.columns:
        df["法人公司名称"] = df["_公司代码_str"].map(code_to_name)

    # 4. 分组输出
    from core.utils import safe_name as _safe
    excel_max_rows = 1048576
    files = []
    grouped = list(df.groupby("_法人公司代码", sort=False))
    total = len(grouped)
    # 先算出每个分组对应的文件名，提前检查重名——避免同名文件互相覆盖丢数据
    plan: list[tuple[str, str, str, str, pd.DataFrame]] = []
    for legal_code, group in grouped:
        if use_index:
            # 法人公司的名称取「母公司自己那一行」的名称（公司代码 = 法人公司代码），
            # 这样合并出来的文件不会带「北京分公司」这种分公司后缀
            legal_name = code_to_info.get(legal_code, (legal_code, "", ""))[1]
            if not legal_name:
                # 索引表里没有「公司代码 = 法人公司代码」的母公司行，
                # 退而用该法人下第一家公司的名称
                legal_name = code_to_name.get(group["_公司代码_str"].iloc[0], legal_code)
            managers = {code_to_info[c][2] for c in group["_公司代码_str"].unique()}
            manager = sorted(managers)[0] if managers else "未分配负责人"
            # 文件名不带负责人：负责人已经单独建文件夹体现了，
            # 再塞进文件名属于重复，而且负责人换岗改名时文件名会跟着变
            file_name = _safe(f"{legal_code}_{legal_name}_{project_period}")
        else:
            # 无索引表：法人公司代码即公司代码，名称用数据里的「法人公司名称」
            legal_name = ""
            if "法人公司名称" in group.columns:
                legal_name = str(group["法人公司名称"].iloc[0])
            manager = ""
            file_name = _safe(f"{legal_code}_{legal_name}_{project_period}")
        plan.append((legal_code, legal_name, manager, file_name, group))

    # 重名检查：同一批文件里出现同名就报错中止，而不是静默覆盖
    name_counts: dict[str, int] = {}
    for _, _, _, file_name, _ in plan:
        name_counts[file_name] = name_counts.get(file_name, 0) + 1
    dup_names = {n: c for n, c in name_counts.items() if c > 1}
    if dup_names:
        detail = "、".join(f"{n}（{c} 个）" for n, c in list(dup_names.items())[:5])
        raise TaggerError(
            f"拆分文件名重复，已中止以防文件互相覆盖丢数据：{detail}。"
            "请检查索引表里同一法人公司的「法人公司代码」是否一致。"
        )

    for i, (_legal_code, _legal_name, manager, file_name, group) in enumerate(plan):
        if stop_event.is_set():
            raise TaggerError("用户已请求停止")
        group = group.drop(columns=["_公司代码_str", "_法人公司代码"])
        # 不往数据里插"项目负责人"列：负责人改用文件夹和文件名体现归属，
        # 这样拆分后的数据列与原始 TBD 完全一致，交付给对方时无需删列
        if use_index:
            # 负责人单独建文件夹存放（同一负责人的多家公司共用一个文件夹）
            # 文件夹名也要消毒，防止负责人姓名里的 / : * 等字符把文件写到别处
            manager_dir_name = _safe(manager, "未分配负责人")
            csv_dir = csv_out / manager_dir_name
            xlsx_dir = xlsx_out / manager_dir_name
            csv_dir.mkdir(parents=True, exist_ok=True)
            xlsx_dir.mkdir(parents=True, exist_ok=True)
        else:
            # 没索引表就无从得知负责人，不建负责人子文件夹
            csv_dir = csv_out
            xlsx_dir = xlsx_out
        csv_file = csv_dir / f"{file_name}.csv"
        # 原子写：先写临时文件再替换，中途强制退出不会留下损坏的半成品底稿
        from core.utils import write_dataframe_atomic
        write_dataframe_atomic(group, csv_file, encoding="utf-8-sig")
        files.append(csv_file)
        if len(group) < excel_max_rows:
            xlsx_file = xlsx_dir / f"{file_name}.xlsx"
            write_dataframe_atomic(group, xlsx_file)
            files.append(xlsx_file)
        else:
            log(f"[警告] {file_name} 行数 {len(group)} 超过 Excel 上限，跳过 XLSX")
        progress(30 + int(70 * (i + 1) / max(total, 1)), f"拆分中... ({i + 1}/{total})")

    # 5. 行数守恒校验：拿实际写入磁盘的文件重新数一遍，
    #    与参与拆分的行数比对，防止同名覆盖等原因造成静默丢数据
    if files:
        actual_rows = 0
        for f in files:
            if f.suffix.lower() == ".csv":
                try:
                    actual_rows += len(pd.read_csv(f, dtype=str, low_memory=False))
                except Exception as e:
                    raise TaggerError(f"行数校验失败：读取产出文件出错：{e}") from e
        if actual_rows != len(df):
            raise TaggerError(
                f"行数校验失败：产出文件实际合计 {actual_rows} 行，与参与拆分的 {len(df)} 行不一致，"
                "已中止以防丢数据。"
            )
        log(f"[信息] 行数校验通过：产出合计 {actual_rows} 行，与源数据一致")

    progress(100, "拆分完成！")
    return files
