"""P0-6：多客商按比例拆分的最大余数法分配必须严格守恒。

背景：银行流水核对里，一张凭证的银行科目行可能对应多个客商，
需要按对方行金额比例把借/贷金额拆到各客商。拆分用最大余数法，
任何情况下都必须满足 sum(parts) == total（允许 0.005 内的浮点误差），
否则底稿借贷不守恒、金额对不上。

这里针对非整除、极小值、大额、高精度等边界做参数化护栏。
"""
from __future__ import annotations

import pytest

from core.bankflow_engine import largest_remainder_allocate

CASES = [
    # (说明, total, items, total_cp, scale)
    ("1000拆3户等比", 1000.0, [("A", 100), ("B", 100), ("C", 100)], 300.0, 100),
    ("100拆3户", 100.0, [("A", 1), ("B", 1), ("C", 1)], 3.0, 100),
    ("1000.55拆2户", 1000.55, [("A", 500), ("B", 500.55)], 1000.55, 100),
    ("非整除333", 1000.0, [("A", 333.33), ("B", 333.33), ("C", 333.34)], 1000.0, 100),
    ("0.01拆3户", 0.01, [("A", 1), ("B", 1), ("C", 1)], 3.0, 100),
    ("0.03拆3户", 0.03, [("A", 1), ("B", 1), ("C", 1)], 3.0, 100),
    ("大额1e12", 1e12, [("A", 3), ("B", 7)], 10.0, 100),
    ("精度6位", 100.123456, [("A", 1), ("B", 2), ("C", 3)], 6.0, 10**6),
]

@pytest.mark.parametrize("name,total,items,total_cp,scale",
                         CASES, ids=[c[0] for c in CASES])
def test_allocate_conserves_total(name, total, items, total_cp, scale):
    """任何边界下：拆分份数不变、总额守恒"""
    parts = largest_remainder_allocate(total, items, total_cp, scale)
    assert len(parts) == len(items), f"{name}: 份数被改变"
    assert abs(sum(parts) - total) < 0.005, (
        f"{name}: 拆分不守恒 sum={sum(parts)} total={total}"
    )
    # 每份都不应为负（非负金额分配）
    assert all(p >= 0 for p in parts), f"{name}: 出现负数分配 {parts}"

def test_allocate_zero_total_cp_returns_empty():
    """对方金额合计为 0 时无法按比例分配，应返回空列表由调用方兜底"""
    parts = largest_remainder_allocate(100.0, [("A", 0), ("B", 0)], 0.0, 100)
    assert parts == []

def test_allocate_all_to_single_partner():
    """只有一个客商时全部金额给它"""
    parts = largest_remainder_allocate(500.0, [("唯一", 500)], 500.0, 100)
    assert parts == [500.0]
