"""P1-10：唯一凭证号撞号检测。

背景：唯一凭证号 = YYYY-MM-凭证类型-编号，编号会补零（1 → 0001）。
当原始数据里同时存在 "1" 和 "0001" 这类不同写法、或凭证类型未映射
（全部填 "记"）时，不同凭证可能撞成同一个唯一凭证号。

唯一凭证号用于展示与追溯，撞号会让审计人员按号查凭证时张冠李戴。
工具不应替用户猜测（补零统一 vs 保留原文各有道理），而应**检测并提示**。
"""
from __future__ import annotations

import pandas as pd

from core.journal_engine import ColumnMapping, JournalEngine


def _engine_with_ids(rows, voucher_type_col=None):
    """构造序时帐并生成唯一凭证号，返回 (engine, ids)"""
    df = pd.DataFrame(rows)
    engine = JournalEngine()
    mapping = ColumnMapping(
        date="日期", voucher_no="凭证号",
        voucher_type=voucher_type_col or "",
    )
    ids = engine._generate_unique_ids(df, mapping)
    return engine, ids


class TestVoucherCollisionDetection:
    def test_detects_zero_padding_collision(self):
        """原始 "1" 与 "0001" 补零后撞号，应被检测出来"""
        rows = [
            {"日期": "2025-01-01", "凭证号": "1"},
            {"日期": "2025-01-01", "凭证号": "0001"},
        ]
        engine, ids = _engine_with_ids(rows)
        assert ids.iloc[0] == ids.iloc[1], "两者确实撞号（前提）"
        collisions = engine.get_voucher_collisions()
        assert collisions, "应检测到补零撞号"
        assert any("0001" in c for c in collisions), f"撞号信息应含凭证号: {collisions}"

    def test_no_collision_for_same_voucher_multiple_lines(self):
        """同一张凭证的多行（借贷行）凭证号相同，不应误报撞号"""
        rows = [
            {"日期": "2025-01-01", "凭证号": "1"},
            {"日期": "2025-01-01", "凭证号": "1"},
            {"日期": "2025-01-01", "凭证号": "1"},
        ]
        engine, _ = _engine_with_ids(rows)
        assert engine.get_voucher_collisions() == [], "同一张凭证的多行不应误报撞号"

    def test_no_collision_for_different_numbers(self):
        """不同凭证号不撞号"""
        rows = [
            {"日期": "2025-01-01", "凭证号": "1"},
            {"日期": "2025-01-01", "凭证号": "2"},
        ]
        engine, _ = _engine_with_ids(rows)
        assert engine.get_voucher_collisions() == []

    def test_mixed_format_kept_as_is(self):
        """非纯数字（如 A-01）保留原文，不会因剔字符而撞号"""
        rows = [
            {"日期": "2025-01-01", "凭证号": "A-01"},
            {"日期": "2025-01-01", "凭证号": "B-01"},
        ]
        engine, ids = _engine_with_ids(rows)
        assert ids.iloc[0] != ids.iloc[1], "A-01 与 B-01 不应撞号"
        assert engine.get_voucher_collisions() == []

    def test_collision_message_is_chinese(self):
        """撞号提示必须是中文（面向审计人员）"""
        rows = [
            {"日期": "2025-01-01", "凭证号": "1"},
            {"日期": "2025-01-01", "凭证号": "0001"},
        ]
        engine, _ = _engine_with_ids(rows)
        for msg in engine.get_voucher_collisions():
            assert any("一" <= ch <= "鿿" for ch in msg), f"提示应为中文: {msg}"
