"""TBD 合并汇总引擎 — 纯逻辑，零 UI 依赖

功能：
1. 读取多个 TBD 文件（xlsx/xlsm/csv）
2. 检查表头一致性
3. 检查单据编号重复（跨文件）
4. 合并生成汇总 TBD（支持保存为 Excel 或 CSV）

注意：输入文件已打过标，本引擎不涉及科目代码匹配。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.utils import detect_tbd_header_row

# 单据编号候选列（按优先级）
DOC_NO_CANDIDATES = ["单据编号", "凭证编号", "单据号", "凭证号", "日记帐行号"]

EXCEL_EXTS = {".xlsx", ".xlsm", ".xls", ".xltx"}


def read_tbd_file(file_path: str) -> pd.DataFrame:
    """读取 TBD 文件，支持 xlsx/xlsm/csv

    Excel：自动识别表头行（可能在第一行或第三行等，不固定）。
    CSV：第一行即表头。
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        for enc in ["utf-8-sig", "utf-8", "gbk", "gb18030"]:
            try:
                return pd.read_csv(file_path, dtype=str, encoding=enc)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(file_path, dtype=str)
    # Excel：自动识别表头行
    header_row = detect_tbd_header_row(file_path)
    return pd.read_excel(file_path, dtype=str, header=header_row)


@dataclass
class MergeIssue:
    """合并检查问题"""
    file: str
    issue_type: str   # "read_error" | "header" | "duplicate"
    detail: str


@dataclass
class MergeResult:
    """合并结果"""
    total_files: int = 0
    total_rows: int = 0
    issues: list[MergeIssue] = field(default_factory=list)
    duplicated_numbers: list[str] = field(default_factory=list)
    merged_df: pd.DataFrame | None = None
    doc_col: str = ""


class TBDMergeEngine:
    """TBD 合并汇总引擎"""

    def check_and_merge(self, data_files: list[str], log=None) -> MergeResult:
        """读取、检查、合并 TBD 文件（支持 xlsx/csv）"""
        log = log or (lambda msg: None)
        result = MergeResult(total_files=len(data_files))

        if not data_files:
            raise ValueError("未提供任何 TBD 文件")

        # ── 1. 读取所有文件 + 表头一致性检查 ──
        dfs: list[pd.DataFrame] = []
        reference_cols: list[str] | None = None
        file_cols: list[str] = []

        for file in data_files:
            fname = os.path.basename(file)
            try:
                df = read_tbd_file(file)
            except Exception as e:
                result.issues.append(MergeIssue(fname, "read_error", f"读取失败: {e}"))
                log(f"[❌] {fname} 读取失败: {e}")
                continue

            cols = [str(c).strip() for c in df.columns]
            df.columns = cols
            dfs.append(df)
            file_cols.append(fname)

            if reference_cols is None:
                reference_cols = cols
            elif set(cols) != set(reference_cols):
                missing = set(reference_cols) - set(cols)
                extra = set(cols) - set(reference_cols)
                detail = f"列不一致: 缺 {sorted(missing)} / 多 {sorted(extra)}"
                result.issues.append(MergeIssue(fname, "header", detail))
                log(f"[⚠️] {fname} 表头不一致: {detail}")

        if not dfs:
            raise ValueError("所有文件读取失败，无法继续")

        # ── 2. 检测单据编号列 ──
        merged = pd.concat(dfs, ignore_index=True)
        doc_col = ""
        if reference_cols:
            for cand in DOC_NO_CANDIDATES:
                if cand in reference_cols:
                    doc_col = cand
                    break
        result.doc_col = doc_col

        # ── 3. 单据编号重复检查 ──
        if doc_col:
            seen: dict[str, list[str]] = {}
            for file, df in zip(data_files, dfs):
                fname = os.path.basename(file)
                if doc_col in df.columns:
                    for val in df[doc_col].dropna().astype(str).str.strip():
                        if val and val.lower() != "nan":
                            seen.setdefault(val, []).append(fname)

            dup_nums = [k for k, v in seen.items() if len(set(v)) > 1]
            result.duplicated_numbers = dup_nums
            for num in dup_nums[:20]:
                files_in = "、".join(sorted(set(seen[num])))
                result.issues.append(MergeIssue(
                    ", ".join(sorted(set(seen[num]))), "duplicate",
                    f"单据编号 {num} 在文件 {files_in} 中重复"
                ))
                log(f"[⚠️] 单据编号 {num} 在文件 {files_in} 中重复")
            if len(dup_nums) > 20:
                log(f"[⚠️] ...共 {len(dup_nums)} 个重复单据编号")
        else:
            log("[ℹ️] 未找到单据编号列，跳过重复检查")

        # ── 4. 合并 ──
        result.merged_df = merged
        result.total_rows = len(merged)
        log(f"[✅] 合并完成: {len(dfs)} 个文件, {len(merged)} 行")
        return result

    def merge_to_file(self, result: MergeResult, output_path: str) -> Path:
        """保存合并结果。扩展名决定格式：
        .xlsx → Excel；.csv → CSV（无行数限制，推荐大数据量用）
        """
        if result.merged_df is None:
            raise ValueError("无合并数据")
        out: Path = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        ext = out.suffix.lower()

        if ext == ".csv":
            from core.utils import sanitize_csv_cells
            sanitize_csv_cells(result.merged_df).to_csv(out, index=False, encoding="utf-8-sig")
        else:
            result.merged_df.to_excel(out, index=False)
        return out
