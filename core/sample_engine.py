"""凭证抽样引擎 — 纯逻辑，零 UI 依赖

功能：
1. 科目过滤（指定代码/名称、一级科目、模糊匹配）
2. 抽样规则（按金额、按日期、按比例、全量）
3. 调用 journal_engine 计算对方科目
4. 输出 6 列抽查底稿
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

# ── 科目过滤 ──

@dataclass
class SubjectFilter:
    """科目过滤器基类"""
    mode: str = ""   # "all" | "specific" | "toplevel" | "fuzzy"

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str) -> pd.Series:
        """返回布尔 Series，True 表示该行通过过滤"""
        if self.mode == "all":
            return pd.Series([True] * len(df), index=df.index)
        raise NotImplementedError

    @staticmethod
    def _normalize(text: str) -> str:
        return str(text).strip()

    @staticmethod
    def _split_tokens(text: str) -> list[str]:
        """按逗号、换行或空白分词"""
        return [t.strip() for t in re.split(r'[,，\n\r\s]+', str(text)) if t.strip()]


class SpecificFilter(SubjectFilter):
    """指定代码/名称列表：精确匹配（任一 token 命中代码或名称即通过）"""
    def __init__(self, tokens: list[str]):
        super().__init__(mode="specific")
        self.tokens = [t for t in tokens if t]

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str) -> pd.Series:
        if not self.tokens:
            return pd.Series([True] * len(df), index=df.index)
        codes = df[code_col].astype(str).str.strip()
        names = df[name_col].astype(str).str.strip() if name_col else codes
        mask = pd.Series([False] * len(df), index=df.index)
        for tok in self.tokens:
            mask |= (codes == tok) | (names == tok)
        return mask


class TopLevelFilter(SubjectFilter):
    """一级科目：智能识别代码前缀/名称前缀"""
    def __init__(self, prefix: str):
        super().__init__(mode="toplevel")
        self.prefix = prefix.strip()

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str) -> pd.Series:
        if not self.prefix:
            return pd.Series([True] * len(df), index=df.index)
        codes = df[code_col].astype(str).str.strip()
        names = df[name_col].astype(str).str.strip() if name_col else codes

        # 纯数字 → 当作代码前缀（如 1002 匹配 1002, 1002.01, 1002.01.01）
        if self.prefix.isdigit():
            return codes.str.startswith(self.prefix)
        # 否则 → 名称前缀匹配（如 "银行存款" 匹配 "银行存款-工行"）
        return names.str.startswith(self.prefix)


class FuzzyFilter(SubjectFilter):
    """模糊匹配：关键词在代码或名称任一字段中含子串即匹配"""
    def __init__(self, keywords: list[str]):
        super().__init__(mode="fuzzy")
        self.keywords = [k for k in keywords if k]

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str) -> pd.Series:
        if not self.keywords:
            return pd.Series([True] * len(df), index=df.index)
        codes = df[code_col].astype(str).str.strip()
        names = df[name_col].astype(str).str.strip() if name_col else codes
        mask = pd.Series([False] * len(df), index=df.index)
        for kw in self.keywords:
            mask |= codes.str.contains(kw, na=False) | names.str.contains(kw, na=False)
        return mask


def build_subject_filter(mode: str, value: str) -> SubjectFilter:
    """根据 UI 选择构建过滤器"""
    if mode == "all":
        return SubjectFilter(mode="all")
    tokens = SubjectFilter._split_tokens(value)
    if mode == "specific":
        return SpecificFilter(tokens)
    if mode == "toplevel":
        # 一级科目只取第一个 token
        return TopLevelFilter(tokens[0] if tokens else "")
    if mode == "fuzzy":
        return FuzzyFilter(tokens)
    return SubjectFilter(mode=mode)


# ── 抽样规则 ──

@dataclass
class SampleRule:
    """抽样规则基类"""
    mode: str = ""   # "amount" | "date" | "ratio" | "extreme" | "full"
    group_col: str = ""   # 非空时，按该列分组后逐组应用 sample()

    def sample(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if self.group_col and self.group_col in df.columns:
            results = []
            for _, group in df.groupby(self.group_col):
                results.append(self._sample_one(group, amount_col))
            if not results:
                return df.iloc[0:0]
            return pd.concat(results, ignore_index=True)
        return self._sample_one(df, amount_col)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        raise NotImplementedError


class AmountRule(SampleRule):
    """按金额抽样：大额阈值（全部抽）+ 小额比例（随机）"""
    def __init__(self, big_threshold: float, small_ratio: float):
        super().__init__(mode="amount")
        self.big_threshold = float(big_threshold)
        self.small_ratio = float(small_ratio)  # 0-1

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        amts = df[amount_col].abs()
        big_mask = amts >= self.big_threshold
        big_df = df[big_mask]
        small_df = df[~big_mask]
        if self.small_ratio <= 0:
            return big_df
        if self.small_ratio >= 1:
            return df
        sample_n = max(1, int(round(len(small_df) * self.small_ratio)))
        sampled_small = small_df.sample(n=min(sample_n, len(small_df)), random_state=42)
        return pd.concat([big_df, sampled_small], ignore_index=True)


class DateRule(SampleRule):
    """按日期抽样（凭证检查用）：每月均匀抽 N 笔"""
    def __init__(self, per_month_count: int):
        super().__init__(mode="date")
        self.per_month_count = int(per_month_count)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if "_month_" not in df.columns:
            return df.copy()
        per_month = int(self.per_month_count)
        if per_month <= 0:
            return df.copy()
        result = []
        for _month, group in df.groupby("_month_"):
            n = min(per_month, len(group))
            result.append(group.sample(n=n, random_state=42))
        return pd.concat(result, ignore_index=True) if result else df.iloc[0:0]


class CutoffRule(SampleRule):
    """截止测试：按日期段 + 金额下限过滤，返回全部匹配行

    用于审计截止测试（如年末前后 3 天 + 金额大于重要性水平）。
    start_date / end_date: 格式 YYYY-MM-DD（如 2025-12-26）
    min_amount: 金额绝对值下限，留空/0 表示不限
    """
    def __init__(self, start_date: str = "", end_date: str = "", min_amount: float = 0):
        super().__init__(mode="cutoff")
        self.start_date = str(start_date or "").strip()
        self.end_date = str(end_date or "").strip()
        self.min_amount = float(min_amount or 0)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        # 1. 日期段过滤
        if self.start_date or self.end_date:
            if "__dt__" not in df.columns:
                return df.iloc[0:0]
            mask = pd.Series(True, index=df.index)
            dt = df["__dt__"]
            if self.start_date:
                mask &= (dt >= pd.to_datetime(self.start_date))
            if self.end_date:
                mask &= (dt <= pd.to_datetime(self.end_date))
            df = df[mask]

        # 2. 金额下限过滤（按绝对值）
        if self.min_amount > 0:
            df = df[df[amount_col].abs() >= self.min_amount]

        # 3. 全部返回（不做每月分组）
        return df


class RatioRule(SampleRule):
    """按比例抽样：整体随机抽 X%"""
    def __init__(self, percentage: float, min_count: int = 1):
        super().__init__(mode="ratio")
        self.percentage = float(percentage)
        self.min_count = int(min_count)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if self.percentage >= 1:
            return df.copy()
        if self.percentage <= 0:
            return df.iloc[0:0]
        n = max(self.min_count, int(round(len(df) * self.percentage)))
        n = min(n, len(df))
        return df.sample(n=n, random_state=42)


class MaxCountRule(SampleRule):
    """最大 N 笔：按金额降序取前 N 笔"""
    def __init__(self, max_count: int):
        super().__init__(mode="max_count")
        self.max_count = int(max_count)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if self.max_count <= 0:
            return df.iloc[0:0]
        n = min(self.max_count, len(df))
        df_sorted = df.sort_values(amount_col, key=abs, ascending=False)
        return df_sorted.head(n).copy()


class ExtremeRule(SampleRule):
    """两端抽样：金额绝对值最大N笔 + 最小N笔，剩余按比例/指定补抽"""
    def __init__(self, top_n: int, bottom_n: int, fill_mode: str, fill_value: float,
                 group_col: str = ""):
        super().__init__(mode="extreme", group_col=group_col)
        self.top_n = int(top_n)
        self.bottom_n = int(bottom_n)
        self.fill_mode = fill_mode
        self.fill_value = float(fill_value)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if df.empty:
            return df
        df_sorted = df.sort_values(amount_col, key=abs, ascending=False)
        top = df_sorted.head(self.top_n)
        bottom = df_sorted.tail(self.bottom_n)
        mandatory_ids = set(top.index) | set(bottom.index)
        remaining = df[~df.index.isin(mandatory_ids)]
        if remaining.empty:
            return pd.concat([top, bottom]).drop_duplicates()

        if self.fill_mode == "ratio":
            n_extra = int(round(len(remaining) * self.fill_value))
        else:
            n_extra = int(self.fill_value)
        n_extra = max(0, min(n_extra, len(remaining)))
        if n_extra == 0:
            return pd.concat([top, bottom]).drop_duplicates()
        extra = remaining.sample(n=n_extra, random_state=42)
        return pd.concat([top, bottom, extra], ignore_index=True)


class FullRule(SampleRule):
    """全量（不抽样）"""
    def __init__(self):
        super().__init__(mode="full")

    def sample(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        return df.copy()


def _first_level_code(code: str) -> str:
    """从科目代码提取一级代码（分隔符取首段，纯数字取前4位）"""
    code = str(code).strip()
    for sep in [".", "-", "/", "_"]:
        if sep in code:
            return code.split(sep)[0]
    if code and code.isdigit() and len(code) >= 4:
        return code[:4]
    return code


def build_sample_rule(mode: str, params: dict) -> SampleRule:
    """根据 UI 选择构建抽样规则"""
    if mode == "amount":
        return AmountRule(
            big_threshold=params.get("big_threshold", 50000),
            small_ratio=params.get("small_ratio", 0.1),
        )
    if mode == "date":
        return DateRule(per_month_count=params.get("per_month_count", 5))
    if mode == "cutoff":
        return CutoffRule(
            start_date=params.get("start_date", ""),
            end_date=params.get("end_date", ""),
            min_amount=params.get("min_amount", 0),
        )
    if mode == "ratio":
        return RatioRule(
            percentage=params.get("percentage", 0.05),
            min_count=params.get("min_count", 1),
        )
    if mode == "extreme":
        rule = ExtremeRule(
            top_n=params.get("top_n", 10),
            bottom_n=params.get("bottom_n", 5),
            fill_mode=params.get("fill_mode", "ratio"),
            fill_value=params.get("fill_value", 0.1),
        )
        rule.group_col = params.get("group_col", "")
        return rule
    if mode == "full":
        return FullRule()
    return SampleRule(mode=mode)


# ── 主处理流程 ──

@dataclass
class SampleConfig:
    """抽样配置"""
    subject_filter: SubjectFilter
    sample_rule: SampleRule
    date_col: str = ""
    voucher_col: str = ""
    summary_col: str = ""
    account_code_col: str = ""
    account_name_col: str = ""
    level1_col: str = ""      # 一级科目列（用户索引后优先使用）
    debit_col: str = ""
    credit_col: str = ""
    abstract_col: str = ""


def execute_sampling(
    df: pd.DataFrame,
    config: SampleConfig,
    counterpart_engine,   # journal_engine.JournalEngine 实例
) -> pd.DataFrame:
    """执行完整抽样流程，返回 6 列抽查底稿"""
    if df.empty:
        return pd.DataFrame(columns=[
            "日期", "凭证编号", "业务内容", "明细科目", "对方科目", "金额"
        ])

    # 1. 添加净额列
    df = df.copy()
    if config.debit_col and config.credit_col:
        debit = pd.to_numeric(df[config.debit_col], errors="coerce").fillna(0)
        credit = pd.to_numeric(df[config.credit_col], errors="coerce").fillna(0)
        df["__净额__"] = debit - credit
    else:
        df["__净额__"] = 0.0

    # 2. 添加月份/日期列（按日期抽样用）
    if config.date_col:
        dt = pd.to_datetime(df[config.date_col], errors="coerce")
        df["_month_"] = dt.dt.to_period("M")
        df["__dt__"] = dt

    # 2b. 计算对方科目（复用 journal_engine 逻辑）
    #     必须在科目过滤/抽样之前、在完整数据上计算：同凭证未通过过滤或
    #     未被抽中的反向行也要参与对方科目计算，否则抽查底稿中对方科目
    #     会因凭证不完整而大面积为空
    from core.journal_engine import ColumnMapping
    mapping = ColumnMapping(
        date=config.date_col,
        voucher_type="",
        voucher_no=config.voucher_col,
        debit=config.debit_col,
        credit=config.credit_col,
        account_code=config.account_code_col,
        account_name=config.account_name_col,
        abstract=config.abstract_col,
    )
    df_for_cp = df.reset_index(drop=True)   # 对齐 _compute_counterparts 的 RangeIndex 返回
    counterpart_series, _ = counterpart_engine._compute_counterparts(df_for_cp, mapping)
    df["__对方科目__"] = counterpart_series.values

    # 3. 科目过滤
    mask = config.subject_filter.apply(
        df, config.account_code_col, config.account_name_col
    )
    filtered = df[mask].copy()

    # 3b. 全科目 + 任意规则：按一级科目分组，逐组应用抽样规则
    if (config.subject_filter.mode == "all"
            and config.sample_rule.group_col == ""):
        # 优先用户索引的一级科目列，否则从科目代码推断
        if config.level1_col and config.level1_col in filtered.columns:
            group_col = config.level1_col
        elif config.account_code_col:
            filtered["__一级__"] = filtered[config.account_code_col].apply(_first_level_code)
            group_col = "__一级__"
        else:
            group_col = ""
        if group_col:
            config.sample_rule.group_col = group_col

    # 4. 抽样
    sampled = config.sample_rule.sample(filtered, "__净额__")
    sampled = sampled.reset_index(drop=True)

    # 6. 构建输出
    result = pd.DataFrame({
        "日期": sampled[config.date_col].astype(str) if config.date_col else "",
        "凭证编号": sampled[config.voucher_col].astype(str) if config.voucher_col else "",
        "业务内容": sampled[config.abstract_col].astype(str) if config.abstract_col else "",
        "明细科目": sampled[config.account_name_col].astype(str) if config.account_name_col else "",
        "对方科目": sampled["__对方科目__"].astype(str),
        "金额": sampled["__净额__"],
    })

    # 如果有一级科目分组列，追加到输出（用于按 sheet 分存）
    group_col = config.sample_rule.group_col
    if group_col and group_col in sampled.columns:
        result["一级科目"] = sampled[group_col].astype(str)

    return result.reset_index(drop=True)
