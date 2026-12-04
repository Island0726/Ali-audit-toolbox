"""P0-5：银行流水核对 L2（摘要精准）/ L7b（N:M 汇总）/ L8反向 三层补测试。

这三层此前无任何断言覆盖，匹配逻辑改动无法被发现：
- L2：同月同金额，且对手名出现在序时帐摘要中 → 命中
- L7b：银行多笔 ↔ 序时帐多笔 的 N:M 汇总
- L8反向：序时帐单笔 ← 银行多笔凑数
"""
from __future__ import annotations

import pandas as pd

from core.bankflow_engine import ReconciliationEngine


def _engine(gl_rows, bank_rows) -> ReconciliationEngine:
    """直接构造引擎内部数据（绕过文件读取），专注测匹配层逻辑。

    GL 侧用 __date__、银行侧用 __bank_date__，与引擎内部列名约定一致。
    """
    gl = pd.DataFrame([
        {
            "__link_comp__": "C", "__link_acc__": "A",
            "__net_amount__": amt, "__summary__": summary,
            "__partner__": partner, "__date__": date,
        }
        for date, amt, summary, partner in gl_rows
    ])
    bank = pd.DataFrame([
        {
            "__link_comp__": "C", "__link_acc__": "A",
            "__bank_amount__": amt, "__bank_partner__": partner,
            "__bank_date__": date,
        }
        for date, amt, partner in bank_rows
    ])
    return ReconciliationEngine(bank, gl)

class TestL2SummaryExact:
    """L2：摘要精准——对手名出现在序时帐摘要中即匹配"""

    def test_matches_when_partner_name_in_summary(self):
        """对手名出现在摘要里 → L2 命中"""
        eng = _engine(
            gl_rows=[("2025-01-15", 1000.0, "收到京东商城回款", "")],
            bank_rows=[("2025-01-15", 1000.0, "京东")],
        )
        eng._l2_summary_exact(eng.full_bank.index, eng.full_gl.index)
        assert eng.l_stats.get("L2", 0) == 1, "对手名在摘要中应被 L2 匹配"
        assert eng.full_bank["matched_id"].notna().all()

    def test_no_match_when_partner_name_absent_from_summary(self):
        """对手名不在摘要中 → 不应被 L2 匹配"""
        eng = _engine(
            gl_rows=[("2025-01-15", 1000.0, "收到货款", "")],
            bank_rows=[("2025-01-15", 1000.0, "京东")],
        )
        eng._l2_summary_exact(eng.full_bank.index, eng.full_gl.index)
        assert eng.l_stats.get("L2", 0) == 0, "对手名不在摘要中不应匹配"
        assert eng.full_bank["matched_id"].isna().all()

    def test_no_match_when_amount_differs(self):
        """金额不一致 → 不应被 L2 匹配"""
        eng = _engine(
            gl_rows=[("2025-01-15", 1000.0, "收到京东回款", "")],
            bank_rows=[("2025-01-15", 999.0, "京东")],
        )
        eng._l2_summary_exact(eng.full_bank.index, eng.full_gl.index)
        assert eng.l_stats.get("L2", 0) == 0

    def test_no_match_across_month(self):
        """跨月不同金额 → 不应匹配（L2 只在同月内找）"""
        eng = _engine(
            gl_rows=[("2025-01-15", 1000.0, "收到京东回款", "")],
            bank_rows=[("2025-02-15", 1000.0, "京东")],
        )
        eng._l2_summary_exact(eng.full_bank.index, eng.full_gl.index)
        assert eng.l_stats.get("L2", 0) == 0

class TestL7NmAggregation:
    """L7b：银行多笔 ↔ 序时帐多笔 的 N:M 汇总匹配"""

    def test_matches_n_to_m(self):
        """银行 2 笔(100+50) ↔ 序时帐 2 笔(100+50)，同月同客商 → 命中"""
        eng = _engine(
            gl_rows=[
                ("2025-01-15", 100.0, "", "甲公司"),
                ("2025-01-15", 50.0, "", "甲公司"),
            ],
            bank_rows=[
                ("2025-01-15", 100.0, "甲公司"),
                ("2025-01-15", 50.0, "甲公司"),
            ],
        )
        eng._l7_nm_aggregation(eng.full_bank.index, eng.full_gl.index)
        assert eng._l7_total == 1, f"N:M 汇总应命中 1 组，实际 {eng._l7_total}"
        # 两侧都应被标记，且同一笔配对
        bank_mid = set(eng.full_bank["matched_id"].dropna())
        gl_mid = set(eng.full_gl["matched_id"].dropna())
        assert bank_mid and bank_mid == gl_mid

    def test_does_not_reuse_matched_rows(self):
        """已被 L1 匹配的银行行不得被 L7b 重复消费"""
        eng = _engine(
            gl_rows=[
                ("2025-01-15", 100.0, "", "甲公司"),
                ("2025-01-15", 50.0, "", "甲公司"),
            ],
            bank_rows=[
                ("2025-01-15", 100.0, "甲公司"),
                ("2025-01-15", 50.0, "甲公司"),
            ],
        )
        # 预先标记第一行为已匹配（模拟 L1 已消费）
        eng.full_bank.loc[eng.full_bank.index[0], "matched_id"] = "M_PRE"
        eng.full_gl.loc[eng.full_gl.index[0], "matched_id"] = "M_PRE"
        eng._l7_nm_aggregation(eng.full_bank.index, eng.full_gl.index)
        # 剩余 1 银行笔 + 1 序时帐笔，金额不等（100 vs 50），不应再凑出新的组
        assert eng._l7_total == 0, "已匹配行不应被重复消费来凑数"

class TestL8ReverseBruteForce:
    """L8反向：序时帐单笔 ← 银行多笔凑数"""

    def test_gl_single_matched_by_multiple_bank_rows(self):
        """序时帐 1 笔 150 ← 银行 2 笔 100+50，应命中"""
        eng = _engine(
            gl_rows=[("2025-01-15", 150.0, "", "甲公司")],
            bank_rows=[
                ("2025-01-15", 100.0, "甲公司"),
                ("2025-01-15", 50.0, "甲公司"),
            ],
        )
        eng._l8_reverse_brute_force(eng.full_bank.index, eng.full_gl.index)
        assert eng._l8_total == 1, f"L8反向应命中 1 组，实际 {eng._l8_total}"
        assert eng.full_gl["matched_id"].notna().all()
        assert eng.full_bank["matched_id"].notna().all()

    def test_no_match_when_sum_differs(self):
        """银行两笔合计与序时帐金额不符 → 不应匹配"""
        eng = _engine(
            gl_rows=[("2025-01-15", 150.0, "", "甲公司")],
            bank_rows=[
                ("2025-01-15", 100.0, "甲公司"),
                ("2025-01-15", 60.0, "甲公司"),
            ],
        )
        eng._l8_reverse_brute_force(eng.full_bank.index, eng.full_gl.index)
        assert eng._l8_total == 0
        assert eng.full_gl["matched_id"].isna().all()

    def test_gl_single_matched_by_three_bank_rows(self):
        """序时帐 1 笔 150 ← 银行 3 笔 50+50+50，需要 3 笔组合才能凑出

        这条用例确保 L8反向 的组合搜索不只停在 2 笔（否则会漏配），
        也保证「金额相同但笔数不同」时能正确区分。
        """
        eng = _engine(
            gl_rows=[("2025-01-15", 150.0, "", "甲公司")],
            bank_rows=[
                ("2025-01-15", 50.0, "甲公司"),
                ("2025-01-15", 50.0, "甲公司"),
                ("2025-01-15", 50.0, "甲公司"),
            ],
        )
        eng._l8_reverse_brute_force(eng.full_bank.index, eng.full_gl.index)
        assert eng._l8_total == 1, f"3 笔组合应能凑出 150，实际 {eng._l8_total}"
        assert eng.full_gl["matched_id"].notna().all()
        assert eng.full_bank["matched_id"].notna().all()
