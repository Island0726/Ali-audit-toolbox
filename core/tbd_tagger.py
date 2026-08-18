# -*- coding: utf-8 -*-
"""打标核心：TBD 数据清洗与打标（提取自 notebook Cell 0）。零界面依赖。"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from core.utils import detect_tbd_header_row


class TaggerError(Exception):
    """业务校验/处理错误，message 为中文，可直接展示给用户。"""


# 税务四费口径：销售/管理/研发/财务费用
FOUR_FEES = ["销售费用", "管理费用", "研发费用", "财务费用"]


def filter_four_fees(df: pd.DataFrame) -> pd.DataFrame:
    """筛选税务四费表数据：BS/PL = PL 且 打标 ∈ 四费口径。"""
    return df[
        (df["BS/PL"] == "PL") & df["打标"].isin(FOUR_FEES)
    ].copy()


# 打标后TBD 中必须保证文本格式的代码列（避免 Excel 打开时被转成数值、丢失前导零）
TEXT_CODE_COLS = [
    "预算部门代码", "受益部门代码", "区域代码", "会计科目代码", "明细代码",
    "往来代码", "项目代码", "产品代码", "行业代码", "专账段代码", "备用2代码",
]


def save_tagged_xlsx(df: pd.DataFrame, output_path, log=None) -> Path:
    """保存打标后TBD 为 xlsx，代码列强制文本格式（number_format='@'）。

    保证 Excel 打开时：前导零不丢、长数字不变科学计数法。
    """
    log = log or (lambda msg: None)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    # 先确保代码列是字符串（NaN 填空），避免写入后变数值
    df_out = df.copy()
    for col in TEXT_CODE_COLS:
        if col in df_out.columns:
            df_out[col] = df_out[col].fillna("").astype(str)
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df_out.to_excel(writer, index=False)
        ws = writer.sheets["Sheet1"]
        header = {c.value: idx for idx, c in enumerate(ws[1], start=1)}
        for col in TEXT_CODE_COLS:
            idx = header.get(col)
            if idx is None:
                continue
            for row in range(2, ws.max_row + 1):
                ws.cell(row=row, column=idx).number_format = "@"
    log(f"[完成] 打标后TBD（文本格式）：{out}")
    return out


# 税务四费表行维度字段（7 个字段唯一组合，避免重复行）
TAX_FEE_ROW_FIELDS = [
    "法人公司名称", "公司代码", "会计科目代码", "会计科目描述",
    "财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数",
]

# 税务四费表列顺序（每个费用类型 4 列）
TAX_FEE_COL_ORDER = [
    "销售费用_小计", "销售费用_无据支出", "销售费用_调整数", "销售费用_审定数",
    "管理费用_小计", "管理费用_无据支出", "管理费用_调整数", "管理费用_审定数",
    "研发费用_小计", "研发费用_无据支出", "研发费用_调整数", "研发费用_审定数",
    "财务费用_小计", "财务费用_无据支出", "财务费用_调整数", "财务费用_审定数",
]


def build_tax_fee_report(df: pd.DataFrame) -> pd.DataFrame:
    """从打标后数据生成税务四费表透视 DataFrame（筛选+透视+小计+列序）。

    输入需含：打标、BS/PL、本币发生净额(借-贷)、专账段描述及行维度字段。
    """
    df_四费 = filter_four_fees(df)

    # 行维度字段：缺失则补空列，NaN 填 ""
    for field in TAX_FEE_ROW_FIELDS:
        if field not in df_四费.columns:
            df_四费[field] = ""
        else:
            df_四费[field] = df_四费[field].fillna("")

    # 透视表：行=7字段，列=打标×专账段描述，值=本币发生净额
    pivot = df_四费.pivot_table(
        values="本币发生净额(借-贷)",
        index=TAX_FEE_ROW_FIELDS,
        columns=["打标", "专账段描述"],
        aggfunc="sum",
        fill_value=0,
    )

    # 小计：每个四费分类下所有专账段描述之和
    for mark in pivot.columns.levels[0]:
        mark_cols = pivot.columns[pivot.columns.get_level_values(0) == mark]
        pivot[(mark, "小计")] = pivot[mark_cols].sum(axis=1)

    # 合计：所有分类总合计
    pivot["合计"] = pivot.sum(axis=1)
    pivot.reset_index(inplace=True)

    # 列名扁平化："销售费用_无据支出"
    pivot.columns = ["_".join(map(str, col)).strip("_") for col in pivot.columns]

    # 删除 "_默认值" 列（专账段描述为空的透视列）
    pivot = pivot.drop(columns=[c for c in pivot.columns if "_默认值" in c], errors="ignore")

    # 固定列序：不存在的列补空
    for col in TAX_FEE_COL_ORDER:
        if col not in pivot.columns:
            pivot[col] = ""
    pivot = pivot[TAX_FEE_ROW_FIELDS + TAX_FEE_COL_ORDER]
    return pivot


def save_tax_fee_report(pivot_df: pd.DataFrame, output_path, log=None) -> Path:
    """保存税务四费表 xlsx，并为审定数列写入公式：审定数 = 小计 + 调整数。"""
    log = log or (lambda msg: None)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pivot_df.to_excel(out, index=False, engine="openpyxl")

    wb = load_workbook(out)
    ws = wb.active
    col_index_map = {cell.value: cell.column_letter for cell in ws[1]}

    for fee in FOUR_FEES:
        subtotal_col = f"{fee}_小计"
        adjust_col = f"{fee}_调整数"
        approved_col = f"{fee}_审定数"
        if subtotal_col not in col_index_map or adjust_col not in col_index_map or approved_col not in col_index_map:
            log(f"[警告] {fee}的必要列不完整，跳过公式设置")
            continue
        subtotal_letter = col_index_map[subtotal_col]
        adjust_letter = col_index_map[adjust_col]
        approved_letter = col_index_map[approved_col]
        for row in range(2, ws.max_row + 1):
            ws[f"{approved_letter}{row}"].value = f"={subtotal_letter}{row}+{adjust_letter}{row}"

    wb.save(out)
    wb.close()
    log(f"[完成] 税务四费表（含公式）：{out}")
    return out


def tag_tbd(data_files, acct_table_path, sector_name, project_period,
            output_dir, log=None, progress=None, stop_event=None,
            standard: str = "新准则"):
    """
    核心打标流程（与 notebook Cell 0 逻辑一致）。

    data_files      : TBD xlsx 文件列表
    acct_table_path : 科目代码汇总表 xlsx（含「科目代码汇总」「税审披露表」两个 sheet）
    sector_name     : 行业名称（如"天猫校园"）
    project_period  : 项目周期（如 "202513-4"）
    output_dir      : 输出目录（自动创建）
    standard        : 报表科目口径 "新准则"/"旧制度"，决定用 C/D 列
                      （"报表科目-新准则" / "报表科目-旧制度"）

    返回 {"tagged_csv": Path, "pl_report": Path, "tax_fee_report": Path}；
    失败抛 TaggerError（中文消息）。
    """
    log = log or (lambda msg: None)
    progress = progress or (lambda pct, msg: None)
    stop_event = stop_event or threading.Event()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    progress(5, "正在读取科目代码表...")

    # ---------------------- 读取科目代码表（增加数据校验，提前规避风险） ----------------------
    try:
        # 读取"科目代码汇总"sheet：用于映射报表科目（按口径选列）
        acct_accounting = pd.read_excel(
            acct_table_path,
            dtype={"会计科目代码": str},  # 强制转为字符串，避免前导零丢失（如"000123"变"123"）
            sheet_name="科目代码汇总"
        )
        # 读取"税审披露表"sheet：用于映射税务报表相关字段
        acct_tax = pd.read_excel(
            acct_table_path,
            dtype={"会计科目代码": str},
            sheet_name="税审披露表"
        )

        # 校验关键列是否存在："会计科目代码"是映射核心，缺失则无法后续处理
        for df, sheet_name in [(acct_accounting, "科目代码汇总"), (acct_tax, "税审披露表")]:
            if "会计科目代码" not in df.columns:
                raise ValueError(f"sheet《{sheet_name}》中缺少核心列'会计科目代码'，请检查文件格式")

        # 报表科目列：按口径选择（新准则→C列，旧制度→D列）；兼容旧表仅含"报表科目"
        standard_col = {
            "新准则": "报表科目-新准则",
            "旧制度": "报表科目-旧制度",
        }.get(standard)
        if standard_col in acct_accounting.columns:
            report_col = standard_col
        elif "报表科目" in acct_accounting.columns:
            report_col = "报表科目"  # 旧格式表（仅一列报表科目）回退
        else:
            raise ValueError(f"sheet《科目代码汇总》缺少报表科目列：需含'{standard_col}'（或旧格式'报表科目'），请检查文件格式")
        # 统一重命名为"报表科目"，后续逻辑不变
        if report_col != "报表科目":
            acct_accounting = acct_accounting.rename(columns={report_col: "报表科目"})

        # 校验科目代码唯一性：重复代码会导致映射歧义（同一代码对应多个名称）
        if acct_accounting["会计科目代码"].duplicated().any():
            raise ValueError("sheet《科目代码汇总》中'会计科目代码'存在重复值，请先去重")
        if acct_tax["会计科目代码"].duplicated().any():
            raise ValueError("sheet《税审披露表》中'会计科目代码'存在重复值，请先去重")

    except Exception as e:
        raise TaggerError(f"读取科目代码表失败：{e}") from e

    progress(10, "正在读取原始 TBD 文件...")

    # ---------------------- 批量读取 Excel 数据文件（优化读取效率与容错性） ----------------------
    file_paths = [Path(f) for f in data_files]
    if not file_paths:
        raise TaggerError("未提供任何 TBD 数据文件")

    # 批量读取：先收集所有有效DataFrame，最后统一合并（比循环中逐次concat效率高）
    dfs = []
    for file in file_paths:
        if stop_event.is_set():
            raise TaggerError("用户已请求停止，终止处理")
        try:
            # 自动识别表头行（原文件表头可能在第一行或第三行等，不固定）
            header_row = detect_tbd_header_row(file)
            df = pd.read_excel(
                file,
                header=header_row,  # 0-based 行号：0=第1行，2=第3行
                dtype=str,  # 先统一按字符串读取，避免数值列提前转换导致格式问题
                parse_dates=False,  # 不自动解析日期（避免"期间"列被误判为日期）
                engine="openpyxl"  # 读取.xlsx文件的专用引擎，兼容性更好
            )
            # 新增"数据来源文件"列：记录每条数据的原始文件，便于后续排查数据问题
            df["数据来源文件"] = file.name
            dfs.append(df)
        except Exception as e:
            log(f"[警告] 读取文件【{file.name}】失败：{e}，该文件将跳过处理")

    # 校验是否有有效数据：无有效文件则终止
    if not dfs:
        raise TaggerError("没有成功读取任何数据文件，请检查文件格式")

    # 合并所有数据：ignore_index=True重置索引，避免重复索引问题
    merged_data = pd.concat(dfs, ignore_index=True)
    log(f"[信息] 合并完成，共 {len(merged_data)} 行数据")

    progress(20, "正在校验数据列...")

    # ---------------------- 关键列校验（确保数据完整性，避免后续逻辑报错） ----------------------
    # 定义后续处理必需的核心列：缺少则无法完成打标、统计等操作
    required_cols = [
        "会计科目代码", "项目描述", "公司描述", "明细代码", "受益部门代码", "日记帐行号",
        "原币借项发生额", "原币贷项发生额", "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)",
        "会计科目描述", "专账段描述", "期间",
    ]
    # 检查缺失列
    missing_cols = [col for col in required_cols if col not in merged_data.columns]
    if missing_cols:
        raise TaggerError(f"合并后的数据缺少必需列：{missing_cols}，请检查原始文件的列名是否一致")

    progress(30, "正在执行打标逻辑...")

    # ---------------------- 核心数据处理逻辑（按业务规则打标、分类、映射） ----------------------
    # 1. 新增"BS/PL"列：区分资产负债表（BS）、利润表（PL）数据
    # 条件1：科目代码以"6"开头 + 项目描述含"总账专用审计调整" → 上年PL（上年利润表调整数据）
    cond1 = (merged_data["会计科目代码"].str[0] == "6") & merged_data["项目描述"].str.contains("总账专用审计调整", na=False)
    # 条件2：科目代码以"6"开头（不满足条件1）→ PL（本年利润表数据）；其他 → BS（资产负债表数据）
    cond2 = merged_data["会计科目代码"].str[0] == "6"
    merged_data["BS/PL"] = np.where(cond1, "上年PL", np.where(cond2, "PL", "BS"))

    # 2. 新增"法人公司名称"列：从"公司描述"中提取（兼容无"有限公司"的特殊情况）
    # 正则匹配以"有限公司"结尾的公司名，匹配不到则保留原始"公司描述"
    merged_data["法人公司名称"] = merged_data["公司描述"].str.extract(r"(.*?有限公司)", expand=False).fillna(merged_data["公司描述"])

    # 3. 初始化分类列：避免后续赋值时因列不存在报错
    merged_data["打标"] = ""  # 最终分类标签（报表科目/费用分类/研发费用）
    merged_data["费用分类"] = ""  # 临时列：用于区分税金及附加、销售费用、管理费用

    # 4. 费用分类：划分税金及附加、销售费用、管理费用（按科目代码+部门代码规则）
    # 税金及附加：明细代码前6位为"PCFX01"，或科目代码前8位为指定值
    tax_cond1 = merged_data["明细代码"].str[:6] == "PCFX01"
    tax_cond2 = merged_data["会计科目代码"].str[:8].isin(["66012001", "66010903", "66011602"])
    merged_data.loc[tax_cond1 | tax_cond2, "费用分类"] = "税金及附加"

    # 销售费用：指定6位科目代码 + 受益部门代码结尾为"1"，或指定8位科目代码 + 部门结尾"1"，或指定6位科目代码
    sale_cond1 = merged_data["会计科目代码"].str[:6].isin(["660101", "660102", "660103", "660104", "660105", "660106", "660107"])
    sale_cond1 &= merged_data["受益部门代码"].str[-1] == "1"  # 部门代码结尾"1"表示销售相关部门
    sale_cond2 = merged_data["会计科目代码"].str[:8].isin(["66010805", "66010806"]) & (merged_data["受益部门代码"].str[-1] == "1")
    sale_cond3 = merged_data["会计科目代码"].str[:6] == "660113"
    merged_data.loc[sale_cond1 | sale_cond2 | sale_cond3, "费用分类"] = "销售费用"

    # 管理费用：指定6位科目代码，或科目代码以"6601"开头且未被分类为其他费用
    mgmt_cond1 = merged_data["会计科目代码"].str[:6] == "670104"
    mgmt_cond2 = (merged_data["会计科目代码"].str[:4] == "6601") & (~merged_data["费用分类"].isin(["税金及附加", "销售费用"]))
    merged_data.loc[mgmt_cond1 | mgmt_cond2, "费用分类"] = "管理费用"

    progress(40, "正在判断研发费用...")

    # 5. 新增"是否研发费用"列：按科目代码+部门代码规则判断（部门结尾"3"为研发部门）
    # 定义研发相关的科目代码（6位、8位、排除项）
    codes_six = ["640101", "640102", "640103", "660102", "660103", "660104", "660105",
                "660106", "660107", "660109", "660110", "660111", "660112", "660117",
                "660119", "660121"]  # 6位研发科目代码
    codes_eight = ["67010402", "67010403", "66010101", "66010102", "66010103",
                  "66010105", "66010899", "66010110", "66011601", "66010106"]  # 8位研发科目代码
    codes_eight_except = ["66010801", "66010802", "66010899"]  # 8位非研发排除代码

    dept_cond = merged_data["受益部门代码"].str[-1] == "3"  # 核心前提：受益部门为研发部门（代码结尾"3"）
    # 满足以下任一条件即为研发费用
    rd_cond1 = dept_cond & merged_data["会计科目代码"].str[:6].isin(codes_six)
    rd_cond2 = dept_cond & merged_data["会计科目代码"].str[:8].isin(codes_eight)
    rd_cond3 = dept_cond & (merged_data["会计科目代码"].str[:6] == "660108") & (~merged_data["会计科目代码"].str[:8].isin(codes_eight_except))
    rd_cond4 = dept_cond & (merged_data["会计科目代码"].str[:10] == "6601140000")
    merged_data["是否研发费用"] = np.where(rd_cond1 | rd_cond2 | rd_cond3 | rd_cond4, "研发费用", "")

    progress(50, "正在关联科目代码映射表...")

    # 6. 科目代码映射：关联报表科目、税务披露口径（用join提升效率）
    # 构建映射表：以"会计科目代码"为索引，仅保留需要映射的列
    mapping_accounting = acct_accounting.set_index("会计科目代码")[["报表科目"]]  # 会计口径映射
    mapping_tax = acct_tax.set_index("会计科目代码")[["财审附注披露口径", "纳税申报表-期间费用表", "职工薪酬纳税调整明细表取数"]]  # 税务口径映射

    # 左连接映射数据：保留原始数据所有行，未匹配到的科目代码对应字段为NaN（不丢失数据）
    merged_data = merged_data.join(mapping_accounting, on="会计科目代码", how="left")
    merged_data = merged_data.join(mapping_tax, on="会计科目代码", how="left")

    # ---------------------- 补充逻辑：更新职工薪酬纳税调整明细表取数规则 ----------------------
    # 场景：会计科目描述为"费用-员工福利费用-工作餐"，但项目描述不是"员工福利项目-中餐补贴"
    # 规则：此类费用应归入"二、职工福利费支出"
    cond_meal = (
        merged_data["会计科目描述"].eq("费用-员工福利费用-工作餐") &
        ~merged_data["项目描述"].eq("员工福利项目-中餐补贴")  # ~表示"不等于"
    )
    merged_data.loc[cond_meal, "职工薪酬纳税调整明细表取数"] = "二、职工福利费支出"

    # ---------------------- 最终打标逻辑（按优先级覆盖：无据支出 > 研发费用 > 费用分类 > 报表科目） ----------------------
    merged_data["打标"] = merged_data["报表科目"]  # 基础值：报表科目
    # 优先级1：费用分类（税金及附加/销售费用/管理费用）覆盖报表科目
    fee_cond = merged_data["费用分类"].isin(["税金及附加", "销售费用", "管理费用"])
    merged_data.loc[fee_cond, "打标"] = merged_data["费用分类"]
    # 优先级2：研发费用覆盖上述分类
    rd_cond = merged_data["是否研发费用"].eq("研发费用")
    merged_data.loc[rd_cond, "打标"] = "研发费用"
    # 优先级3：无据支出特殊处理：税务报表列设为"二十五、其他"，职工薪酬调整列清空
    no_proof_cond = merged_data["专账段描述"].eq("无据支出")
    merged_data.loc[no_proof_cond, ["纳税申报表-期间费用表"]] = "二十五、其他"
    merged_data.loc[no_proof_cond, ["职工薪酬纳税调整明细表取数"]] = ""
    # 优先级4：租赁负债利息特殊处理
    interest_cond = merged_data["会计科目描述"].eq("财务费用-非银行利息") & merged_data["项目描述"].eq("租赁项目-经营租赁负债利息")
    merged_data.loc[interest_cond, ["财审附注披露口径"]] = "租赁负债利息"

    # 8. 删除临时列："费用分类"仅用于中间计算，无需保留到最终结果
    merged_data = merged_data.drop(columns=["费用分类", "报表科目"], errors="ignore")  # errors="ignore"避免列不存在时报错

    progress(60, "正在转换数据类型...")

    # 9. 数据类型转换（统一格式，便于后续统计分析）
    # 数值列：清除空格和逗号（如"1,234.56" → "1234.56"），转换为数值类型（错误值转为NaN）
    numeric_cols = ["原币借项发生额", "原币贷项发生额", "本币借项发生额", "本币贷项发生额", "本币发生净额(借-贷)"]
    for col in numeric_cols:
        merged_data[col] = pd.to_numeric(merged_data[col].str.replace(r"[ ,]", "", regex=True), errors="coerce")

    # 字符串列：强制转为字符串，避免格式不一致
    merged_data['会计科目代码'] = merged_data['会计科目代码'].fillna('').astype(str)
    merged_data['期间'] = merged_data['期间'].fillna('').astype(str)
    if '会计科目描述' in merged_data.columns:
        merged_data['会计科目描述'] = merged_data['会计科目描述'].fillna('').astype(str)
    if '专账段描述' in merged_data.columns:
        merged_data['专账段描述'] = merged_data['专账段描述'].fillna('').astype(str)

    # 整数列：日记帐行号转为整数（支持NaN，用Int64类型）
    merged_data["日记帐行号"] = pd.to_numeric(merged_data["日记帐行号"], errors="coerce").astype("Int64")

    progress(70, "正在生成分月分项损益表...")

    # ---------------------- 生成分月分项损益表（按利润表数据统计） ----------------------
    # 筛选利润表数据（BS/PL为"PL"，即本年利润表数据）
    df_PL = merged_data[merged_data['BS/PL'] == 'PL']
    # 透视表统计：按法人公司+公司代码+打标+会计科目描述分组，按期间列展示净额合计
    pivot_df = df_PL.pivot_table(
        values='本币发生净额(借-贷)',  # 统计字段：本币净额
        index=["法人公司名称", "公司代码", "打标", "会计科目描述"],  # 行维度：分组条件
        columns='期间',  # 列维度：按期间拆分
        aggfunc='sum'  # 聚合方式：求和
    )
    pivot_df['合计'] = pivot_df.sum(axis=1)  # 新增合计列：每行所有期间的总和
    pivot_df.reset_index(inplace=True)  # 重置索引，将行维度字段转为普通列

    progress(80, "正在生成税务四费表...")

    # ---------------------- 生成税务四费表（按税务口径统计销售/管理/研发费用） ----------------------
    # 复用公共函数：筛选（BS/PL=PL 且 打标∈四费）+ 透视 + 小计 + 固定列序
    pivot_四费 = build_tax_fee_report(merged_data)

    progress(90, "正在保存结果文件...")

    # ---------------------- 保存结果文件（兼容中文，避免乱码） ----------------------
    try:
        # 输出文件路径定义：{口径}_{板块}_文件类型_{期间}
        prefix = f"{standard}_{sector_name}"
        output_csv = output_dir / f"{prefix}_打标后TBD_{project_period}.csv"  # 完整打标后数据（CSV格式，兼容更多工具）
        output_损益分月分项表 = output_dir / f"{prefix}_分月分项损益表_{project_period}.xlsx"  # 按月份+项目统计的损益数据
        output_税务四费表 = output_dir / f"{prefix}_税务四费表_{project_period}.xlsx"  # 销售/管理/研发费用的税务口径统计

        # 保存完整打标数据（CSV格式，utf-8-sig编码支持中文，避免Excel打开乱码）
        from core.utils import sanitize_csv_cells
        sanitize_csv_cells(merged_data).to_csv(output_csv, index=False, encoding="utf-8-sig")
        # 同时导出 xlsx（代码列强制文本格式，保证前导零/长数字不丢失）
        output_xlsx = save_tagged_xlsx(merged_data, output_dir / f"{prefix}_打标后TBD_{project_period}.xlsx", log=log)
        # 保存分月分项损益表（Excel格式）
        pivot_df.to_excel(output_损益分月分项表, index=False)
        # 保存税务四费表（Excel格式，含审定数公式）
        save_tax_fee_report(pivot_四费, output_税务四费表, log=log)

        log(f"[完成] 打标数据：{output_csv}")
        log(f"[完成] 分月分项损益表：{output_损益分月分项表}")
    except Exception as e:
        raise TaggerError(f"保存文件失败：{e}，请检查文件是否被占用或路径是否存在") from e

    progress(100, "打标处理完成！")
    return {
        "tagged_csv": output_csv,
        "tagged_xlsx": output_xlsx,
        "pl_report": output_损益分月分项表,
        "tax_fee_report": output_税务四费表,
    }
