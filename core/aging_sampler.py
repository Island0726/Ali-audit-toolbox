"""函证选样建议，支持应收和应付；规则叠加保留理由，绝不跨公司币种合并。"""
from __future__ import annotations

import random
from decimal import Decimal

import pandas as pd

from core.aging_types import AgingConfig

KEYS = ["公司", "科目", "往来单位", "币种"]
COLUMNS = KEYS + ["余额方向", "期末余额", "最长账龄天数", "推荐层级", "抽样理由", "抽样金额"]
COVERAGE_COLUMNS = ["公司", "币种", "总体项目数", "选中项目数", "总体绝对余额", "选中绝对余额", "覆盖率"]
ZERO = Decimal("0.00")


def recommend_samples(detail: pd.DataFrame, config: AgingConfig) -> pd.DataFrame:
    """每公司每币种选大额及随机补选，同组同一往来只输出一次但保留全部理由。"""
    cfg = config.sampling
    cfg.__post_init__()
    selected = []
    rng = random.Random(cfg.random_seed)
    for _, group in detail.groupby(["公司", "币种"], sort=True):
        records = sorted(group.to_dict("records"), key=lambda r: tuple(str(r[k]) for k in KEYS))
        reasons: dict[int, list[str]] = {}
        top_indices = sorted(range(len(records)), key=lambda i: -abs(records[i]["期末余额"]))[:cfg.top_n]
        for i, rec in enumerate(records):
            why = []
            if cfg.include_related and rec["关联方"]:
                why.append("明确标记为关联方")
            days = rec["最长账龄天数"]
            if cfg.long_days is not None and pd.notna(days) and days >= cfg.long_days:
                why.append(f"账龄≥{cfg.long_days}天")
            if cfg.include_abnormal and rec["红冲/异常"]:
                why.append("红冲/异常：" + rec["红冲/异常"])
            if any(word in str(rec["往来单位"]) for word in cfg.keywords if word):
                why.append("命中指定关键词")
            if i in top_indices:
                why.append("绝对余额大额前N项")
            if why:
                reasons[i] = why
        pool = [i for i in range(len(records)) if i not in reasons]
        for i in rng.sample(pool, min(cfg.random_n, len(pool))):
            reasons[i] = [f"随机补选（种子{cfg.random_seed}）"]
        for i in sorted(reasons, key=lambda j: -abs(records[j]["期末余额"])):
            rec = records[i]
            why = reasons[i]
            priority = "重点复核" if any("关联方" in s or "异常" in s or "账龄" in s for s in why) else "一般选样"
            selected.append({**{k: rec[k] for k in COLUMNS[:7]}, "推荐层级": priority,
                             "抽样理由": "；".join(why), "抽样金额": abs(rec["期末余额"])})
    return pd.DataFrame(selected, columns=COLUMNS)


def sample_coverage(detail: pd.DataFrame, samples: pd.DataFrame) -> pd.DataFrame:
    """以绝对余额作基数，防止反向余额抵销后覆盖率失真。"""
    rows = []
    for (company, currency), group in detail.groupby(["公司", "币种"], sort=False):
        subset = samples[(samples["公司"] == company) & (samples["币种"] == currency)]
        total = sum((abs(v) for v in group["期末余额"]), ZERO)
        picked = sum(subset["抽样金额"], ZERO)
        rows.append(dict(公司=company, 币种=currency, 总体项目数=len(group), 选中项目数=len(subset),
                         总体绝对余额=total, 选中绝对余额=picked, 覆盖率=picked/total if total else ZERO))
    return pd.DataFrame(rows, columns=COVERAGE_COLUMNS)
