"""序时帐处理引擎 — 纯逻辑，零 UI 依赖

功能:
1. 智能识别列（日期、凭证类型/编号、借/贷金额、科目代码/名称）
2. 从科目余额表推断科目层级规律
3. 生成唯一凭证号（YYYY-MM-凭证类型-编号）
4. 按推断规律拆分科目代码为 4 级
5. 计算对方科目（同组其他行次科目汇总，按凭证编号+摘要分组）
"""
from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core.utils import auto_map_columns

# 列识别：复用 core/utils.py 的统一关键字索引表（所有工具共用一份）。
# 这里只维护「统一表中的中文字段名 → ColumnMapping 英文属性名」的对应关系。
FIELD_TO_ATTR: dict[str, str] = {
    "日期": "date",
    "凭证类型": "voucher_type",
    "凭证号": "voucher_no",
    "借方金额": "debit",
    "贷方金额": "credit",
    "科目代码": "account_code",
    "科目名称": "account_name",
    # 摘要：用于补充匹配对方科目
    "摘要": "abstract",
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
        from core.utils import find_best_sheet
        if sheet_name is None and not file_path.lower().endswith('.csv'):
            sheet_name = find_best_sheet(file_path)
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
        new_indices = [i for i in range(best_row + 1, len(raw)) if i not in set(skip_rows)]
        if new_indices:
            df = raw.iloc[new_indices].copy()
        else:
            df = raw.iloc[best_row + 1:].copy()
        df.columns = [str(c).strip() if pd.notna(c) else f"列{i+1}"
                       for i, c in enumerate(raw.iloc[best_row])]

        # 处理重复列名
        seen: dict[str, int] = {}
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

        # 阶段 1：按列名关键词匹配（统一关键字表：关键字精确度优先 + 列认领防重叠）
        auto = auto_map_columns(cols, fields=list(FIELD_TO_ATTR))
        for field_name, attr in FIELD_TO_ATTR.items():
            setattr(mapping, attr, auto.get(field_name, ""))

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

        # 凭证编号：纯数字补零，混合格式保留原文（避免 A-01/B-01 被剔成 01 撞号）
        voucher_nos = df[mapping.voucher_no].astype(str).str.strip()

        def pad4(s):
            if s.isdigit():
                return f"{int(s):04d}"
            return s  # 非纯数字（如 A-01）保留原文

        padded = voucher_nos.apply(pad4)

        unique_id = year_str + "-" + month_str + "-" + type_col + "-" + padded
        # 撞号检测：同一个唯一凭证号对应了多个**不同的原始凭证号**，
        # 说明补零/类型占位把原本不同的凭证合并了。同一张凭证的多个借贷行
        # 原始凭证号相同，不算撞号。这里只记录提示，不替用户改写凭证号——
        # 因为「补零统一格式」和「保留原文区分凭证」哪个对，只有看原始账套才知道。
        self._voucher_collisions = self._detect_voucher_collisions(unique_id, voucher_nos)
        return unique_id

    @staticmethod
    def _detect_voucher_collisions(unique_id: pd.Series,
                                    raw_voucher_nos: pd.Series) -> list[str]:
        """返回唯一凭证号撞号的中文提示列表；无撞号返回空列表。"""
        probe = pd.DataFrame({"uid": unique_id.to_numpy(),
                              "raw": raw_voucher_nos.to_numpy()})
        probe = probe[probe["uid"].astype(str) != ""]
        if probe.empty:
            return []
        nunique = probe.groupby("uid")["raw"].nunique()
        collided = nunique[nunique > 1]
        messages = []
        for uid in list(collided.index)[:20]:
            raws = sorted(probe.loc[probe["uid"] == uid, "raw"].unique())
            messages.append(
                f"唯一凭证号 [{uid}] 对应了多个原始凭证号 {raws}，"
                f"可能是补零或凭证类型未映射导致的撞号，请核对原始凭证"
            )
        return messages

    def get_voucher_collisions(self) -> list[str]:
        """取回最近一次生成唯一凭证号时检测到的撞号提示。"""
        return getattr(self, "_voucher_collisions", [])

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
        """计算对方科目：同组其他行次科目用 / 拼接

        规则（按优先级）：
        1. 凭证编号 + 摘要 + 金额 相同的行构成一组（同一笔业务的借贷行，
           行金额 = 借方非0取借方，否则取贷方），对方科目 = 组内其他行次的科目；
        2. 规则 1 取不到对方时，回退到 凭证编号 + 摘要 子组
           （仅摘要非空的行参与），对方科目 = 子组内其他行次的科目；
        3. 仍取不到（无摘要 / 摘要为空 / 组内只有本行）时，按凭证编号
           整张凭证为一组，对方科目 = 组内其他行次的科目（排除本行科目）；
        4. 组内借贷存在同科目时，对方科目 = 组内其他行次科目（仅排除本行）；
        5. 单边凭证（只有借方或只有贷方发生额）时，对方科目 = 组内其他
           行次科目（仅排除本行）。

        实现：组级统计用全局 groupby 一次算完，行循环只做集合运算，
        整体 O(n)。避免按凭证逐次 pandas 运算导致超大凭证（数万行同单据
        编号）卡死数小时。

        返回 (counterparts_series, debug_info)
        """
        debug = {"empty_total": 0, "empty_reasons": {}, "voucher_count": 0,
                  "red_letter_count": 0}
        if not mapping.voucher_no or not mapping.account_name:
            return pd.Series([""] * len(df)), debug

        key_cols = [mapping.voucher_no]
        if mapping.voucher_type:
            key_cols.insert(0, mapping.voucher_type)
        # 注意：日期不参与分组 —— 组 key = [凭证类型|]凭证号，摘要子组 = 凭证号|摘要

        # ── 列提取（向量化）──
        if mapping.debit:
            debit = pd.to_numeric(df[mapping.debit], errors="coerce").fillna(0)
        else:
            debit = pd.Series(0.0, index=df.index)
        if mapping.credit:
            credit = pd.to_numeric(df[mapping.credit], errors="coerce").fillna(0)
        else:
            credit = pd.Series(0.0, index=df.index)
        acct = df[mapping.account_name].fillna("").astype(str).str.strip()
        has_abstract = bool(mapping.abstract and mapping.abstract in df.columns)
        if has_abstract:
            abstract = df[mapping.abstract].fillna("").astype(str).str.strip()
        else:
            abstract = None

        # 凭证 key（向量化拼接）
        key = df[key_cols[0]].fillna("").astype(str)
        for col in key_cols[1:]:
            key = key.str.cat(df[col].fillna("").astype(str), sep="|")

        # 行金额：借方非0取借方，否则取贷方（同一笔业务的借贷行金额一致）
        amount = np.where(debit.to_numpy() != 0, debit.to_numpy(), credit.to_numpy())
        work = pd.DataFrame({
            "key": key.to_numpy(),
            "dnz": debit.ne(0).to_numpy(),
            "cnz": credit.ne(0).to_numpy(),
            "nz": (debit.ne(0) | credit.ne(0)).to_numpy(),
            "acct": acct.to_numpy(),
            "amount": amount,
        })
        if has_abstract:
            work["abstract"] = abstract.to_numpy()
        n = len(work)

        # 凭证级统计（规则 3 的组 = key）
        gid_arr, mode_map, aset_map, count_map = self._group_meta(work, ["key"])

        # 摘要子组统计（规则 2 的组 = key + abstract，仅摘要非空的行参与）
        gid1 = np.full(n, -1, dtype=np.int64)
        if has_abstract:
            r1_mask = work["abstract"].ne("").to_numpy()
            r1_work = work.iloc[r1_mask.nonzero()[0]]
            gid1_arr, mode1_map, aset1_map, count1_map = self._group_meta(
                r1_work, ["key", "abstract"],
            )
            gid1[r1_mask] = gid1_arr
        else:
            mode1_map = aset1_map = count1_map = {}
            r1_mask = np.zeros(n, dtype=bool)

        # 金额子组统计（规则 1 的组 = key + abstract + amount，仅摘要非空的行参与；
        # 同一笔业务的借贷行金额一致，金额分层可隔离同摘要下的多笔不同金额业务）
        gid0 = np.full(n, -1, dtype=np.int64)
        if has_abstract and len(r1_work):
            gid0_arr, mode0_map, aset0_map, count0_map = self._group_meta(
                r1_work, ["key", "abstract", "amount"],
            )
            gid0[r1_mask] = gid0_arr
        else:
            mode0_map = aset0_map = count0_map = {}

        # ── 行循环：只做集合运算 ──
        dnz_arr = work["dnz"].to_numpy()
        cnz_arr = work["cnz"].to_numpy()
        acct_arr = work["acct"].to_numpy()

        results = [""] * n
        empty_total = 0
        empty_reasons: Counter = Counter()
        red_letter = 0

        for i in range(n):
            d = dnz_arr[i]
            c = cnz_arr[i]
            if not d and not c:
                results[i] = ""
                empty_total += 1
                empty_reasons["借贷均为0"] += 1
                continue
            if d and c:
                red_letter += 1

            own = acct_arr[i]
            g = gid_arr[i]
            out: list[str] = []

            # 规则 1：优先在 (凭证编号+摘要+金额) 子组内取
            if r1_mask[i]:
                g0 = int(gid0[i])
                out = self._accounts_for(own, g0, aset0_map, count0_map, mode0_map[g0])

            # 规则 2：金额子组取不到 → 回退 (凭证编号+摘要) 子组
            if not out and r1_mask[i]:
                g1 = int(gid1[i])
                out = self._accounts_for(own, g1, aset1_map, count1_map, mode1_map[g1])

            # 规则 3：子组取不到 → 回退整张凭证
            if not out:
                out = self._accounts_for(own, g, aset_map, count_map, mode_map[g])

            results[i] = " / ".join(out)

            if not results[i]:
                empty_total += 1
                empty_reasons["同凭证无对方行"] += 1

        debug["voucher_count"] = len(mode_map)
        debug["red_letter_count"] = red_letter
        debug["empty_total"] = empty_total
        debug["empty_reasons"] = dict(empty_reasons)
        return pd.Series(results, index=df.index), debug

    @staticmethod
    def _group_meta(
        work: pd.DataFrame, group_cols: list[str],
    ) -> tuple[np.ndarray, dict, dict, dict]:
        """全局分组统计（一次 groupby 完成，避免按组逐次 pandas 运算）

        返回 (gid_arr, mode_map, aset_map, count_map)
        - gid_arr: 每行所属组 id（int，按组首次出现顺序）
        - mode_map: {gid: "default" | "all_others"}
        - aset_map: {gid: set[科目]}（仅借贷非 0 的行）
        - count_map: {(gid, 科目): 行数}（仅借贷非 0 的行）
        """
        g = work.groupby(group_cols, sort=False)
        keys_list = list(g.groups.keys())
        gid_of = {k: i for i, k in enumerate(keys_list)}

        # 显式按组 key 分配 gid：GroupBy.ngroup() 的编号顺序在大组数时与
        # g.groups 首次出现顺序不一致，直接用它会导致 gid 与组映射错位
        # 注意 g.groups[k] 返回的是行标签，需经 index 映射为行位置
        gid_arr = np.empty(len(work), dtype=np.int64)
        for gid, k in enumerate(keys_list):
            positions = work.index.get_indexer(g.groups[k])
            gid_arr[np.asarray(positions, dtype=np.int64)] = gid

        has_d = g["dnz"].any()
        has_c = g["cnz"].any()

        nz = work[work["nz"]]
        uniq = nz.groupby(group_cols, sort=False)["acct"].unique()
        dset = nz[nz["dnz"]].groupby(group_cols, sort=False)["acct"].unique()
        cset = nz[nz["cnz"]].groupby(group_cols, sort=False)["acct"].unique()
        counts = nz.groupby([*group_cols, "acct"], sort=False).size()

        mode_map: dict[int, str] = {}
        aset_map: dict[int, set[str]] = {}
        for k in keys_list:
            gid = gid_of[k]
            single_sided = not (bool(has_d[k]) and bool(has_c[k]))
            cross = bool(set(dset.get(k, ())) & set(cset.get(k, ())))
            mode_map[gid] = "all_others" if (single_sided or cross) else "default"
            aset_map[gid] = set(uniq.get(k, ()))

        count_map: dict[tuple[int, str], int] = {}
        for labels, cnt in zip(counts.index, counts.values):
            gkey = labels[0] if len(group_cols) == 1 else tuple(labels[:len(group_cols)])
            count_map[(gid_of[gkey], labels[len(group_cols)])] = int(cnt)

        return gid_arr, mode_map, aset_map, count_map

    @staticmethod
    def _accounts_for(
        own_acct: str, gid: int, aset_map: dict, count_map: dict, mode: str,
    ) -> list[str]:
        """按模式从组内科目统计取本行对方科目（已排序去重）

        - mode="default": 排除本行科目（规则 1/2）
        - mode="all_others": 仅排除本行（规则 3/4）——若本行是组内唯一持有该
          科目的行，则该科目被排除；否则（其他行也持有）保留
        """
        own = str(own_acct).strip()
        aset = aset_map[gid]
        if mode == "default":
            return sorted(aset - {own})
        result = set(aset)
        if count_map.get((gid, own), 0) == 1:
            result.discard(own)   # 本行是唯一持有该科目的行 → 视为无其他行持有
        return sorted(result)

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
