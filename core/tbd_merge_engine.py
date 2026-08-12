"""TBD 合并汇总引擎 — 纯逻辑，零 UI 依赖

功能：
1. 读取多个 TBD 文件
2. 检查表头一致性
3. 检查单据编号重复（跨文件）
4. 合并生成汇总 TBD
5. 复用 tag_tbd 重新生成税务四费表、分月分项损益表
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.tbd_tagger import tag_tbd, TaggerError


# 单据编号候选列（按优先级）
DOC_NO_CANDIDATES = ["单据编号", "凭证编号", "单据号", "凭证号", "日记帐行号"]


@dataclass
class MergeIssue:
    """合并检查问题"""
    file: str
    issue_type: str   # "header" | "duplicate"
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
        """读取、检查、合并 TBD 文件

        Args:
            data_files: TBD xlsx 文件列表
            log: 日志回调（可选）

        Returns:
            MergeResult
        """
        log = log or (lambda msg: None)
        result = MergeResult(total_files=len(data_files))

        if not data_files:
            raise TaggerError("未提供任何 TBD 文件")

        # ── 1. 读取所有文件 + 表头一致性检查 ──
        dfs: list[pd.DataFrame] = []
        reference_cols: list[str] | None = None

        for file in data_files:
            fname = os.path.basename(file)
            try:
                df = pd.read_excel(file, dtype=str)
            except Exception as e:
                result.issues.append(MergeIssue(fname, "read_error", f"读取失败: {e}"))
                log(f"[❌] {fname} 读取失败: {e}")
                continue

            cols = [str(c).strip() for c in df.columns]
            df.columns = cols
            dfs.append(df)

            if reference_cols is None:
                reference_cols = cols
            elif set(cols) != set(reference_cols):
                # 表头不一致
                missing = set(reference_cols) - set(cols)
                extra = set(cols) - set(reference_cols)
                detail = f"列不一致: 缺 {sorted(missing)} / 多 {sorted(extra)}"
                result.issues.append(MergeIssue(fname, "header", detail))
                log(f"[⚠️] {fname} 表头不一致: {detail}")

        if not dfs:
            raise TaggerError("所有文件读取失败，无法继续")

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
            # 记录每个单据编号出现在哪些文件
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
                    f"单据编号 {num} 在多个文件出现: {files_in}"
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
        """将合并结果保存为汇总 TBD 文件"""
        if result.merged_df is None:
            raise TaggerError("无合并数据")
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.merged_df.to_excel(output_path, index=False)
        return output_path

    def regenerate_reports(
        self,
        merged_file: str,
        acct_table_path: str,
        sector_name: str,
        project_period: str,
        output_dir: str,
        log=None,
    ) -> dict:
        """用合并后的 TBD 重新生成税务四费表、分月分项损益表

        直接复用 tag_tbd（传合并文件作为唯一数据源）。
        """
        log = log or (lambda msg: None)
        return tag_tbd(
            [merged_file],
            acct_table_path,
            sector_name,
            project_period,
            output_dir,
            log=log,
        )