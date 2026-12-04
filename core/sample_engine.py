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

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str,
              level1_col: str = "") -> pd.Series:
        """返回布尔 Series，True 表示该行通过过滤

        level1_col: 映射的一级科目列（如报表科目）。仅 TopLevelFilter 使用，
                    传入后文字前缀改为按该列精确匹配。
        """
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

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str,
              level1_col: str = "") -> pd.Series:
        if not self.tokens:
            return pd.Series([True] * len(df), index=df.index)
        codes = df[code_col].astype(str).str.strip()
        names = df[name_col].astype(str).str.strip() if name_col else codes
        mask = pd.Series([False] * len(df), index=df.index)
        for tok in self.tokens:
            mask |= (codes == tok) | (names == tok)
        return mask


class TopLevelFilter(SubjectFilter):
    """一级科目：智能识别代码前缀/名称前缀

    匹配优先级（apply 时动态决定）:
    1. 输入纯数字 → 科目代码前缀（如 1002 匹配 1002, 1002.01, 1002.01.01）
    2. 输入文字且映射了一级科目列 → 按一级科目列精确匹配
       （如报表科目列=“使用权资产”能命中会计科目描述为
       “累计折旧-折旧-使用权资产”的行，两者报表科目相同）
    3. 其余情况 → 科目名称前缀匹配（如 “银行存款” 匹配 “银行存款-工行”）
    """
    def __init__(self, prefix: str):
        super().__init__(mode="toplevel")
        self.prefix = prefix.strip()

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str,
              level1_col: str = "") -> pd.Series:
        if not self.prefix:
            return pd.Series([True] * len(df), index=df.index)
        codes = df[code_col].astype(str).str.strip()
        names = df[name_col].astype(str).str.strip() if name_col else codes

        # 纯数字 → 当作代码前缀（如 1002 匹配 1002, 1002.01, 1002.01.01）
        if self.prefix.isdigit():
            return codes.str.startswith(self.prefix)

        # 映射了一级科目列 → 按该列精确匹配（打平打标口径差异，
        # 如“累计折旧-使用权资产”明细行的报表科目也是“使用权资产”）
        if level1_col and level1_col in df.columns:
            return df[level1_col].astype(str).str.strip() == self.prefix

        # 否则 → 名称前缀匹配（如 “银行存款” 匹配 “银行存款-工行”）
        return names.str.startswith(self.prefix)


class FuzzyFilter(SubjectFilter):
    """模糊匹配：关键词在代码或名称任一字段中含子串即匹配"""
    def __init__(self, keywords: list[str]):
        super().__init__(mode="fuzzy")
        self.keywords = [k for k in keywords if k]

    def apply(self, df: pd.DataFrame, code_col: str, name_col: str,
              level1_col: str = "") -> pd.Series:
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
    """两端抽样：最大N笔 + 最小N笔，剩余按比例/指定补抽

    value_mode 排序口径:
        "abs"    按净额绝对值（默认）：最大=绝对值最大，最小=绝对值最小
        "signed" 正负分开取：最大端=净额为正的行中最大前N笔，
                 最小端=净额为负的行中最小（最负）前N笔；
                 某方向不足N笔时全取该方向，不混入另一方向
    """
    def __init__(self, top_n: int, bottom_n: int, fill_mode: str, fill_value: float,
                 group_col: str = "", value_mode: str = "abs"):
        super().__init__(mode="extreme", group_col=group_col)
        self.top_n = int(top_n)
        self.bottom_n = int(bottom_n)
        self.fill_mode = fill_mode
        self.fill_value = float(fill_value)
        self.value_mode = value_mode if value_mode in ("abs", "signed") else "abs"

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if df.empty:
            return df
        if self.value_mode == "signed":
            # 带符号口径（正负分开取）：最大端只从正数取，最小端只从负数取，
            # 某方向不足N笔时全取该方向（净额为0的行已在预处理剔除）
            pos = df[df[amount_col] > 0]
            neg = df[df[amount_col] < 0]
            top = pos.sort_values(amount_col, ascending=False).head(self.top_n)
            bottom = neg.sort_values(amount_col, ascending=True).head(self.bottom_n)
        else:
            df_sorted = df.sort_values(amount_col, key=abs, ascending=False)
            top = df_sorted.head(self.top_n)
            bottom = df_sorted.tail(self.bottom_n)
        mandatory_ids = set(top.index) | set(bottom.index)
        remaining = df[~df.index.isin(mandatory_ids)]
        if remaining.empty:
            combined = pd.concat([top, bottom])
            return combined[~combined.index.duplicated(keep="first")].reset_index(drop=True)

        if self.fill_mode == "ratio":
            n_extra = int(round(len(remaining) * self.fill_value))
        else:
            n_extra = int(self.fill_value)
        n_extra = max(0, min(n_extra, len(remaining)))
        if n_extra == 0:
            combined = pd.concat([top, bottom])
            return combined[~combined.index.duplicated(keep="first")].reset_index(drop=True)
        extra = remaining.sample(n=n_extra, random_state=42)
        combined = pd.concat([top, bottom, extra])
        # 两端数量之和超过总行数时 top/bottom 可能重叠，按原始行索引去重
        combined = combined[~combined.index.duplicated(keep="first")]
        return combined.reset_index(drop=True)


class FullRule(SampleRule):
    """全量（不抽样）"""
    def __init__(self):
        super().__init__(mode="full")

    def sample(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        return df.copy()


def _parse_num(v) -> float | None:
    """宽容解析数字：支持空值、千分位逗号；失败返回 None"""
    s = str(v).strip().replace(",", "") if v not in (None, "") else ""
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


class StratifiedRule(SampleRule):
    """分层抽样：按金额绝对值划分最多 5 层，每层抽取指定数量

    - 区间闭合 [起, 止]，按净额绝对值匹配；起止反转时自动交换
    - 层区间重叠时，行按层 1→5 顺序归属到第一个命中的层，不会重复抽出
    - 起/止任一为空或非法的层跳过；数量留空或 ≤0 的层不抽
    - 层内凭证数 ≤ 设置数量时全量抽出
    - 抽取方式 pick_mode:
        "random"  每层随机抽取，不设固定种子，每次运行结果不同（不可复现）
        "top_n"   每层按金额绝对值降序取前 N 笔（大额优先，确定性）
    - 不在任何层区间内的行不进入抽查结果
    """

    def __init__(self, tiers: list[dict] | None, pick_mode: str = "random",
                 group_col: str = ""):
        # 与 ExtremeRule 保持一致：group_col 在构造时传入基类，
        # 避免调用方在构造后再手动挂属性（也是 mypy 类型错误的根因）
        super().__init__(mode="stratified", group_col=group_col)
        self.pick_mode = pick_mode if pick_mode in ("random", "top_n") else "random"
        self.tiers: list[tuple[float, float, int]] = []
        for t in tiers or []:
            s = _parse_num(t.get("start"))
            e = _parse_num(t.get("end"))
            c = _parse_num(t.get("count"))
            if s is None or e is None or c is None or c <= 0:
                continue
            self.tiers.append((min(s, e), max(s, e), int(c)))

    def _pick(self, tier_df: pd.DataFrame, n: int, amount_col: str) -> pd.DataFrame:
        if n >= len(tier_df):
            return tier_df.copy()
        if self.pick_mode == "top_n":
            return tier_df.sort_values(amount_col, key=abs, ascending=False).head(n)
        # 随机：不设固定种子，每次运行结果不同（审计抽样的不可预见性）
        return tier_df.sample(n=n)

    def _sample_one(self, df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
        if not self.tiers or df.empty:
            return df.iloc[0:0]
        amts = df[amount_col].abs()
        parts: list[pd.DataFrame] = []
        picked_idx: set = set()
        for lo, hi, count in self.tiers:
            mask = (amts >= lo) & (amts <= hi) & (~df.index.isin(picked_idx))
            tier_df = df[mask]
            if tier_df.empty:
                continue
            part = self._pick(tier_df, count, amount_col)
            picked_idx.update(part.index)
            parts.append(part)
        if not parts:
            return df.iloc[0:0]
        return pd.concat(parts, ignore_index=True)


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
        # group_col 直接在构造时传入，不再构造后赋值
        return ExtremeRule(
            top_n=params.get("top_n", 10),
            bottom_n=params.get("bottom_n", 5),
            fill_mode=params.get("fill_mode", "ratio"),
            fill_value=params.get("fill_value", 0.1),
            group_col=params.get("group_col", ""),
            value_mode=params.get("value_mode", "abs"),
        )
    if mode == "full":
        return FullRule()
    if mode == "stratified":
        # 直接返回，不复用上一分支的变量名 rule（否则 mypy 流式分析
        # 会把 rule 定型为 ExtremeRule，赋 StratifiedRule 时报 assignment 错误）
        return StratifiedRule(
            tiers=params.get("tiers", []),
            pick_mode=params.get("pick_mode", "random"),
            group_col=params.get("group_col", ""),
        )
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

    # 2b. 计算对方科目（与阿里TBD打标/对方科目工具完全同一口径）
    #     必须在科目过滤/抽样之前、在完整数据上计算：同凭证未通过过滤或
    #     未被抽中的反向行也要参与对方科目计算，否则抽查底稿中对方科目
    #     会因凭证不完整而大面积为空。
    # 取数规则：原始文件已有"对方科目"列时直接带出（保留业务系统口径）；
    # 否则统一走 add_counterpart_account：报表科目优先、按公司代码分组、
    # 金额子组/摘要子组/整张凭证三级匹配（与打标流程完全一致）。
    if "对方科目" in df.columns:
        df["__对方科目__"] = df["对方科目"].fillna("").astype(str)
    else:
        from core.journal_engine import ColumnMapping
        from core.tbd_tagger import add_counterpart_account

        mapping = ColumnMapping(
            date=config.date_col,
            voucher_type="",
            voucher_no=config.voucher_col,
            debit=config.debit_col,
            credit=config.credit_col,
            account_code=config.account_code_col,
            # 兑底取值列：优先一级科目，未映射时用科目名称
            # （若数据带"报表科目"列，add_counterpart_account 会自动优先取它）
            account_name=(
                config.level1_col
                if config.level1_col and config.level1_col in df.columns
                else config.account_name_col
            ),
            abstract=config.abstract_col,
        )
        df = add_counterpart_account(df, log=lambda m: None, mapping=mapping)
        if "对方科目" in df.columns:
            df["__对方科目__"] = df["对方科目"].fillna("").astype(str)
        else:
            df["__对方科目__"] = ""

    # 2c. 净额为 0 的行不进入抽查（借贷相抵或无金额，抽中无意义）
    #     必须在对方科目计算之后：零净额行也要参与对方科目归集；
    #     仅在借贷金额列都映射时生效——未映射时净额恒为 0，不能整体清空
    if config.debit_col and config.credit_col:
        df = df[df["__净额__"].abs() > 1e-9]

    # 3. 科目过滤
    mask = config.subject_filter.apply(
        df, config.account_code_col, config.account_name_col,
        level1_col=config.level1_col,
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
