"""阿里报表汇总引擎 — 纯逻辑，零 UI 依赖。

功能：把一个目录下多家 OU（公司）的财务报表合并成一张总表。

源数据约定（阿里导出格式）：
    目录里每个文件是「{OU编号}-{期间}.xlsx」，含 6 个 sheet：
      {OU}-BS        资产负债表：表头在第 9 行（index 8），列 = 期末余额 / 年初余额
      {OU}-PL        利润表：表头在第 9 行（index 8），列 = 上月数 / 本月数 / 本年累计数
      {OU}-管理费用  同上（三列）
      {OU}-研发费用  同上
      {OU}-销售费用  同上
      {OU}-TB        科目汇总试算表：双层表头（index 2-3），index 4 起是数据

合并方式与输出：
    ① BS-期末数 / BS-年初数（保留）：横向对比格式，行 = 报表项目，
       列 = 报表项目 + 合并数 + 各 OU，便于逐家核对
    ② {ou}-BS（客户格式）：新增。期末余额 / 年初余额两列都是合并数，
       表头结构、数据起始行与客户报表完全一致
    ③ {ou}-PL、{ou}-销售费用、{ou}-管理费用、{ou}-研发费用（客户格式）：
       表头为第 1-11 行，数据从第 12 行开始；合并数放在 D 列（本年累计数），
       B、C 列（上月数 / 本月数）留空并隐藏
    ④ {ou}-TB（客户格式）：1-4 行为表头，数据从第 5 行开始；
       数据仍是各 OU 上下合并，「公司」列保留各自 OU 编号以便区分来源

    {ou} 由用户输入（合并实体的编号/名称），用于 sheet 命名。
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.utils import safe_name

# 表头所在行（0 基）：BS/PL/费用表 的列标题在第 9 行（index 8）
HEADER_ROW = 8
# 数据从 index 11 开始（Excel 第 12 行；index 9、10 是空行）
DATA_START = 11
# TB 表：双层表头在 index 2-3，数据从 index 4 开始（Excel 第 5 行）
TB_HEADER_ROWS = (2, 3)
TB_DATA_START = 4

# 需要读取的报表：sheet 后缀 → 数值列表头文字
#   BS 有两列（期末余额、年初余额）
#   PL 和三张费用表取「本年累计数」
READ_SPECS = [
    ("-BS", "期末余额"),
    ("-BS", "年初余额"),
    ("-PL", "本年累计数"),
    ("-销售费用", "本年累计数"),
    ("-管理费用", "本年累计数"),
    ("-研发费用", "本年累计数"),
]

# PL 与三张费用表客户格式的标题行文字（与客户提供的报表一致）
CLIENT_TITLES = {
    "-PL": "利润表-PRC-PL（新准则）",
    "-销售费用": "销售费用报表",
    "-管理费用": "集团管理费用报表",
    "-研发费用": "集团研发费用报表",
}

# TB 双层表头文字（16 列，与客户报表逐列一致）
TB_HEADER_ROW1 = ["公司", "科目代码", "辅助", "科目说明", "辅助说明",
                  "期初余额", None, "本期发生", None, "期末余额", None,
                  "未过帐金额", None, "币种", "原币余额", None]
TB_HEADER_ROW2 = [None, None, None, None, None,
                  "借方", "贷方", "借方", "贷方", "借方", "贷方",
                  "本币", "原币", None, "借方", "贷方"]

# TB 的标准列名（16 列）。有些 OU 的 TB 是空表，只有 15 列（缺第二层表头），
# 上下合并时统一成这套列名。
TB_COLUMNS = [
    "公司", "科目代码", "辅助", "科目说明", "辅助说明",
    "期初余额_借方", "期初余额_贷方",
    "本期发生_借方", "本期发生_贷方",
    "期末余额_借方", "期末余额_贷方",
    "未过帐金额_本币", "未过帐金额_原币",
    "币种",
    "原币余额_借方", "原币余额_贷方",
]


class ReportMergeError(Exception):
    """报表合并失败（消息面向用户，中文）"""


@dataclass
class MergeStats:
    """合并结果统计"""
    output_path: Path | None = None
    ou_count: int = 0
    ou_list: list[str] = field(default_factory=list)
    period: str = ""
    skipped_files: list[str] = field(default_factory=list)
    sheet_rows: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def parse_amount(value) -> float | None:
    """把「1,000.13」「-120,973.11」这类带千分位的字符串解析成数字。

    解析不了（空值/非数字）返回 None，这样空单元格不会变成 0 混进合计。
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("，", "")
    if not text or text.lower() in ("nan", "none"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def extract_ou_code(file_path: Path) -> str:
    """从文件名取 OU 编号：'CP9-202611.xlsx' → 'CP9'。

    文件名不含连字符时，整段（去掉扩展名）当 OU 编号。
    """
    stem = file_path.stem
    if "-" in stem:
        return stem.split("-", 1)[0].strip()
    return stem.strip()


def extract_period(file_path: Path) -> str:
    """从文件名取期间：'CP9-202611.xlsx' → '202611'；无连字符返回空串。"""
    stem = file_path.stem
    if "-" in stem:
        return stem.split("-", 1)[1].strip()
    return ""


def find_sheet(xl: pd.ExcelFile, suffix: str) -> str | None:
    """按后缀找 sheet 名，如 suffix='-BS' 匹配 'CP9-BS'。找不到返回 None。"""
    for name in xl.sheet_names:
        if str(name).strip().endswith(suffix):
            return name
    return None


def find_value_column(header_cells: list, wanted: str) -> int | None:
    """在表头行里找到指定文字所在的列下标。

    BS 表头形如 [nan, '期末余额', '年初余额', nan, nan]，
    找 '期末余额' → 返回 1。
    """
    for idx, cell in enumerate(header_cells):
        if str(cell).strip() == wanted:
            return idx
    return None


def read_cross_report(file_path: Path, suffix: str, value_header: str) -> pd.DataFrame | None:
    """读一个 OU 的单张报表，返回两列：报表项目 + 数值。

    读不到（缺 sheet / 缺列）返回 None，由调用方记警告并跳过这个 OU。
    """
    try:
        xl = pd.ExcelFile(file_path)
    except Exception:
        return None

    sheet = find_sheet(xl, suffix)
    if sheet is None:
        return None

    try:
        df = pd.read_excel(file_path, sheet_name=sheet, header=None)
    except Exception:
        return None

    if len(df) <= HEADER_ROW:
        return None

    col = find_value_column(df.iloc[HEADER_ROW].tolist(), value_header)
    if col is None:
        return None

    body = df.iloc[DATA_START:].copy()
    if body.empty:
        return None

    names = body.iloc[:, 0].astype(str).str.strip()
    values = body.iloc[:, col].map(parse_amount)
    out = pd.DataFrame({"报表项目": names, "数值": values})
    # 丢掉报表项目为空的行（表尾的空行/页脚）
    out = out[out["报表项目"].notna() & (out["报表项目"] != "") & (out["报表项目"] != "nan")]
    return out.reset_index(drop=True)


def read_tb(file_path: Path) -> pd.DataFrame | None:
    """读一个 OU 的 TB 表，返回带标准列名的 DataFrame。

    空表（只有表头没数据）返回 None，不参与合并。
    """
    try:
        xl = pd.ExcelFile(file_path)
    except Exception:
        return None

    sheet = find_sheet(xl, "-TB")
    if sheet is None:
        return None

    try:
        df = pd.read_excel(file_path, sheet_name=sheet, header=None)
    except Exception:
        return None

    if len(df) <= TB_DATA_START:
        return None  # 空表

    body = df.iloc[TB_DATA_START:].copy()
    # 丢掉整行为空的行
    body = body.dropna(how="all")
    if body.empty:
        return None

    # 统一成标准列数：有的文件 15 列（空表没有第二层表头），补一列
    if body.shape[1] < len(TB_COLUMNS):
        for i in range(body.shape[1], len(TB_COLUMNS)):
            body[i] = None
    body = body.iloc[:, :len(TB_COLUMNS)]
    body.columns = TB_COLUMNS
    return body.reset_index(drop=True)


def collect_source_files(folder: Path) -> list[Path]:
    """收集目录下的 OU 源文件。

    排除三类：Excel 临时锁文件（~$ 开头）、已有的合并结果（含「合并报表」）、
    非 xlsx 文件。
    """
    files = []
    for p in sorted(folder.glob("*.xlsx")):
        if p.name.startswith("~$"):
            continue
        if "合并报表" in p.name:
            continue
        files.append(p)
    return files


def _union_order(per_ou_list: list[dict[str, pd.DataFrame]], ou_list: list[str]) -> list[str]:
    """多个报表的行项目并集。

    顺序以第一个 OU 的行序为基准，其他 OU 独有的项目追加在末尾——
    这样行顺序与客户报表基本一致，又能容纳个别 OU 独有的项目。
    """
    order: list[str] = []
    seen: set[str] = set()
    for per_ou in per_ou_list:
        for ou in ou_list:
            df = per_ou.get(ou)
            if df is None:
                continue
            for name in df["报表项目"]:
                if name not in seen:
                    seen.add(name)
                    order.append(name)
    return order


def _value_maps(per_ou: dict[str, pd.DataFrame]) -> dict[str, dict[str, float | None]]:
    """把 {ou: 两列DataFrame} 转成 {ou: {报表项目: 数值}}，便于逐项目取数。

    重点：把空值（NaN）统一归一成 None。
    如果不归一，NaN 在 `_total_for` 里会被当成“有值”参与累加
    （`nan is not None` 为 True），把整行合并数污染成 NaN——
    导致明细行全为空的 bug（实测真实数据里就会出现：CP9 管理费用明细全空）。
    """
    out: dict[str, dict[str, float | None]] = {}
    for ou, df in per_ou.items():
        m: dict[str, float | None] = {}
        for name, v in zip(df["报表项目"], df["数值"]):
            m[name] = None if v is None or pd.isna(v) else float(v)
        out[ou] = m
    return out


def _total_for(name: str, maps: dict[str, dict[str, float | None]]) -> float | None:
    """某行项目的合并数：各 OU 之和。

    所有 OU 都没有值时返回 None（单元格留空），而不是写 0——
    这样「流动资产」这类小节标题行在合并表里保持空白，与客户报表一致。
    """
    total = None
    for m in maps.values():
        v = m.get(name)
        # 防御性判断：NaN 也会被视为空值（避免把整行合并数污染成 NaN）
        if v is None or pd.isna(v):
            continue
        total = v if total is None else total + v
    return total


def build_client_bs(company: str, period: str,
                    bs_end: dict[str, pd.DataFrame],
                    bs_begin: dict[str, pd.DataFrame],
                    ou_list: list[str], order: list[str]) -> pd.DataFrame:
    """构造客户格式的 BS 表（{ou}-BS）。

    结构与客户提供的资产负债表一致：
      第 1-3 行：标题 / PRCGAAP(CNY) / 本期
      第 6 行：币种：CNY
      第 7 行：公司={ou}（合并）
      第 9 行（index 8）：列标题「期末余额 / 年初余额」
      第 12 行（index 11）起：数据，期末列 = 期末合并数，年初列 = 年初合并数
    """
    end_maps = _value_maps(bs_end)
    begin_maps = _value_maps(bs_begin)

    grid = pd.DataFrame(index=range(DATA_START + len(order)), columns=range(3))
    grid.iloc[0, 2] = "资产负债表-PRC（新准则）"
    grid.iloc[1, 2] = "PRCGAAP(CNY)"
    grid.iloc[2, 2] = f"本期：{period}" if period else None
    grid.iloc[5, 0] = "币种："
    grid.iloc[5, 1] = "CNY"
    grid.iloc[6, 0] = f"公司={company}（合并）"
    grid.iloc[8, 1] = "期末余额"
    grid.iloc[8, 2] = "年初余额"
    for i, name in enumerate(order):
        grid.iloc[DATA_START + i, 0] = name
        v_end = _total_for(name, end_maps)
        if v_end is not None:
            grid.iloc[DATA_START + i, 1] = v_end
        v_begin = _total_for(name, begin_maps)
        if v_begin is not None:
            grid.iloc[DATA_START + i, 2] = v_begin
    return grid


def _check_fee_summary(sheet_name: str, order: list[str],
                       per_ou: dict[str, pd.DataFrame]) -> str | None:
    """校验「明细合计 = 费用汇总行」，不一致时返回警告文案。

    管理费用、销售费用表有「××费用汇总」行，明细之和必须等于它；
    研发费用表虽然也有「研发费用汇总」行，但**没有汇总数**（始终为空），
    此时自动跳过校验。

    没问题或无需校验时返回 None。
    """
    summary_names = [n for n in order if "汇总" in str(n)]
    if not summary_names:
        return None
    summary_name = summary_names[0]
    maps = _value_maps(per_ou)
    summary_val = _total_for(summary_name, maps)
    if summary_val is None:
        return None  # 研发费用：没有汇总数，不校验

    detail_sum = 0.0
    has_detail = False
    for n in order:
        if n == summary_name:
            continue
        v = _total_for(n, maps)
        if v is not None:
            detail_sum += v
            has_detail = True

    if has_detail and abs(detail_sum - summary_val) > 0.01:
        diff = detail_sum - summary_val
        return (f"{sheet_name}：明细合计 {detail_sum:,.2f} 与「{summary_name}」"
                f"{summary_val:,.2f} 不一致（差 {diff:,.2f}）")
    return None


def build_client_pl_fee(title: str, company: str, period: str,
                        value_header: str, per_ou: dict[str, pd.DataFrame],
                        ou_list: list[str], order: list[str]) -> pd.DataFrame:
    """构造客户格式的 PL / 费用表（{ou}-PL、{ou}-管理费用 等）。

    结构与客户提供的报表一致，并保留合并过程（各 OU 明细）：
      第 1-3 行：标题 / PRCGAAP(CNY) / 本期
      第 6 行：币种：CNY
      第 7 行：公司={ou}（合并）
      第 9 行（index 8）：列标题「上月数 / 本月数 / 本年累计数」+ 各 OU 编号
        A=报表项目/明细项目  B=上月数（空隐）  C=本月数（空隐）
        D=本年累计数（合并数）  E 起=各 OU 的「本年累计数」
      第 12 行（index 11）起：数据
    """
    maps = _value_maps(per_ou)
    n_cols = 4 + len(ou_list)

    grid = pd.DataFrame(index=range(DATA_START + len(order)), columns=range(n_cols))
    grid.iloc[0, 2] = title
    grid.iloc[1, 2] = "PRCGAAP(CNY)"
    grid.iloc[2, 2] = f"本期：{period}" if period else None
    grid.iloc[5, 0] = "币种："
    grid.iloc[5, 1] = "CNY"
    grid.iloc[6, 0] = f"公司={company}（合并）"
    grid.iloc[8, 1] = "上月数"
    grid.iloc[8, 2] = "本月数"
    grid.iloc[8, 3] = value_header
    # E 列起：表头写各 OU 编号，数据写该 OU 的「本年累计数」
    for k, ou in enumerate(ou_list):
        grid.iloc[8, 4 + k] = ou

    for i, name in enumerate(order):
        grid.iloc[DATA_START + i, 0] = name
        v = _total_for(name, maps)
        if v is not None:
            grid.iloc[DATA_START + i, 3] = v
        for k, ou in enumerate(ou_list):
            v_ou = maps.get(ou, {}).get(name)
            if v_ou is not None and not pd.isna(v_ou):
                grid.iloc[DATA_START + i, 4 + k] = v_ou
    return grid


def build_client_tb(company: str, period: str, tb_df: pd.DataFrame) -> pd.DataFrame:
    """构造客户格式的 TB 表（{ou}-TB）。

    1-4 行为表头（标题 / 公司与期间 / 两层列标题），数据从第 5 行开始；
    数据部分保留各 OU 上下合并的原始内容（「公司」列可区分来源）。
    """
    n_rows = TB_DATA_START + len(tb_df)
    grid = pd.DataFrame(index=range(n_rows), columns=range(16))
    grid.iloc[0, 0] = "科目汇总试算表"
    grid.iloc[1, 0] = f"公司: {company}（合并）  期间: {period}  PRCGAAP(CNY)"
    for j, text in enumerate(TB_HEADER_ROW1):
        grid.iloc[2, j] = text
    for j, text in enumerate(TB_HEADER_ROW2):
        grid.iloc[3, j] = text
    # 数据逐格写入（TB 数据本身就是 16 列，与客户格式逐列对应）
    for i in range(len(tb_df)):
        for j in range(16):
            v = tb_df.iloc[i, j]
            if pd.notna(v):
                grid.iloc[TB_DATA_START + i, j] = v
    return grid


def _assemble_cross(per_ou: dict[str, pd.DataFrame], ou_list: list[str]) -> pd.DataFrame:
    """把各 OU 的「报表项目 + 数值」横向拼成 OU 对比表（保留给 BS 用）。

    行对齐规则（按并集）：
      - 行顺序以第一个 OU 为基准，其他 OU 里多出来的项目追加在末尾
      - 某个 OU 缺某个项目时，该单元格留空（不是 0）
    列顺序：报表项目 → 合并数 → 各 OU（按编号字母序）
    """
    order = _union_order([per_ou], ou_list)

    value_maps = _value_maps(per_ou)

    data: dict[str, list] = {"报表项目": order}
    # 合并数 = 所有 OU 之和；所有 OU 都无值的小节标题行（如「流动资产」）留空，不写 0
    totals = [_total_for(name, value_maps) for name in order]
    data["合并数"] = totals

    for ou in ou_list:
        m = value_maps.get(ou, {})
        data[ou] = [m.get(name) for name in order]

    return pd.DataFrame(data)


def default_output_filename(ou_name: str, period: str) -> str:
    """默认导出文件名：{ou}_{期间}汇总报表.xlsx

    两段都过一起 safe_name（用户可能填了带斜杠/冒号的名字），
    空值时留空不报错，保证总能出一个可用的文件名。
    """
    ou = safe_name(str(ou_name).strip()) if str(ou_name).strip() else "汇总"
    per = safe_name(str(period).strip()) if str(period).strip() else ""
    if per:
        return f"{ou}_{per}汇总报表.xlsx"
    return f"{ou}汇总报表.xlsx"


def merge_reports(folder, output_path, ou_name: str, period: str = "",
                  log=None, progress=None, stop_event=None) -> MergeStats:
    """合并整个目录的报表，结果写成一个 xlsx。

    folder      : 源目录（里面放各 OU 的 xlsx）
    output_path : 输出 xlsx 路径（由用户决定）
    ou_name     : 合并后的 OU 编号/名称（用户输入），用于 sheet 命名
                  （{ou}-BS、{ou}-PL、{ou}-TB 等）
    period      : 会计期间（用户输入，如 202611）。不填则从源文件名
                  （{OU}-{期间}.xlsx）自动取；填了就用用户输入的值。
    返回 MergeStats；失败抛 ReportMergeError（中文消息）。
    """
    log = log or (lambda msg: None)
    progress = progress or (lambda pct, msg: None)
    stop_event = stop_event or threading.Event()

    if not str(ou_name).strip():
        raise ReportMergeError("请提供合并后的 OU 编号（{ou}），用于命名输出 sheet（如 HEBING-BS）")

    folder = Path(folder)
    if not folder.is_dir():
        raise ReportMergeError(f"源目录不存在：{folder}")

    files = collect_source_files(folder)
    if not files:
        raise ReportMergeError(f"目录下没找到可合并的 xlsx 文件：{folder}")

    stats = MergeStats()
    log(f"[信息] 发现 {len(files)} 个源文件")

    # ── 读每个文件，登记 OU 编号 ──
    ou_files: dict[str, Path] = {}
    for p in files:
        ou = extract_ou_code(p)
        if not ou:
            stats.skipped_files.append(f"{p.name}（文件名里取不到 OU 编号）")
            continue
        if ou in ou_files:
            stats.warnings.append(f"OU 编号 {ou} 重复出现，保留 {ou_files[ou].name}，跳过 {p.name}")
            stats.skipped_files.append(p.name)
            continue
        ou_files[ou] = p

    if not ou_files:
        raise ReportMergeError("所有文件都无法识别 OU 编号，无法合并")

    stats.ou_list = sorted(ou_files)
    stats.ou_count = len(ou_files)
    log(f"[信息] 有效 OU {stats.ou_count} 个：{'、'.join(stats.ou_list)}")

    # ── 期间：优先用户输入；不填则从文件名取（{OU}-{期间}.xlsx），
    #    不一致时用最多的那个并警告 ──
    user_period = str(period).strip()
    if user_period:
        period = user_period
    else:
        period_counts = Counter(extract_period(p) for p in ou_files.values())
        period_counts.pop("", None)
        period = ""
        if period_counts:
            period, _ = period_counts.most_common(1)[0]
            if len(period_counts) > 1:
                stats.warnings.append(
                    f"源文件期间不一致（{sorted(period_counts)}），标题行采用 {period}")
    stats.period = period

    company = str(ou_name).strip()
    ou_safe = safe_name(company) or "合并"

    # ── 读取各报表的 per-OU 数据 ──
    cross_data: dict[tuple[str, str], dict[str, pd.DataFrame]] = {}
    total_steps = len(READ_SPECS) + 1  # +1 是 TB
    done = 0
    for suffix, value_header in READ_SPECS:
        if stop_event.is_set():
            raise ReportMergeError("用户已请求停止")
        progress(int(100 * done / total_steps), f"正在读取 {suffix} {value_header}...")
        done += 1

        per_ou: dict[str, pd.DataFrame] = {}
        for ou, path in ou_files.items():
            df = read_cross_report(path, suffix, value_header)
            if df is None:
                stats.warnings.append(f"{ou} 缺少 {value_header}（{suffix}），不参与该表合并")
                continue
            per_ou[ou] = df
        cross_data[(suffix, value_header)] = per_ou

    sheets: dict[str, pd.DataFrame] = {}
    client_sheets: dict[str, pd.DataFrame] = {}
    # 需要隐藏 B、C 列（上月数、本月数）的客户格式 sheet 名
    hide_bc_sheets: set[str] = set()

    # ── BS 的 OU 对比表（保留）：便于逐家核对 ──
    bs_end = cross_data.get(("-BS", "期末余额"), {})
    bs_begin = cross_data.get(("-BS", "年初余额"), {})
    if bs_end:
        sheets["BS-期末数"] = _assemble_cross(bs_end, stats.ou_list)
        stats.sheet_rows["BS-期末数"] = len(sheets["BS-期末数"])
        log(f"[完成] BS-期末数：{len(sheets['BS-期末数'])} 行 × {len(sheets['BS-期末数'].columns)} 列")
    if bs_begin:
        sheets["BS-年初数"] = _assemble_cross(bs_begin, stats.ou_list)
        stats.sheet_rows["BS-年初数"] = len(sheets["BS-年初数"])
        log(f"[完成] BS-年初数：{len(sheets['BS-年初数'])} 行 × {len(sheets['BS-年初数'].columns)} 列")

    # ── {ou}-BS（客户格式）：期末余额 / 年初余额 都是合并数 ──
    if bs_end or bs_begin:
        order = _union_order([bs_end, bs_begin], stats.ou_list)
        df = build_client_bs(company, period, bs_end, bs_begin, stats.ou_list, order)
        name = f"{ou_safe}-BS"[:31]
        sheets[name] = df
        client_sheets[name] = df
        stats.sheet_rows[name] = len(df)
        log(f"[完成] {name}：{len(df)} 行 × {len(df.columns)} 列")
    else:
        stats.warnings.append("BS：所有 OU 都读不到数据，{ou}-BS 未生成")

    # ── {ou}-PL 与三张费用表（客户格式）：合并数在 D 列，B/C 留空并隐藏 ──
    for suffix in ("-PL", "-销售费用", "-管理费用", "-研发费用"):
        if stop_event.is_set():
            raise ReportMergeError("用户已请求停止")
        per_ou = cross_data.get((suffix, "本年累计数"), {})
        if not per_ou:
            stats.warnings.append(f"{CLIENT_TITLES[suffix]}：所有 OU 都读不到数据，已跳过")
            continue
        order = _union_order([per_ou], stats.ou_list)
        df = build_client_pl_fee(CLIENT_TITLES[suffix], company, period,
                                 "本年累计数", per_ou, stats.ou_list, order)
        name = f"{ou_safe}{suffix}"[:31]
        sheets[name] = df
        client_sheets[name] = df
        hide_bc_sheets.add(name)
        stats.sheet_rows[name] = len(df)
        log(f"[完成] {name}：{len(df)} 行 × {len(df.columns)} 列")
        # 费用表：校验「明细合计 = 汇总行」（研发费用没有汇总数，自动跳过）
        if suffix != "-PL":
            warn = _check_fee_summary(name, order, per_ou)
            if warn:
                stats.warnings.append(warn)
                log(f"[警告] {warn}")

    # ── TB：各 OU 上下合并，套客户格式（1-4 行表头，数据从第 5 行开始）──
    if stop_event.is_set():
        raise ReportMergeError("用户已请求停止")
    progress(int(100 * done / total_steps), "正在合并 TB...")
    tb_parts = []
    for ou, path in ou_files.items():
        df = read_tb(path)
        if df is None:
            stats.warnings.append(f"{ou} 的 TB 表为空或读不到，未参与合并")
            continue
        tb_parts.append(df)

    if tb_parts:
        tb = pd.concat(tb_parts, ignore_index=True)
        client_tb = build_client_tb(company, period, tb)
        name = f"{ou_safe}-TB"[:31]
        sheets[name] = client_tb
        client_sheets[name] = client_tb
        stats.sheet_rows[name] = len(client_tb)
        log(f"[完成] {name}：{len(client_tb)} 行 × {len(client_tb.columns)} 列")
    else:
        stats.warnings.append("TB：所有 OU 的 TB 都为空，已跳过该表")
        log("[警告] TB 所有 OU 都为空，已跳过")

    if not sheets:
        raise ReportMergeError("没有任何一张报表读出数据，无法生成结果")

    # ── 写出 ──
    progress(95, "正在保存结果文件...")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        from openpyxl.utils import get_column_letter

        # 写临时文件再替换，避免中途失败留下损坏的半成品底稿
        tmp = out.with_suffix(out.suffix + ".tmp")
        try:
            with pd.ExcelWriter(tmp, engine="openpyxl") as writer:
                for name, df in sheets.items():
                    # BS 对比表带表头行（报表项目 / 合并数 / 各 OU 编号）；
                    # 客户格式表的表头在表内（1-11 行），所以不写列名行
                    with_header = name in ("BS-期末数", "BS-年初数")
                    df.to_excel(writer, sheet_name=name[:31], index=False, header=with_header)

                # 客户格式表的后处理：
                #   ① PL/费用表隐藏 B、C 列（上月数/本月数留空不参与合并）
                #   ② 数值列（数据区）加千分位格式，与客户报表观感一致
                for name, df in client_sheets.items():
                    ws = writer.sheets[name[:31]]
                    ncols = df.shape[1]
                    if name in hide_bc_sheets:
                        for col_letter in ("B", "C"):
                            ws.column_dimensions[col_letter].hidden = True
                    # 数值列从 Excel 第 12 行（index 11 → 行号 12）开始套千分位格式
                    for col_idx in range(1, ncols):
                        letter = get_column_letter(col_idx + 1)
                        for row in range(DATA_START + 1, df.shape[0] + 1):
                            ws[f"{letter}{row}"].number_format = "#,##0.00"
            tmp.replace(out)
        finally:
            if tmp.exists():
                tmp.unlink()
    except ReportMergeError:
        raise
    except Exception as e:
        raise ReportMergeError(f"保存结果失败：{e}") from e

    stats.output_path = out
    progress(100, "合并完成！")
    log(f"[完成] 已保存：{out}")
    return stats
