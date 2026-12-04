"""账龄引擎的业务回归：手工核定借贷余额、历史日期与分档，防止漏数或串户。"""
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
import pytest


def ledger(rows, account="应收账款", party="客户甲"):
    """构造虚拟明细，测试金额与日期均可手算。"""
    return pd.DataFrame([
        {"日期": day, "借方金额": debit, "贷方金额": credit,
         "科目": account, "往来单位": party, **extra}
        for day, debit, credit, extra in rows
    ])


def run(df, **kwargs):
    from core.aging_engine import AgingEngine
    from core.aging_types import AgingConfig
    return AgingEngine(df, AgingConfig(cutoff_date=date(2025, 12, 31), **kwargs)).analyze()


def test_fifo_retains_each_unpaid_date():
    """100+50-80=70，其中旧款20、新款50，不能把整笔归到同一天。"""
    result = run(ledger([
        ("2024-01-01", 100, 0, {}), ("2025-12-01", 50, 0, {}),
        ("2025-12-15", 0, 80, {}),
    ]))
    assert list(result.outstanding["未结金额"]) == [Decimal("20"), Decimal("50")]
    assert list(result.outstanding["发生日期"]) == [date(2024, 1, 1), date(2025, 12, 1)]
    assert result.detail.iloc[0]["期末余额"] == Decimal("70")
    assert result.reconciliation.iloc[0]["差额"] == 0


@pytest.mark.parametrize("account,normal", [("应收账款", "借"), ("应付账款", "贷")])
def test_debit_credit_mirror(account, normal):
    amounts = [(100, 0), (0, 60)] if normal == "借" else [(0, 100), (60, 0)]
    result = run(ledger([(f"2025-01-0{i+1}", d, c, {})
                         for i, (d, c) in enumerate(amounts)], account=account))
    row = result.detail.iloc[0]
    assert row["期末余额"] == Decimal("40")
    assert row["余额方向"] == normal
    assert row["红冲/异常"] == ""


def test_reverse_balance_keeps_bucket_and_direction():
    result = run(ledger([("2025-12-01", 100, 0, {}), ("2025-12-02", 0, 150, {})]))
    row = result.detail.iloc[0]
    assert row["期末余额"] == Decimal("-50")
    assert row["余额方向"] == "贷"
    assert row["0–90天"] == Decimal("-50")
    assert "反向余额" in row["红冲/异常"]
    assert result.outstanding.iloc[0]["发生日期"] == date(2025, 12, 2)


def test_prepayment_and_red_amounts_not_dropped():
    result = run(ledger([
        ("2025-01-01", 0, 80, {}), ("2025-02-01", 100, 0, {}),
        ("2025-03-01", -10, 0, {}), ("2025-04-01", 0, -5, {}),
    ]))
    assert result.detail.iloc[0]["期末余额"] == Decimal("15")
    assert "红字发生额" in result.detail.iloc[0]["红冲/异常"]
    assert result.reconciliation.iloc[0]["差额"] == 0


def test_earliest_is_explicit_simplification():
    df = ledger([("2024-01-01", 100, 0, {}), ("2025-01-01", 0, 100, {}),
                 ("2025-12-01", 50, 0, {})])
    fifo, earliest = run(df), run(df, method="earliest")
    assert fifo.outstanding.iloc[0]["发生日期"] == date(2025, 12, 1)
    assert earliest.outstanding.iloc[0]["发生日期"] == date(2024, 1, 1)
    assert earliest.detail.iloc[0]["期末余额"] == 50


def test_credit_only_is_retained_in_earliest():
    result = run(ledger([("2025-02-01", 0, 100, {})]), method="earliest")
    assert result.detail.iloc[0]["期末余额"] == -100
    assert result.outstanding.iloc[0]["发生日期"] == date(2025, 2, 1)


def test_cutoff_excludes_future_but_includes_whole_cutoff_day():
    result = run(ledger([("2025-12-31 22:50:00", 100, 0, {}),
                         ("2026-01-01", 0, 90, {})]))
    assert result.detail.iloc[0]["期末余额"] == 100
    assert result.metadata["截止日后排除行数"] == 1


def test_group_isolation_and_missing_identity():
    df = ledger([
        ("2025-01-01", 100, 0, {"公司": "甲", "币种": "CNY"}),
        ("2025-01-01", 0, 80, {"公司": "乙", "币种": "CNY"}),
        ("2025-01-01", 0, 70, {"公司": "甲", "币种": "USD"}),
        ("2025-01-01", 0, 60, {"公司": "甲", "币种": "CNY", "科目": "其他应收款"}),
    ])
    result = run(df)
    assert sorted(result.detail["期末余额"]) == [-80, -70, -60, 100]
    assert set(result.summary["币种"]) == {"CNY", "USD"}
    df.loc[0, "往来单位"] = ""
    with pytest.raises(ValueError, match="往来单位"):
        run(df)


def test_names_not_fuzzily_combined_and_money_exact():
    df = ledger([("2025-01-01", "0.10", 0, {"往来单位": "客户 A"}),
                 ("2025-01-01", "0.20", 0, {"往来单位": "客户A"}),
                 ("2025-01-01", "0.30", 0, {"往来单位": "客户A　"})])
    result = run(df)
    assert len(result.detail) == 2
    assert sorted(result.detail["期末余额"]) == [Decimal("0.10"), Decimal("0.50")]


def test_unknown_opening_balance_stays_unknown():
    result = run(ledger([
        ("2025-01-01", 100, 0, {"行类型": "期初"}),
        ("2025-02-01", 20, 0, {"行类型": "发生"}),
        ("2025-03-01", 0, 30, {"行类型": "发生"}),
    ]), data_scope="opening")
    assert result.detail.iloc[0]["账龄未知"] == 70
    assert result.detail.iloc[0]["期末余额"] == 90
    assert result.reconciliation.iloc[0]["期初余额"] == 100
    assert result.reconciliation.iloc[0]["期间净发生"] == -10


def test_known_opening_origin_is_used_and_not_double_counted():
    result = run(ledger([("2025-01-01", 100, 0,
                          {"行类型": "期初", "原始发生日期": "2023-01-01"})]),
                 data_scope="opening")
    assert result.outstanding.iloc[0]["发生日期"] == date(2023, 1, 1)
    with pytest.raises(ValueError, match="期初"):
        run(ledger([("2025-01-01", 100, 0, {"行类型": "期初"})]), data_scope="full")


@pytest.mark.parametrize("key,value,message", [
    ("日期", "不是日期", "日期"), ("借方金额", "金额待定", "金额"),
    ("贷方金额", "Infinity", "金额"), ("往来单位", None, "往来单位"),
    ("科目", "", "科目"),
])
def test_invalid_rows_block_output(key, value, message):
    df = ledger([("2025-01-01", 100, 0, {})])
    df = df.astype(object)
    df.loc[0, key] = value
    with pytest.raises(ValueError, match=message):
        run(df)


def test_explicit_mapping_and_account_filter():
    from core.aging_types import ColumnMapping
    df = ledger([("2025-01-01", 100, 0, {}),
                 ("2025-01-01", 500, 0, {"科目": "银行存款"})]).rename(columns={"借方金额": "业务增加"})
    result = run(df, mapping=ColumnMapping(debit="业务增加"), account_keywords=("应收",))
    assert list(result.detail["期末余额"]) == [100]


def test_empty_and_zero_balances_have_stable_tables():
    result = run(ledger([("2025-01-01", 100, 100, {})]))
    assert result.detail.empty
    assert "期末余额" in result.detail.columns
    assert result.reconciliation.iloc[0]["差额"] == 0
    result = run(pd.DataFrame(columns=["日期", "借方金额", "贷方金额", "科目", "往来单位"]))
    assert result.outstanding.empty


def test_intervals_validate_and_include_zero_and_boundaries():
    from core.aging_types import AgingConfig, AgingInterval
    with pytest.raises(ValueError, match="连续"):
        AgingConfig(intervals=(AgingInterval("短", 0, 30), AgingInterval("长", 32, None)))
    with pytest.raises(ValueError, match="重复"):
        AgingConfig(intervals=(AgingInterval("同名", 0, 30), AgingInterval("同名", 31, None)))
    rows = [(date(2025, 12, 31) - timedelta(days=n), 1, 0, {"往来单位": str(n)})
            for n in (0, 90, 91, 180, 181, 360, 361, 730, 731)]
    result = run(ledger(rows))
    assert result.detail["0–90天"].sum() == 2
    assert result.detail["91–180天"].sum() == 2
    assert result.detail["181–360天"].sum() == 2
    assert result.detail["361–730天"].sum() == 2
    assert result.detail["731–1095天"].sum() == 1


def test_excel_serial_date_and_parenthesized_negative():
    result = run(ledger([(46022, "1,000.00", "(50.00)", {})]))
    assert result.detail.iloc[0]["期末余额"] == 1050
    assert result.outstanding.iloc[0]["发生日期"] == date(2025, 12, 31)


def test_unknown_account_requires_direction():
    df = ledger([("2025-01-01", 100, 0, {})], account="自定义往来")
    with pytest.raises(ValueError, match="方向"):
        run(df)
    assert run(df, direction="debit").detail.iloc[0]["期末余额"] == 100
