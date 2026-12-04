"""输出完整账龄底稿；原始文本保持文本，写入临时文件成功后原子替换。"""
from __future__ import annotations

import os
import tempfile
from decimal import Decimal
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from core.aging_types import AgingResult


def _write_tables(tables: list[tuple[str, pd.DataFrame]], target: str | Path) -> Path:
    """所有文本强制写为字符串，避免单位名称等被Excel当公式执行。"""
    target = Path(target)
    if target.suffix.lower() != ".xlsx":
        raise ValueError("导出文件必须为 .xlsx")
    wb = Workbook()
    wb.remove(wb.active)
    try:
        for name, frame in tables:
            if len(frame) > 1_048_575:
                raise ValueError(f"{name}超过Excel单表行数上限")
            ws = wb.create_sheet(name)
            ws.append([str(c) for c in frame.columns])
            for cell in ws[1]:
                cell.data_type = "s"
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="315B7D")
            for row in frame.itertuples(index=False, name=None):
                values = [None if pd.isna(v) else float(v) if isinstance(v, Decimal) else v for v in row]
                ws.append([ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in values])
                for col, value in enumerate(values, 1):
                    cell = ws.cell(ws.max_row, col)
                    if isinstance(value, str):
                        cell.data_type = "s"
                    elif isinstance(value, (float, Decimal)):
                        cell.number_format = "0.00%" if str(frame.columns[col-1]) in ("坏账率", "覆盖率") else '#,##0.00;[Red]-#,##0.00'
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for i, col in enumerate(frame.columns, 1):
                ws.column_dimensions[get_column_letter(i)].width = min(35, max(14, len(str(col))*2 + 4))
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(suffix=".xlsx", dir=target.parent)
        os.close(fd)
        try:
            wb.save(temp_name)
            os.replace(temp_name, target)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
    finally:
        wb.close()
    return target


def export_result(result: AgingResult, target: str | Path) -> Path:
    """导出汇总、可追溯明细、未测算项、覆盖率与当次参数。"""
    return _write_tables([
        ("明细", result.detail), ("汇总", result.summary), ("未结明细", result.outstanding),
        ("勾稽", result.reconciliation), ("坏账测算", result.bad_debt),
        ("函证选样", result.samples), ("选样覆盖", result.coverage),
        ("参数", pd.DataFrame(list(result.metadata.items()), columns=["参数", "值"])),
    ], target)


def export_to_workbook(detail, summary, reconciliation, bad_debt, samples, target_path):
    """兼容分表调用；界面默认使用包含全部来源信息的 export_result。"""
    return _write_tables([(name, frame if frame is not None else pd.DataFrame()) for name, frame in
                          [("明细", detail), ("汇总", summary), ("勾稽", reconciliation),
                           ("坏账测算", bad_debt), ("函证选样", samples)]], target_path)
