"""往来款账龄的数据约定；金额以 Decimal 运算，日期按自然日计算。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd


@dataclass(frozen=True)
class AgingInterval:
    """闭区间天数范围；最后一档上限用 None 表示不限。"""

    name: str
    lower: int
    upper: int | None

    def __post_init__(self):
        if not self.name.strip() or type(self.lower) is not int or self.lower < 0:
            raise ValueError("区间名称不能为空，起始天数必须是非负整数")
        if self.upper is not None and (type(self.upper) is not int or self.upper < self.lower):
            raise ValueError("截止天数必须是大于等于起始天数的整数")


def preset_intervals(name: str = "通用") -> tuple[AgingInterval, ...]:
    """用明确天数提供三套无缺口预设，避免360天与一年混用。"""
    bounds = {"通用": (90, 180, 360, 730, 1095),
              "短账龄": (30, 60, 90, 180, 360),
              "长账龄": (180, 360, 730, 1095, 1825)}[name]
    result, start = [], 0
    for end in bounds:
        result.append(AgingInterval(f"{start}–{end}天", start, end))
        start = end + 1
    result.append(AgingInterval(f"{start}天及以上", start, None))
    return tuple(result)


@dataclass
class ColumnMapping:
    """显式列映射；None 自动识别，空字符串表示禁用可选字段。"""

    date: str | None = None
    debit: str | None = None
    credit: str | None = None
    account: str | None = None
    account_name: str | None = None
    counterparty: str | None = None
    company: str | None = None
    currency: str | None = None
    voucher: str | None = None
    abstract: str | None = None
    row_type: str | None = None
    origin_date: str | None = None
    related: str | None = None


@dataclass
class SampleConfig:
    """规则选样建议；随机补选只在未被其他规则选中的项目中进行。"""

    top_n: int = 20
    long_days: int | None = 730
    include_related: bool = True
    include_abnormal: bool = True
    random_n: int = 0
    random_seed: int = 42
    keywords: tuple[str, ...] = ()

    def __post_init__(self):
        if self.top_n < 0 or self.random_n < 0 or (self.long_days is not None and self.long_days < 0):
            raise ValueError("选样数量和长期挂账天数不能为负")


@dataclass
class AgingConfig:
    """单次计算参数；应收借方为正，应付贷方为正，反向余额为负。"""

    cutoff_date: date = field(default_factory=date.today)
    method: str = "fifo"
    direction: str = "auto"
    data_scope: str = "full"
    mapping: ColumnMapping = field(default_factory=ColumnMapping)
    intervals: tuple[AgingInterval, ...] = field(default_factory=preset_intervals)
    account_keywords: tuple[str, ...] = ()
    rates: dict[str, Decimal | None] = field(default_factory=dict)
    sampling: SampleConfig = field(default_factory=SampleConfig)
    source: str = "内存数据"
    source_row_start: int = 2

    def __post_init__(self):
        if self.method not in ("fifo", "earliest") or self.direction not in ("auto", "debit", "credit"):
            raise ValueError("账龄算法或余额方向无效")
        if self.data_scope not in ("full", "opening"):
            raise ValueError("数据口径无效")
        if not isinstance(self.cutoff_date, date):
            raise ValueError("截止日期无效")
        names = [b.name for b in self.intervals]
        if len(set(names)) != len(names):
            raise ValueError("区间名称重复")
        reserved = {"公司", "科目", "科目名称", "往来单位", "币种", "正常方向", "余额方向",
                    "期末余额", "账龄未知", "红冲/异常", "关联方", "最长账龄天数"}
        if set(names) & reserved:
            raise ValueError("区间名称与结果字段重复")
        start = 0
        for i, bucket in enumerate(self.intervals):
            if bucket.lower != start or (bucket.upper is None and i != len(self.intervals) - 1):
                raise ValueError("区间必须从0开始连续且不重叠，末档不限")
            start = bucket.upper + 1 if bucket.upper is not None else -1
        if not self.intervals or self.intervals[-1].upper is not None:
            raise ValueError("区间必须连续覆盖，末档上限为不限")
        for value in self.rates.values():
            if value is not None and (not Decimal(str(value)).is_finite() or not 0 <= Decimal(str(value)) <= 1):
                raise ValueError("坏账率应在0%至100%之间")


@dataclass
class AgingResult:
    """结果表使用中文列名，金额保留Decimal，预览与导出共享同一份结果。"""

    detail: pd.DataFrame
    summary: pd.DataFrame
    outstanding: pd.DataFrame
    reconciliation: pd.DataFrame
    bad_debt: pd.DataFrame = field(default_factory=lambda: _empty_frame())
    samples: pd.DataFrame = field(default_factory=lambda: _empty_frame())
    coverage: pd.DataFrame = field(default_factory=lambda: _empty_frame())
    metadata: dict = field(default_factory=dict)


def _empty_frame():
    """延迟导入，避免数据类导入时加载整个计算模块。"""
    import pandas as pd
    return pd.DataFrame()
