"""阿里报表合并引擎 — 纯逻辑，零 UI 依赖。

功能：把一个目录下多家 OU（公司）的财务报表横向合并成一张总表。

源数据约定（阿里导出格式）：
    目录里每个文件是「{OU编号}-{期间}.xlsx」，含 6 个 sheet：
      {OU}-BS        资产负债表：表头在第 9 行（index 8），列 = 期末余额 / 年初余额
      {OU}-PL        利润表：表头在第 9 行（index 8），列 = 上月数 / 本月数 / 本年累计数
      {OU}-管理费用  同上（三列）
      {OU}-研发费用  同上
      {OU}-销售费用  同上
      {OU}-TB        科目汇总试算表：双层表头（index 2-3），index 4 起是数据

合并方式：
    BS / PL / 三张费用表 → 横向合并：行标题 = 报表项目，列 = 合计数 + 各 OU
    TB → 纵向合并（上下拼接），每行保留原始的「公司」列以便区分来源

输出：一个 xlsx，含 6 个 sheet
      BS-期末数 / BS-年初数 / PL-本年累计数 /
      销售费用-本年累计数 / 管理费用-本年累计数 / 研发费用-本年累计数 / TB
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

# 表头所在行（0 基）：BS/PL/费用表 的列标题在第 9 行（index 8）
HEADER_ROW = 8
# 数据从 index 11 开始（index 9、10 是空行）
DATA_START = 11
# TB 表：双层表头在 index 2-3，数据从 index 4 开始
TB_HEADER_ROWS = (2, 3)
TB_DATA_START = 4

# 要横向合并的报表：sheet 后缀 → (输出 sheet 名, 取哪一列的值, 该列表头文字)
#   BS 有两列（期末余额、年初余额），各出一个 sheet
#   PL 和三张费用表只取「本年累计数」
CROSS_REPORTS = [
    ("-BS", "BS-期末数", "期末余额"),
    ("-BS", "BS-年初数", "年初余额"),
    ("-PL", "PL-本年累计数", "本年累计数"),
    ("-销售费用", "销售费用-本年累计数", "本年累计数"),
    ("-管理费用", "管理费用-本年累计数", "本年累计数"),
    ("-研发费用", "研发费用-本年累计数", "本年累计数"),
]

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


def merge_reports(folder, output_path, log=None, progress=None,
                  stop_event=None) -> MergeStats:
    """合并整个目录的报表，结果写成一个 xlsx。

    folder      : 源目录（里面放各 OU 的 xlsx）
    output_path : 输出 xlsx 路径（由用户决定）
    返回 MergeStats；失败抛 ReportMergeError（中文消息）。
    """
    log = log or (lambda msg: None)
    progress = progress or (lambda pct, msg: None)
    stop_event = stop_event or threading.Event()

    folder = Path(folder)
    if not folder.is_dir():
        raise ReportMergeError(f"源目录不存在：{folder}")

    files = collect_source_files(folder)
    if not files:
        raise ReportMergeError(f"目录下没找到可合并的 xlsx 文件：{folder}")

    stats = MergeStats()
    log(f"[信息] 发现 {len(files)} 个源文件")

    # ── 读每个文件，登记 OU 编号 ──
    # ou_files: OU 编号 → 文件路径（同编号出现多次时保留第一个，并警告）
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

    # ── 横向合并：BS / PL / 三张费用表 ──
    sheets: dict[str, pd.DataFrame] = {}
    total_steps = len(CROSS_REPORTS) + 1  # +1 是 TB
    done = 0

    for suffix, out_name, value_header in CROSS_REPORTS:
        if stop_event.is_set():
            raise ReportMergeError("用户已请求停止")
        progress(int(100 * done / total_steps), f"正在合并 {out_name}...")
        done += 1

        per_ou: dict[str, pd.DataFrame] = {}
        for ou, path in ou_files.items():
            df = read_cross_report(path, suffix, value_header)
            if df is None:
                stats.warnings.append(f"{ou} 缺少 {out_name}（{suffix} / {value_header}），该列留空")
                continue
            per_ou[ou] = df

        if not per_ou:
            stats.warnings.append(f"{out_name}：所有 OU 都读不到数据，已跳过该表")
            log(f"[警告] {out_name} 所有 OU 都读不到数据，已跳过")
            continue

        sheets[out_name] = _assemble_cross(per_ou, stats.ou_list)
        stats.sheet_rows[out_name] = len(sheets[out_name])
        log(f"[完成] {out_name}：{len(sheets[out_name])} 行 × {len(sheets[out_name].columns)} 列")

    # ── 纵向合并：TB ──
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
        sheets["TB"] = tb
        stats.sheet_rows["TB"] = len(tb)
        log(f"[完成] TB：{len(tb)} 行 × {len(tb.columns)} 列")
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
        # 一个 xlsx 多 sheet，直接用 ExcelWriter 写；
        # 写临时文件再替换，避免中途失败留下损坏的半成品底稿
        tmp = out.with_suffix(out.suffix + ".tmp")
        try:
            with pd.ExcelWriter(tmp, engine="openpyxl") as writer:
                for name, df in sheets.items():
                    df.to_excel(writer, sheet_name=name[:31], index=False)
            tmp.replace(out)
        finally:
            if tmp.exists():
                tmp.unlink()
    except Exception as e:
        raise ReportMergeError(f"保存结果失败：{e}") from e

    stats.output_path = out
    progress(100, "合并完成！")
    log(f"[完成] 已保存：{out}")
    return stats


def _assemble_cross(per_ou: dict[str, pd.DataFrame], ou_list: list[str]) -> pd.DataFrame:
    """把各 OU 的「报表项目 + 数值」横向拼成一张总表。

    行对齐规则（按并集）：
      - 行顺序以第一个 OU 为基准，其他 OU 里多出来的项目追加在末尾
      - 某个 OU 缺某个项目时，该单元格留空（不是 0）
    列顺序：报表项目 → 合计数 → 各 OU（按编号字母序）
    """
    # 行顺序：先取第一个 OU 的顺序，再把其他 OU 独有的项目追加在后面
    order: list[str] = []
    seen: set[str] = set()
    for ou in ou_list:
        df = per_ou.get(ou)
        if df is None:
            continue
        for name in df["报表项目"]:
            if name not in seen:
                seen.add(name)
                order.append(name)

    # 每个 OU 的 项目 → 数值 映射
    value_maps = {}
    for ou, df in per_ou.items():
        # 同一项目重复出现时保留第一次（阿里报表里项目名应唯一）
        value_maps[ou] = dict(zip(df["报表项目"], df["数值"]))

    # data 的列类型不一致：报表项目是文字，其余列是数字，
    # 所以显式标成 list，避免类型检查器按第一列推断成 list[str]
    data: dict[str, list] = {"报表项目": order}
    # 合计数 = 所有 OU 之和（空值不参与，缺失的项目按 0 计）
    totals = []
    for name in order:
        total = 0.0
        for ou in ou_list:
            v = value_maps.get(ou, {}).get(name)
            if v is not None:
                total += v
        totals.append(total)
    data["合计数"] = totals

    for ou in ou_list:
        m = value_maps.get(ou, {})
        data[ou] = [m.get(name) for name in order]

    return pd.DataFrame(data)
