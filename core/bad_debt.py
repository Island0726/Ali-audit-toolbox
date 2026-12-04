"""按用户提供的账龄率测算应收款；未确定金额保持待评估，不等同零准备。"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

from core.aging_types import AgingConfig

COLUMNS = ["公司", "科目", "往来单位", "币种", "账龄区间", "余额", "坏账率", "坏账准备", "待评估金额", "状态"]
ZERO = Decimal("0.00")


def compute_bad_debt(detail: pd.DataFrame, config: AgingConfig) -> pd.DataFrame:
    """仅正常借方的应收类参与自动计算；预付、应付等列示不适用。"""
    rows = []
    for rec in detail.to_dict("records"):
        code, name = str(rec["科目"]), str(rec.get("科目名称", ""))
        receivable = "应收" in code + name or code.startswith(("1121", "1122", "1221", "1131", "1133"))
        eligible = receivable and rec["正常方向"] == "借" and rec["期末余额"] > 0
        for bucket in [b.name for b in config.intervals] + ["账龄未知"]:
            amount = Decimal(str(rec[bucket]))
            if not amount:
                continue
            rate = config.rates.get(bucket)
            rate = Decimal(str(rate)) if rate is not None else None
            provision, pending = None, ZERO
            if not eligible:
                status = "不适用自动计提"
                rate = None
            elif bucket == "账龄未知":
                status, pending, rate = "账龄未知，待评估", amount, None
            elif rate is None:
                status, pending = "未设置坏账率", amount
            else:
                status = "已测算"
                provision = (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            rows.append({**{k: rec[k] for k in COLUMNS[:4]}, "账龄区间": bucket,
                         "余额": amount, "坏账率": rate, "坏账准备": provision,
                         "待评估金额": pending, "状态": status})
    return pd.DataFrame(rows, columns=COLUMNS)
