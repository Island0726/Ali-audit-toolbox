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
    # 摘要：用于补充匹配对方科目
    "abstract": ["摘要", "说明", "备注", "abstract", "description", "memo"],
}

# 内容模式
DATE_PATTERN = re.compile(r"^\d{4}[-/年.]?\d{1,2}[-/月.]?\d{1,2}")


@dataclass
class TableInfo:
    """表的识别信息"""
    df: pd.DataFrame
    header_row: int           # 表头行索引（0-based，从 raw 视角）
    title_rows: list[str]     # 表头之上的标题行内容（每行合并为单字符串）
    skip_rows: list[int]      # 需要跳过的行（如空行、合计行等）
    footer_rows: list[int]    # 表尾行（如合计行）

    def title_summary(self) -> str:
        if not self.title_rows:
            return ""
        return " | ".join(self.title_rows)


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
    abstract: str = ""    # 摘要列（用于补充匹配对方科目）


@dataclass
class HierarchyRule:
    """科目层级拆分规则"""
    separator: str | None = None   # 分隔符，如 '.' / '-' / None
    level_lens: list[int] = field(default_factory=list)  # 每级位数，如 [4, 2, 2, 2]
    sample_codes: list[str] = field(default_factory=list)
    # 代码 → 名称 映射（从科目余额表构建）
    code_to_name: dict[str, str] = field(default_factory=dict)

    def level_codes(self, code: str) -> list[str]:
        """将代码按规则拆分为各级累积代码（用于查名称表）
        返回最多 4 级代码，空字符串表示该级不存在。
        例: "6601.01.01" (sep='.') → ["6601", "6601.01", "6601.01.01", ""]
        """
        if not code:
            return ["", "", "", ""]
        code = str(code).strip()
        if self.separator:
            parts = code.split(self.separator)
            cumulative = []
            for i, _ in enumerate(parts):
                cumulative.append(self.separator.join(parts[:i + 1]))
        elif self.level_lens:
            cumulative = []
            i = 0
            for length in self.level_lens:
                if i + length <= len(code):
                    cumulative.append(code[:i + length])
                    i += length
                else:
                    cumulative.append("")
                    break
            if i < len(code):
                cumulative.append(code)
        else:
            cumulative = [code]
        while len(cumulative) < 4:
            cumulative.append("")
        return cumulative[:4]

    def split_code(self, code: str) -> list[str]:
        """旧接口：拆分返回代码本身（保留兼容）"""
        return self.level_codes(code)

    def resolve_name(self, code: str) -> str:
        """查代码对应的名称（找不到则返回代码本身）"""
        if not code:
            return ""
        return self.code_to_name.get(code, code)


@dataclass
class ProcessResult:
    """处理结果摘要"""
    total_rows: int = 0
    unique_vouchers: int = 0
    max_level: int = 0
    warnings: list[str] = field(default_factory=list)


class JournalEngine:
    """序时帐处理引擎"""

    # ── 智能表头检测 ──

    HEADER_KEYWORDS = [
        "日期", "凭证", "借", "贷", "科目", "摘要", "金额",
        "代码", "名称", "余额", "类型", "编号", "类别",
        "date", "voucher", "debit", "credit", "code", "name", "amount",
    ]

    FOOTER_KEYWORDS = ["合计", "总计", "小计", "total", "subtotal"]

    def detect_header_and_load(
        self, file_path: str, max_inspect_rows: int = 15,
        sheet_name: str | int | None = None,
    ) -> TableInfo | None:
        """智能读取表：自动检测表头行位置，跳过标题/空行/合计行

        Args:
            file_path: 文件路径
            max_inspect_rows: 最多检查前 N 行
            sheet_name: Excel 工作表名（None=自动选择最佳）
        Returns:
            TableInfo 或 None（读取失败）
        """
        from core.utils import smart_header_row, find_best_sheet
        if sheet_name is None and not file_path.lower().endswith('.csv'):
            sheet_name = find_best_sheet(file_path)
        header_row = smart_header_row(file_path, max_inspect_rows, sheet_name=sheet_name)
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".csv":
            raw = self._read_csv_raw(file_path)
        elif ext in [".xlsx", ".xls", ".xlsm"]:
            try:
                raw = pd.read_excel(file_path, header=None, sheet_name=sheet_name, dtype=str)
            except Exception:
                return None
        else:
            return None

        if raw.empty or len(raw.columns) < 2:
            return None

        # 1. 找表头行：哪一行命中关键词最多
        best_row = 0
        best_score = -1
        inspect_range = min(len(raw), max_inspect_rows)
        for i in range(inspect_range):
            row = raw.iloc[i]
            score = self._header_score(row)
            if score > best_score:
                best_score = score
                best_row = i

        # 如果最佳分数太低（没找到任何表头），就用第 0 行
        if best_score <= 0:
            best_row = 0

        # 2. 收集标题行（表头之上、含内容的行）
        title_rows = []
        for i in range(best_row):
            row = raw.iloc[i]
            non_empty = [str(c).strip() for c in row if pd.notna(c) and str(c).strip()]
            if non_empty:
                # 合并成单字符串作为标题
                merged = " | ".join(non_empty)
                title_rows.append(merged)

        # 3. 检测表尾行（合计行等）
        skip_rows = []
        footer_rows = []
        for i in range(best_row + 1, len(raw)):
            row = raw.iloc[i]
            first_cell = str(row.iloc[0]).strip() if pd.notna(row.iloc[0]) else ""
            if not first_cell:
                # 空行
                non_empty_count = sum(
                    1 for c in row if pd.notna(c) and str(c).strip()
                )
                if non_empty_count == 0:
                    skip_rows.append(i)
                continue
            # 合计行
            if any(kw in first_cell for kw in self.FOOTER_KEYWORDS):
                footer_rows.append(i)
                skip_rows.append(i)

        # 4. 用检测到的行作为表头重新读
        all_skip = set([best_row] + skip_rows)  # best_row 是表头本身
        new_indices = [i for i in range(best_row + 1, len(raw)) if i not in set(skip_rows)]
        if new_indices:
            df = raw.iloc[new_indices].copy()
        else:
            df = raw.iloc[best_row + 1:].copy()
        df.columns = [str(c).strip() if pd.notna(c) else f"列{i+1}"
                       for i, c in enumerate(raw.iloc[best_row])]

        # 处理重复列名
        seen = {}
        new_cols = []
        for c in df.columns:
            if c in seen:
                seen[c] += 1
                new_cols.append(f"{c}_{seen[c]}")
            else:
                seen[c] = 0
                new_cols.append(c)
        df.columns = new_cols

        # 重置索引
        df = df.reset_index(drop=True)

        # 5. 处理多级表头
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [
                " / ".join(str(c) for c in col).strip(" /")
                for col in df.columns
            ]

        return TableInfo(
            df=df,
            header_row=best_row,
            title_rows=title_rows,
            skip_rows=skip_rows,
            footer_rows=footer_rows,
        )

    @staticmethod
    def _header_score(row: pd.Series) -> int:
        """一行作为表头的得分：含多少个常见表头关键词"""
        score = 0
        for cell in row:
            if pd.isna(cell):
                continue
            cell_str = str(cell).strip()
            for kw in JournalEngine.HEADER_KEYWORDS:
                if kw in cell_str:
                    score += 1
                    break
        return score

    @staticmethod
    def _read_csv_raw(file_path: str) -> pd.DataFrame:
        """读取 CSV 原始数据（不指定表头）"""
        for enc in ["utf-8", "gbk", "gb18030"]:
            try:
                return pd.read_csv(file_path, header=None, dtype=str, encoding=enc)
            except Exception:
                continue
        return pd.read_csv(file_path, header=None, dtype=str)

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

    def infer_hierarchy(
        self,
        balance_df: pd.DataFrame,
        code_col: str,
        name_col: str | None = None,
    ) -> HierarchyRule:
        """从科目余额表的代码列推断层级拆分规则

        如果提供 name_col，同时构建 code→name 映射，供后续按代码查名称。
        """
        codes = [
            str(c).strip() for c in balance_df[code_col].dropna().tolist()
            if str(c).strip()
        ]

        # 构建 code → name 映射（去重）
        code_to_name: dict[str, str] = {}
        if name_col and name_col in balance_df.columns:
            for _, row in balance_df.iterrows():
                code = str(row[code_col]).strip()
                name = str(row[name_col]).strip() if pd.notna(row[name_col]) else ""
                if code and name:
                    code_to_name[code] = name

        if not codes:
            return HierarchyRule(code_to_name=code_to_name)

        # 检测分隔符
        for sep in [".", "-", "/", "_", "\\"]:
            if any(sep in c for c in codes):
                return HierarchyRule(
                    separator=sep,
                    level_lens=[],
                    sample_codes=sorted(set(codes))[:10],
                    code_to_name=code_to_name,
                )

        # 无分隔符：尝试按代码长度递进
        lengths = sorted(set(len(c) for c in codes))
        if len(lengths) >= 2:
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
                code_to_name=code_to_name,
            )

        return HierarchyRule(
            separator=None,
            level_lens=[lengths[0]] if lengths else [],
            sample_codes=sorted(set(codes))[:10],
            code_to_name=code_to_name,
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

        unique_id = self._generate_unique_ids(df, mapping)
        levels = self._split_levels(df, mapping, hierarchy)
        counterpart, self._last_debug = self._compute_counterparts(df, mapping)
        df = self._insert_columns(df, unique_id, levels, counterpart, mapping)

        return df

    def get_last_debug(self) -> dict:
        """获取上次 process 的调试信息"""
        return getattr(self, "_last_debug", {})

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
        """按 hierarchy 规则将科目代码拆为 4 级，返回各级名称（查表）

        填充规则：三级为空 → 用二级；四级为空 → 用三级
        """
        levels_df = self._compute_level_names(df, mapping, hierarchy)
        return self._fill_level_gaps(levels_df)

    def _compute_level_names(
        self,
        df: pd.DataFrame,
        mapping: ColumnMapping,
        hierarchy: HierarchyRule,
    ) -> pd.DataFrame:
        if not mapping.account_code:
            return pd.DataFrame({
                "一级科目": [""] * len(df),
                "二级科目": [""] * len(df),
                "三级科目": [""] * len(df),
                "四级科目": [""] * len(df),
            })

        codes = df[mapping.account_code].fillna("").astype(str)
        rows = []
        for code in codes:
            levels = hierarchy.level_codes(code)
            names = [hierarchy.resolve_name(lv) for lv in levels]
            rows.append(names)
        return pd.DataFrame(
            rows,
            columns=["一级科目", "二级科目", "三级科目", "四级科目"],
        )

    @staticmethod
    def _fill_level_gaps(levels_df: pd.DataFrame) -> pd.DataFrame:
        """三级空 → 用二级填充；四级空 → 用三级填充"""
        result = levels_df.copy()

        for i in range(len(result)):
            # 三级空 → 用二级
            if not result.at[i, "三级科目"] and result.at[i, "二级科目"]:
                result.at[i, "三级科目"] = result.at[i, "二级科目"]
            # 四级空 → 用三级
            if not result.at[i, "四级科目"] and result.at[i, "三级科目"]:
                result.at[i, "四级科目"] = result.at[i, "三级科目"]
        return result

    def _compute_counterparts(
        self, df: pd.DataFrame, mapping: ColumnMapping
    ) -> tuple[pd.Series, dict]:
        """计算对方科目：同凭证反向行科目用 / 拼接

        处理 3 种场景：
        1. 普通分录：借方行的对方=所有贷方科目，贷方行反之
        2. 红字冲销（借贷两列同号同值）：同行即视为对方
        3. 单边凭证：对方为空，记录在 debug 中

        返回 (counterparts_series, debug_info)
        """
        debug = {"empty_total": 0, "empty_reasons": {}, "voucher_count": 0,
                  "red_letter_count": 0}
        if not mapping.voucher_no or not mapping.account_name:
            return pd.Series([""] * len(df)), debug

        key_cols = [mapping.voucher_no]
        if mapping.date:
            key_cols.insert(0, mapping.date)
        if mapping.voucher_type:
            key_cols.insert(0, mapping.voucher_type)

        df_temp = df.copy()
        keys = df_temp[key_cols].fillna("").astype(str).agg("|".join, axis=1)
        # 防御：部分 pandas 版本 agg 可能返回 DataFrame
        if isinstance(keys, pd.DataFrame):
            keys = keys.iloc[:, 0]
            keys = pd.Series(keys.values.flatten(), index=df_temp.index)
        df_temp["__key__"] = keys
        if mapping.debit:
            df_temp["__debit__"] = (
                pd.to_numeric(df_temp[mapping.debit], errors="coerce").fillna(0)
            )
        else:
            df_temp["__debit__"] = 0
        if mapping.credit:
            df_temp["__credit__"] = (
                pd.to_numeric(df_temp[mapping.credit], errors="coerce").fillna(0)
            )
        else:
            df_temp["__credit__"] = 0
        df_temp["__acct__"] = (
            df_temp[mapping.account_name].fillna("").astype(str).str.strip()
        )

        results = [""] * len(df_temp)

        for key, group in df_temp.groupby("__key__"):
            debug["voucher_count"] += 1

            # 按摘要划分子组（一个摘要 = 一个业务表达）
            if mapping.abstract and mapping.abstract in df_temp.columns:
                df_temp["__abstract__"] = (
                    df_temp[mapping.abstract].fillna("").astype(str).str.strip()
                )
                groups = list(df_temp[df_temp["__key__"] == key].groupby("__abstract__", dropna=False))
            else:
                groups = [("", group)]

            for abs_key, sub_group in groups:
                # 1) 在子组内找对方
                # 2) 子组无对方时，回退到整个凭证的其他子组

                # 预收集整个凭证下的所有行（用于回退）
                all_rows_in_voucher = []
                for _, vr in groups:
                    all_rows_in_voucher.extend(vr.to_dict("records"))

                for idx, row in sub_group.iterrows():
                    own_debit = row["__debit__"] != 0
                    own_credit = row["__credit__"] != 0
                    own_ambiguous = own_debit and own_credit

                    # 第一优先：子组内的对方
                    sub_counterparts = self._collect_counterparts(
                        row, sub_group, exclude_self=True
                    )

                    if sub_counterparts:
                        counterpart_accts = sub_counterparts
                    else:
                        # 子组内无对方，回退到整个凭证
                        voucher_df = pd.DataFrame(all_rows_in_voucher)
                        counterpart_accts = self._collect_counterparts(
                            row, voucher_df, exclude_self=True,
                            exclude_keys={row["__key__"] + "||" + abs_key} if abs_key else set(),
                        )

                    all_accts = sorted(set(counterpart_accts))
                    results[idx] = " / ".join(all_accts)

                    if own_ambiguous:
                        debug["red_letter_count"] += 1

                    if not results[idx]:
                        debug["empty_total"] += 1
                        if not own_debit and not own_credit:
                            reason = "借贷均为0"
                        else:
                            reason = "同凭证无对方行"
                        debug["empty_reasons"][reason] = debug["empty_reasons"].get(reason, 0) + 1

        return pd.Series(results), debug

    def _collect_counterparts(
        self,
        row: pd.Series,
        group: pd.DataFrame,
        exclude_self: bool = True,
        exclude_keys: set[str] | None = None,
    ) -> list[str]:
        """在指定行集合内，根据本行方向找对方科目列表

        优先级：
        1. 反向方向行（借方行找贷方）
        2. 红字冲销行（借贷双向行）
        3. 同向方向行（单边凭证，兜底）
        """
        own_debit = row["__debit__"] != 0
        own_credit = row["__credit__"] != 0
        own_ambiguous = own_debit and own_credit
        own_acct = str(row["__acct__"]).strip() if row["__acct__"] else ""

        if own_ambiguous:
            raw = [r["__acct__"] for _, r in self._iter_rows(row, group, exclude_self, exclude_keys)]
            return [a for a in raw if a and a != own_acct]

        # 第一轮：反向行 + 红字冲销行
        opposite_accts: list[str] = []
        for _, other_row in self._iter_rows(row, group, exclude_self, exclude_keys):
            other_debit = other_row["__debit__"] != 0
            other_credit = other_row["__credit__"] != 0
            other_ambiguous = other_debit and other_credit
            if other_ambiguous:
                opposite_accts.append(other_row["__acct__"])
            elif own_debit and not own_credit and other_credit and not other_debit:
                opposite_accts.append(other_row["__acct__"])
            elif own_credit and not own_debit and other_debit and not other_credit:
                opposite_accts.append(other_row["__acct__"])

        if opposite_accts:
            return [a for a in opposite_accts if a and a != own_acct]

        # 第二轮（兜底）：同向方向行（单边凭证）
        same_accts: list[str] = []
        for _, other_row in self._iter_rows(row, group, exclude_self, exclude_keys):
            other_debit = other_row["__debit__"] != 0
            other_credit = other_row["__credit__"] != 0
            if own_debit and not own_credit and other_debit and not other_credit:
                same_accts.append(other_row["__acct__"])
            elif own_credit and not own_debit and other_credit and not other_debit:
                same_accts.append(other_row["__acct__"])

        return [a for a in same_accts if a and a != own_acct]

    def _iter_rows(self, row: pd.Series, group: pd.DataFrame, exclude_self: bool, exclude_keys: set[str] | None):
        """生成满足条件的行迭代器"""
        for _, other_row in group.iterrows():
            if exclude_self and other_row.name == row.name:
                continue
            if exclude_keys and other_row.get("__full_key__") in exclude_keys:
                continue
            if not other_row["__acct__"]:
                continue
            yield _, other_row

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