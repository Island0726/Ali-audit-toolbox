"""通用工具函数 — 跨模块共享"""
from __future__ import annotations

import os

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
        raw = _read_raw(file_path, header=None, sheet_name=sheet_name)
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


def detect_tbd_header_row(file_path: str, max_check: int = 10,
                          sheet_name: str | int | None = None) -> int:
    """自动识别 TBD 表头行（0-based）。

    策略：读前 max_check 行原始数据，返回**第一个**满足
    「非空单元格 ≥ 30 且 关键词命中 ≥ 3」的行号。
    - 前置标题行非空极少（通常 1 个），表头行突然跳增到 52 列左右
    - 取第一个而非最高分：数据行虽也 52 列，但排在表头之后
    - 找不到时退化为 smart_header_row 关键词打分；仍失败返回 0（原行为）
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        return 0  # CSV 无前置标题行，第一行即表头

    try:
        raw = _read_raw(file_path, header=None, sheet_name=sheet_name)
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


def find_best_sheet(file_path: str) -> str | None:
    """在多 sheet 文件中自动选择最佳 sheet：含表头关键词最多行的 sheet。
    如果只有 1 个 sheet 直接返回。"""
    sheets = list_excel_sheets(file_path)
    if not sheets:
        return None
    if len(sheets) == 1:
        return sheets[0]
    best = None
    best_score = -1
    for s in sheets:
        try:
            row = smart_header_row(file_path, sheet_name=s)
            raw = _read_raw(file_path, header=None, sheet_name=s)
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
        if out[col].dtype == object:  # 只处理字符串列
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
