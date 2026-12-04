"""通用工具函数 — 跨模块共享"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

HEADER_KEYWORDS = [
    "日期", "凭证", "借", "贷", "科目", "摘要", "金额",
    "代码", "名称", "余额", "类型", "编号", "对手", "账户",
    "date", "voucher", "debit", "credit", "code", "name", "amount",
]


def smart_header_row(file_path: str, max_check: int = 15,
                       sheet_name: str | int | None = None) -> int:
    """智能检测表头行：返回得分最高的行号（0-based）

    扫描前 max_check 行，每行打分 = 包含 HEADER_KEYWORDS 中任一关键词的非空 cell 数。
    最高分行作为表头；之前行视为标题/前置元数据。
    """
    try:
        # nrows 限制：表头检测只看前 max_check 行，没必要把整个文件读进内存。
        # 不加这一行，3000 行的文件也要全量解析；8 个 sheet 的文件更会重复读 8 遍。
        raw = _read_raw(file_path, header=None, sheet_name=sheet_name,
                        nrows=max_check + 2)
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


# TBD 表头识别阈值：表头约 52 列，非空 ≥ 30 视为候选表头行
_HEADER_MIN_COLS = 30
_HEADER_MIN_KEYWORDS = 3


def detect_tbd_header_row(file_path: str | os.PathLike[str], max_check: int = 10,
                          sheet_name: str | int | None = None) -> int:
    """自动识别 TBD 表头行（0-based）。

    策略：读前 max_check 行原始数据，返回**第一个**满足
    「非空单元格 ≥ 30 且 关键词命中 ≥ 3」的行号。
    - 前置标题行非空极少（通常 1 个），表头行突然跳增到 52 列左右
    - 取第一个而非最高分：数据行虽也 52 列，但排在表头之后
    - 找不到时退化为 smart_header_row 关键词打分；仍失败返回 0（原行为）
    """
    # 统一规范化为字符串路径：调用方可能传入 pathlib.Path（如 core/tbd_tagger.py），
    # os.fspath 对 str 原样返回，对 PathLike 转成 str，保证后续 splitext/pandas 调用类型一致
    file_path = os.fspath(file_path)
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        return 0  # CSV 无前置标题行，第一行即表头

    try:
        # 同上：TBD 表头检测只需看前 max_check 行，限制读取行数避免全量解析
        raw = _read_raw(file_path, header=None, sheet_name=sheet_name,
                        nrows=max_check + 2)
    except Exception:
        return 0

    if raw.empty or len(raw.columns) < 2:
        return 0

    for i in range(min(len(raw), max_check)):
        non_empty = 0
        kw_score = 0
        for c in raw.iloc[i]:
            if pd.isna(c):
                continue
            s = str(c).strip()
            if not s:
                continue
            non_empty += 1
            if any(kw in s for kw in HEADER_KEYWORDS):
                kw_score += 1
        if non_empty >= _HEADER_MIN_COLS and kw_score >= _HEADER_MIN_KEYWORDS:
            return i

    # 兜底：关键词打分
    return smart_header_row(file_path, max_check=max_check, sheet_name=sheet_name)


def list_excel_sheets(file_path: str) -> list[str]:
    """获取 Excel 文件中所有工作表名。CSV 文件返回空列表"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        return []
    if ext == ".xls":
        # xlrd 只读 .xls，需要先 import 检查
        try:
            import xlrd
            with xlrd.open_workbook(file_path) as wb:
                return wb.sheet_names()
        except Exception:
            return []
    try:
        with pd.ExcelFile(file_path) as xls:
            return list(xls.sheet_names)
    except Exception:
        return []


def _match_sheet_by_name(sheets: list[str], keywords: list[str]) -> str | None:
    """按 sheet 名匹配关键词：先精确（去首尾空格、大小写不敏感），后包含；
    无命中返回 None"""
    kw_lower = [k.strip().lower() for k in keywords if k and k.strip()]
    if not kw_lower:
        return None
    stripped = [(s, s.strip().lower()) for s in sheets]
    for s, low in stripped:
        if low in kw_lower:
            return s
    for s, low in stripped:
        if any(k in low for k in kw_lower):
            return s
    return None


def find_best_sheet(file_path: str, name_keywords: list[str] | None = None) -> str | None:
    """在多 sheet 文件中自动选择最佳 sheet。

    name_keywords 非空时优先按 sheet 名匹配（如凭证抽查传 ["序时账", "TBD"]）：
    1. sheet 名精确等于某关键词（去首尾空格、大小写不敏感）
    2. sheet 名包含某关键词
    3. 无命中则回退到原有表头关键词打分逻辑

    未传 name_keywords 时行为与旧版一致（纯表头打分）。
    如果只有 1 个 sheet 直接返回。"""
    sheets = list_excel_sheets(file_path)
    if not sheets:
        return None
    if len(sheets) == 1:
        return sheets[0]
    if name_keywords:
        hit = _match_sheet_by_name(sheets, name_keywords)
        if hit:
            return hit
    best = None
    best_score = -1
    for s in sheets:
        try:
            row = smart_header_row(file_path, sheet_name=s)
            # 只读表头附近的行就够算分，不必全量加载（这是多 sheet 大文件卡顿的根因）
            raw = _read_raw(file_path, header=None, sheet_name=s,
                            nrows=row + 2)
            if raw.empty or row >= len(raw):
                continue
            score = sum(
                1 for c in raw.iloc[row]
                if pd.notna(c) and any(kw in str(c) for kw in HEADER_KEYWORDS)
            )
            if score > best_score:
                best_score = score
                best = s
        except Exception:
            continue
    return best if best is not None else sheets[0]


def _read_raw(file_path: str, **kwargs) -> pd.DataFrame:
    ext = os.path.splitext(file_path)[1].lower()
    sheet_name = kwargs.pop("sheet_name", None)
    if ext == ".csv":
        for enc in ["utf-8", "gbk", "gb18030", "utf-8-sig"]:
            try:
                return pd.read_csv(file_path, encoding=enc, dtype=str, **kwargs)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(file_path, dtype=str, **kwargs)
    return pd.read_excel(file_path, sheet_name=sheet_name, dtype=str, **kwargs) if sheet_name else pd.read_excel(file_path, dtype=str, **kwargs)


def read_table_file(path: str, sheet: str | None = None, header_row: int = 0) -> pd.DataFrame:
    """统一读取 Excel/CSV 文件（UI 层公共函数）

    支持 .xlsx/.xls/.xlsm/.csv，自动尝试多种编码。
    """
    if path.lower().endswith(('.xlsx', '.xls', '.xlsm')):
        if sheet:
            df = pd.read_excel(path, sheet_name=sheet, header=header_row, dtype=str)
        else:
            df = pd.read_excel(path, header=header_row, dtype=str)
    else:
        for enc in ["utf-8-sig", "utf-8", "gbk", "gb18030"]:
            try:
                df = pd.read_csv(path, header=header_row, dtype=str, encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            df = pd.read_csv(path, header=header_row, dtype=str)
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def strip_illegal_excel_chars(df: pd.DataFrame) -> pd.DataFrame:
    """移除 Excel/openpyxl 不接受的控制字符（CSV 数据常见，如 \x0b/\x0c）。

    openpyxl 写入含这类字符的字符串会报 "xx cannot be used in worksheets"。
    只处理字符串列，其他类型不受影响。
    """
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    def _clean(v):
        return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v

    out = df.copy()
    for col in out.columns:
        # 用 is_string_dtype 判断而不是 dtype == object：pandas 3.x 读 CSV 默认返回
        # StringDtype（不再是 object），用旧写法会漏清洗，导致 openpyxl 保存报错
        if pd.api.types.is_string_dtype(out[col]):
            out[col] = out[col].map(_clean)
    return out


def sanitize_csv_cells(df: pd.DataFrame) -> pd.DataFrame:
    """CSV 公式注入防护：对以 = + @ 开头的非数值字符串加单引号前缀。

    - 只处理字符串类型（不碰数值列）
    - 不含 '-' 前缀，避免把负数转成文本
    - 非数值的 =/+@ 开头字符串才消毒
    """
    def _fix(v):
        if isinstance(v, str) and v.startswith(("=", "+", "@")):
            return "'" + v
        return v

    out = df.copy()
    for col in out.columns:
        # 同时兼容传统 object 列和 pandas 的 StringDtype 列。
        if pd.api.types.is_string_dtype(out[col]):
            out[col] = out[col].map(_fix)
    return out


def safe_name(name: str, fallback: str = "unnamed") -> str:
    """文件名/目录名消毒：移除跨平台非法字符。

    替换 Windows 非法字符 / \\ : * ? " < > | 和空白。
    """
    import re as _re
    cleaned = _re.sub(r'[\\/:*?"<>|\s]', "_", str(name))
    cleaned = cleaned.strip("_")
    return cleaned or fallback


def write_dataframe_atomic(df: pd.DataFrame, target, **kwargs) -> Path:
    """把 DataFrame 原子地写入 xlsx/csv：先写临时文件，成功后 os.replace。

    解决两个问题：
    1. P1-7 中途失败不留半成品：先写同目录的临时文件，成功后再原子替换。
       若中途抛异常，原文件保持原样，且清理掉临时文件。
    2. P2-5 xlsx 公式注入：openpyxl 会把以 = 开头的字符串当公式执行。
       这里把所有字符串单元格强制标记为文本类型，同时剔除 openpyxl
       不接受的控制字符，避免保存报错。数值列不受影响。

    参数:
        df: 待写数据
        target: 目标路径（.xlsx 或 .csv，按扩展名决定写哪种）
        **kwargs: 透传给 to_csv（如 encoding="utf-8-sig"）
    """
    import os as _os
    import tempfile as _tempfile

    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower()
    # 临时文件必须和目标同目录，否则 os.replace 跨分区不是原子操作
    fd, temp_name = _tempfile.mkstemp(suffix=suffix, dir=str(target.parent))
    _os.close(fd)
    try:
        if suffix == ".csv":
            # CSV 走已有的公式消毒逻辑（= + @ 前缀加单引号）
            df = sanitize_csv_cells(strip_illegal_excel_chars(df))
            df.to_csv(temp_name, index=False, **kwargs)
        else:
            clean = strip_illegal_excel_chars(df)
            clean.to_excel(temp_name, index=False)
            # to_excel 后逐单元格把字符串标记为文本类型，防止 Excel 当公式执行
            import openpyxl as _op
            wb = _op.load_workbook(temp_name)
            try:
                for ws in wb.worksheets:
                    for row in ws.iter_rows():
                        for cell in row:
                            if isinstance(cell.value, str):
                                cell.value = ILLEGAL_CHARACTERS_RE.sub("", cell.value)
                                cell.data_type = "s"
                wb.save(temp_name)
            finally:
                wb.close()
        _os.replace(temp_name, target)
    finally:
        if _os.path.exists(temp_name):
            _os.unlink(temp_name)
    return target


def write_sheets_atomic(sheets: dict[str, pd.DataFrame], target) -> Path:
    """把多个 DataFrame 分 sheet 原子写入 xlsx，并做公式注入防护。

    与 write_dataframe_atomic 同族，但支持多 sheet（凭证抽查按一级科目分 sheet、
    银行流水核对分摘要/明细 sheet 都走这里）。
    先写临时文件，再逐单元格把字符串标记为文本，最后原子替换。

    参数:
        sheets: {sheet名: DataFrame}。sheet 名的去重/截断由调用方先用
                unique_sheet_name 处理，本函数原样使用传入的名字。
        target: 目标 .xlsx 路径
    """
    import os as _os
    import tempfile as _tempfile

    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = _tempfile.mkstemp(suffix=".xlsx", dir=str(target.parent))
    _os.close(fd)
    try:
        with pd.ExcelWriter(temp_name, engine="openpyxl") as writer:
            if not sheets:
                # 空字典也要产出合法工作簿，写一个占位 sheet
                pd.DataFrame().to_excel(writer, sheet_name="Sheet1", index=False)
            for name, df in sheets.items():
                strip_illegal_excel_chars(df).to_excel(
                    writer, sheet_name=str(name), index=False)
        # 逐单元格把字符串标记为文本，防止 = 开头被 Excel 当公式执行
        import openpyxl as _op
        wb = _op.load_workbook(temp_name)
        try:
            for ws in wb.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str):
                            cell.value = ILLEGAL_CHARACTERS_RE.sub("", cell.value)
                            cell.data_type = "s"
            wb.save(temp_name)
        finally:
            wb.close()
        _os.replace(temp_name, target)
    finally:
        if _os.path.exists(temp_name):
            _os.unlink(temp_name)
    return target

# Excel 工作表名的硬性上限：超过 31 字符会被 Excel 拒绝
EXCEL_SHEET_NAME_MAX = 31

def unique_sheet_name(name: str, used: set[str], fallback: str = "Sheet") -> str:
    """生成不重复且不超过 31 字符的 Excel 工作表名。

    背景：按一级科目等字段分 sheet 保存时，直接用 str(name)[:31] 截断，
    若两个科目前 31 字符相同会撞名，openpyxl 会**静默覆盖**前一个 sheet，
    导致抽样/汇总数据丢失。本函数在截断后去重：重名时追加 _1、_2 序号后缀。

    参数:
        name: 原始名称（如一级科目名）
        used: 已占用名称集合，本函数会把生成的名字加入其中（就地修改）
        fallback: 名称为空时使用的兜底名
    返回:
        长度 ≤31 且在 used 中唯一的工作表名
    """
    base = str(name).strip() or fallback
    base = base[:EXCEL_SHEET_NAME_MAX]
    candidate = base
    counter = 1
    while candidate in used:
        suffix = f"_{counter}"
        # 后缀也占字符，所以主名要再截短，保证总长仍 ≤31
        candidate = base[:EXCEL_SHEET_NAME_MAX - len(suffix)] + suffix
        counter += 1
    used.add(candidate)
    return candidate


# ══════════════════════════════════════════════════════════════════
# 统一列识别关键字索引表 + 自动映射函数
# ══════════════════════════════════════════════════════════════════
# 所有工具共用：序时帐处理、凭证抽查、阿里TBD对方科目、银行流水核对（序时帐侧）。
# 写表约定（改表前必读）：
#   1. 字段顺序 = 认领顺序：排在前面的字段先挑列，挑中的列不会再分给后面的字段，
#      所以「科目代码」必须排在「科目名称」之前，防止笼统关键词重复命中同一列；
#   2. 每个字段的关键词按「精确 → 笼统」排列：更具体的关键词（如「科目代码」）
#      优先命中，笼统的关键词（如「代码」）只做兜底；
#   3. 匹配规则：列名中「包含」关键词（不区分大小写）即算命中。
COLUMN_KEYWORD_TABLE: dict[str, list[str]] = {
    "日期": ["日期", "date"],
    "凭证类型": ["凭证类型", "凭证种类", "类型", "类别", "kind", "type"],
    "凭证号": ["凭证号", "凭证编号", "单据编号", "编号", "voucher_no", "no"],
    "科目代码": [
        "科目代码", "科目编码", "会计科目代码", "科目编号",
        "账户编码", "总账编码", "account_code", "编码", "代码", "code",
    ],
    "科目名称": [
        "科目名称", "会计科目描述", "账户名称", "总账科目",
        "会计科目", "account_name", "name",
    ],
    "一级科目": ["一级科目", "一级", "报表科目", "打标"],
    "对方科目": ["对方科目"],
    "摘要": [
        # 精确的专用列名放最前面：阿里日记帐的摘要列叫「日记帐行说明」，
        # 如果文件里同时存在「日记帐摘要」等含「摘要」的列，
        # 必须让更精确的关键词先命中，否则笼统的「摘要」会抢先匹配错列
        "日记帐行说明", "摘要", "说明", "备注", "用途",
        "abstract", "description", "memo",
    ],
    "借方金额": ["借方金额", "本币借项发生额", "借方", "debit", "dr"],
    "贷方金额": ["贷方金额", "本币贷项发生额", "贷方", "credit", "cr"],
    "交易对手": [
        "交易对手", "对方户名", "对方单位", "对手", "往来单位",
        "客商", "客户名称", "客户",
    ],
}

# 银行流水专用关键字索引表（银行侧字段与序时帐不同，单独一张表）
BANKFLOW_KEYWORD_TABLE: dict[str, list[str]] = {
    "日期": ["交易日期", "交易时间", "日期", "date"],
    "收入金额": ["收入", "贷方", "转入", "进账", "credit"],
    "支出金额": ["支出", "借方", "转出", "出账", "debit"],
    "交易对手": [
        "对方户名", "对方单位", "交易对手", "对手", "客户名称",
        "客户", "往来单位", "客商",
    ],
    "摘要": ["摘要", "备注", "用途"],
}


def auto_map_columns(
    columns,
    fields: list[str] | None = None,
    keyword_table: dict[str, list[str]] | None = None,
) -> dict[str, str]:
    """按「关键字精确度优先」自动把列名映射到标准字段。

    参数:
        columns: 列名列表（直接传 DataFrame 的 df.columns 即可）
        fields: 只匹配这些标准字段；None 表示匹配表中全部字段
        keyword_table: 关键字索引表；None 用默认的 COLUMN_KEYWORD_TABLE
    返回:
        {标准字段: 命中的列名}；未命中的字段不出现在结果里。

    匹配规则（解决「关键字互相包含导致错配」的问题）:
        1. 先汇总所有候选匹配，再按「列名完全相等 → 关键词更长 → 关键字表顺序」排序；
        2. 每个字段和每一列最多认领一次，避免两个标准字段映射到同一列；
        3. 同等优先级时，按字段、关键词及原始列的顺序稳定选择。
    """
    table = keyword_table if keyword_table is not None else COLUMN_KEYWORD_TABLE
    field_order = [f for f in table if fields is None or f in fields]
    col_list = [str(c) for c in columns]
    candidates: list[tuple[tuple[int, int, int, int, int], str, str]] = []

    for field_index, field in enumerate(field_order):
        for keyword_index, keyword in enumerate(table[field]):
            keyword_lower = keyword.lower()
            for column_index, column in enumerate(col_list):
                column_lower = column.lower()
                if keyword_lower not in column_lower:
                    continue
                # 完全相等优先；随后优先更具体（更长）的关键词。
                priority = (
                    0 if column_lower == keyword_lower else 1,
                    -len(keyword_lower),
                    field_index,
                    keyword_index,
                    column_index,
                )
                candidates.append((priority, field, column))

    claimed_fields: set[str] = set()
    claimed_columns: set[str] = set()
    matches: dict[str, str] = {}
    for _, field, column in sorted(candidates):
        if field in claimed_fields or column in claimed_columns:
            continue
        matches[field] = column
        claimed_fields.add(field)
        claimed_columns.add(column)

    # 调用方依然按关键字表中的标准字段顺序遍历结果，保持 UI 映射稳定。
    return {field: matches[field] for field in field_order if field in matches}
