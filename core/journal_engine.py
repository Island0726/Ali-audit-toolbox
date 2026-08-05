"""序时帐处理引擎 — 纯逻辑，零 UI 依赖

功能:
1. 智能识别列（日期、凭证类型/编号、借/贷金额、科目代码/名称）
2. 从科目余额表推断科目层级规律
3. 生成唯一凭证号（YYYY-MM-凭证类型-编号）
4. 按推断规律拆分科目代码为 4 级
5. 计算对方科目（同凭证所有反向行科目汇总）
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import pandas as pd


# 列识别关键词
COLUMN_KEYWORDS: dict[str, list[str]] = {
    "date": ["日期", "凭证日期", "业务日期", "记帐日期", "记账日期", "date"],
    "voucher_type": ["凭证类型", "凭证种类", "类型", "类别", "kind", "type"],
    "voucher_no": ["凭证号", "凭证编号", "编号", "voucher_no", "no"],
    "debit": ["借方", "借方金额", "debit", "dr"],
    "credit": ["贷方", "贷方金额", "credit", "cr"],
    # 顺序很重要：先匹配更具体的名称，避免「科目」同时匹配代码和名称
    "account_code": [
        "科目代码", "科目编码", "账户编码", "总账编码",
        "account_code", "code", "编码", "代码",
    ],
    "account_name": [
        "科目名称", "账户名称", "总账科目", "会计科目",
        "account_name", "name",
    ],
}

# 内容模式
DATE_PATTERN = re.compile(r"^\d{4}[-/年.]?\d{1,2}[-/月.]?\d{1,2}")


@dataclass
class ColumnMapping:
    """列映射结果"""
    date: str = ""
    voucher_type: str = ""
    voucher_no: str = ""
    debit: str = ""
    credit: str = ""
    account_code: str = ""
    account_name: str = ""


@dataclass
class HierarchyRule:
    """科目层级拆分规则"""
    separator: str | None = None   # 分隔符，如 '.' / '-' / None
    level_lens: list[int] = field(default_factory=list)  # 每级位数，如 [4, 2, 2, 2]
    sample_codes: list[str] = field(default_factory=list)

    def split_code(self, code: str) -> list[str]:
        """将代码按规则拆分为各级列表"""
        if not code:
            return ["", "", "", ""]
        code = str(code).strip()
        if self.separator:
            parts = code.split(self.separator)
        elif self.level_lens:
            parts = []
            i = 0
            for length in self.level_lens:
                if i + length <= len(code):
                    parts.append(code[i:i + length])
                    i += length
                else:
                    parts.append("")
            if i < len(code):
                parts.append(code[i:])  # 剩余部分
        else:
            parts = [code]
        # 补齐到 4 级
        while len(parts) < 4:
            parts.append("")
        return parts[:4]


@dataclass
class ProcessResult:
    """处理结果摘要"""
    total_rows: int = 0
    unique_vouchers: int = 0
    max_level: int = 0
    warnings: list[str] = field(default_factory=list)


class JournalEngine:
    """序时帐处理引擎"""

    # ── 列识别 ──

    def detect_columns(self, df: pd.DataFrame) -> ColumnMapping:
        """根据列名 + 内容模式自动识别各字段对应的列"""
        mapping = ColumnMapping()
        cols = list(df.columns)

        # 阶段 1：按列名关键词匹配
        for field_name, keywords in COLUMN_KEYWORDS.items():
            for col in cols:
                col_str = str(col).strip().lower()
                for kw in keywords:
                    if kw.lower() in col_str:
                        if not getattr(mapping, field_name):
                            setattr(mapping, field_name, col)
                            break
                if getattr(mapping, field_name):
                    break

        # 阶段 2：内容模式兜底（针对日期）
        if not mapping.date:
            for col in cols:
                sample = df[col].dropna().astype(str).head(5)
                if any(DATE_PATTERN.match(str(s)) for s in sample):
                    mapping.date = col
                    break

        # 阶段 3：借/贷识别（排除"摘要"列干扰）
        if not mapping.debit or not mapping.credit:
            for col in cols:
                col_str = str(col).strip().lower()
                if "摘要" in col_str:
                    continue
                if "借" in col_str and not mapping.debit:
                    mapping.debit = col
                elif "贷" in col_str and not mapping.credit:
                    mapping.credit = col

        return mapping

    # ── 层级推断 ──

    def infer_hierarchy(self, balance_df: pd.DataFrame, code_col: str) -> HierarchyRule:
        """从科目余额表的代码列推断层级拆分规则"""
        codes = [
            str(c).strip() for c in balance_df[code_col].dropna().tolist()
            if str(c).strip()
        ]
        if not codes:
            return HierarchyRule()

        # 检测分隔符
        for sep in [".", "-", "/", "_", "\\"]:
            if any(sep in c for c in codes):
                max_levels = max(c.count(sep) + 1 for c in codes)
                return HierarchyRule(
                    separator=sep,
                    level_lens=[],
                    sample_codes=sorted(set(codes))[:10],
                )

        # 无分隔符：尝试按代码长度递进
        lengths = sorted(set(len(c) for c in codes))
        if len(lengths) >= 2:
            # 假设是按等级递增的代码长度
            level_lens = []
            prev = 0
            for ln in lengths:
                if ln > prev:
                    level_lens.append(ln - prev)
                    prev = ln
            return HierarchyRule(
                separator=None,
                level_lens=level_lens,
                sample_codes=sorted(set(codes))[:10],
            )

        return HierarchyRule(
            separator=None,
            level_lens=[lengths[0]] if lengths else [],
            sample_codes=sorted(set(codes))[:10],
        )

    # ── 处理 ──

    def process(
        self,
        df: pd.DataFrame,
        mapping: ColumnMapping,
        hierarchy: HierarchyRule,
    ) -> pd.DataFrame:
        """处理序时帐，返回带新列的 DataFrame"""
        df = df.copy()

        # 1. 生成唯一凭证号
        unique_id = self._generate_unique_ids(df, mapping)

        # 2. 拆分科目代码为 4 级
        levels = self._split_levels(df, mapping, hierarchy)

        # 3. 计算对方科目
        counterpart = self._compute_counterparts(df, mapping)

        # 4. 按指定位置插入新列
        df = self._insert_columns(df, unique_id, levels, counterpart, mapping)

        return df

    def _generate_unique_ids(
        self, df: pd.DataFrame, mapping: ColumnMapping
    ) -> pd.Series:
        """生成 YYYY-MM-凭证类型-编号 格式的唯一凭证号"""
        if not mapping.date or not mapping.voucher_no:
            return pd.Series([""] * len(df))

        # 提取日期
        dates = pd.to_datetime(df[mapping.date], errors="coerce")
        year_str = dates.dt.year.apply(lambda x: str(int(x)) if pd.notna(x) else "").astype(str)
        month_str = dates.dt.month.apply(
            lambda x: f"{int(x):02d}" if pd.notna(x) else ""
        ).astype(str)

        # 凭证类型（容错：空值填 "记"）
        if mapping.voucher_type:
            type_col = df[mapping.voucher_type].fillna("记").astype(str).str.strip()
            type_col = type_col.replace("", "记")
        else:
            type_col = pd.Series(["记"] * len(df))

        # 凭证编号：转 4 位字符串
        voucher_nos = df[mapping.voucher_no].astype(str).str.strip()
        # 移除可能的前缀空格或非数字字符
        voucher_nos_clean = voucher_nos.str.replace(r"\D", "", regex=True)

        def pad4(s):
            try:
                return f"{int(s):04d}"
            except Exception:
                return s

        padded = voucher_nos_clean.apply(pad4)

        return year_str + "-" + month_str + "-" + type_col + "-" + padded

    def _split_levels(
        self,
        df: pd.DataFrame,
        mapping: ColumnMapping,
        hierarchy: HierarchyRule,
    ) -> pd.DataFrame:
        """按 hierarchy 规则将科目代码拆分为 4 列"""
        if not mapping.account_code:
            return pd.DataFrame({
                "一级科目": [""] * len(df),
                "二级科目": [""] * len(df),
                "三级科目": [""] * len(df),
                "四级科目": [""] * len(df),
            })

        codes = df[mapping.account_code].fillna("").astype(str)
        rows = [hierarchy.split_code(c) for c in codes]
        return pd.DataFrame(
            rows,
            columns=["一级科目", "二级科目", "三级科目", "四级科目"],
        )

    def _compute_counterparts(
        self, df: pd.DataFrame, mapping: ColumnMapping
    ) -> pd.Series:
        """计算对方科目：同凭证反向行科目用 / 拼接"""
        if not mapping.voucher_no or not mapping.account_name:
            return pd.Series([""] * len(df))

        # 构凭证组 key：日期+凭证类型+凭证编号
        key_cols = [mapping.voucher_no]
        if mapping.date:
            key_cols.insert(0, mapping.date)
        if mapping.voucher_type:
            key_cols.insert(0, mapping.voucher_type)

        df_temp = df.copy()
        df_temp["__key__"] = df_temp[key_cols].fillna("").astype(str).agg("|".join, axis=1)
        df_temp["__debit__"] = pd.to_numeric(
            df_temp[mapping.debit], errors="coerce"
        ).fillna(0) if mapping.debit else 0
        df_temp["__credit__"] = pd.to_numeric(
            df_temp[mapping.credit], errors="coerce"
        ).fillna(0) if mapping.credit else 0
        df_temp["__acct__"] = (
            df_temp[mapping.account_name].fillna("").astype(str).str.strip()
        )

        results = [""] * len(df_temp)

        # 按凭证分组
        for key, group in df_temp.groupby("__key__"):
            debit_accts = sorted(set(
                row[mapping.account_name] for _, row in group.iterrows()
                if pd.notna(row.get("__debit__")) and row["__debit__"] > 0
            )) if mapping.account_name else []
            credit_accts = sorted(set(
                row[mapping.account_name] for _, row in group.iterrows()
                if pd.notna(row.get("__credit__")) and row["__credit__"] > 0
            )) if mapping.account_name else []

            for idx, row in group.iterrows():
                is_debit = mapping.debit and row["__debit__"] > 0
                is_credit = mapping.credit and row["__credit__"] > 0
                if is_debit and not is_credit:
                    results[idx] = " / ".join(credit_accts)
                elif is_credit and not is_debit:
                    results[idx] = " / ".join(debit_accts)
                else:
                    # 两边都有或都没 - 拼接对方
                    if is_debit:
                        results[idx] = " / ".join(credit_accts)
                    elif is_credit:
                        results[idx] = " / ".join(debit_accts)

        return pd.Series(results)

    def _insert_columns(
        self,
        df: pd.DataFrame,
        unique_id: pd.Series,
        levels: pd.DataFrame,
        counterpart: pd.Series,
        mapping: ColumnMapping,
    ) -> pd.DataFrame:
        """按指定位置插入新列"""
        new_df = df.copy()

        # 1. 唯一凭证号 → 凭证编号后一列
        if mapping.voucher_no and mapping.voucher_no in new_df.columns:
            insert_idx = list(new_df.columns).index(mapping.voucher_no) + 1
        else:
            insert_idx = len(new_df.columns)
        new_df.insert(insert_idx, "唯一凭证号", unique_id)

        # 2. 对方科目 → 贷方金额后一列
        if mapping.credit and mapping.credit in new_df.columns:
            insert_idx = list(new_df.columns).index(mapping.credit) + 1
        else:
            insert_idx = len(new_df.columns)
        new_df.insert(insert_idx, "对方科目", counterpart)

        # 3. 一级/二级/三级/四级科目 → 科目代码、科目名称之后
        # 找到科目代码后的位置（科目名称如果存在，则放在科目名称之后）
        if mapping.account_name and mapping.account_name in new_df.columns:
            insert_idx = list(new_df.columns).index(mapping.account_name) + 1
        elif mapping.account_code and mapping.account_code in new_df.columns:
            insert_idx = list(new_df.columns).index(mapping.account_code) + 1
        else:
            insert_idx = len(new_df.columns)
        for level_name in ["一级科目", "二级科目", "三级科目", "四级科目"]:
            new_df.insert(insert_idx, level_name, levels[level_name])
            insert_idx += 1

        return new_df