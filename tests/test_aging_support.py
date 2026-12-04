"""审计辅助规则回归：样本独立手算，覆盖应付和跨组同名单位。"""
from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from openpyxl import load_workbook

from core.aging_engine import AgingEngine
from core.aging_types import AgingConfig, SampleConfig


def analysis(rows, **kwargs):
    """最小明细账，经真实账龄引擎产生合法的全部结果列。"""
    df = pd.DataFrame([dict(日期="2025-12-01", 借方金额=100, 贷方金额=0,
                            科目="应收账款", 往来单位="A", 公司="甲", 币种="CNY", **{}) | r
                       for r in rows])
    return AgingEngine(df, AgingConfig(cutoff_date=date(2025, 12, 31), **kwargs)).analyze()


def test_bad_debt_known_rates_round_half_up_and_missing_rates_pending():
    result = analysis([
        {"借方金额": "10000"},
        {"往来单位": "B", "日期": "2025-09-01", "借方金额": "5000"},
        {"往来单位": "C", "日期": "2024-07-01", "借方金额": "80000"},
        {"往来单位": "D", "借方金额": "0.50"},
    ], rates={"0–90天": Decimal("0.01"), "91–180天": Decimal("0.05")})
    report = result.bad_debt
    assert report["坏账准备"].dropna().sum() == Decimal("350.01")
    row = report[report["往来单位"] == "C"].iloc[0]
    assert row["状态"] == "未设置坏账率"
    assert pd.isna(row["坏账准备"])
    assert row["待评估金额"] == 80000


def test_zero_rate_is_explicitly_calculated():
    result = analysis([{}], rates={"0–90天": Decimal("0")})
    row = result.bad_debt.iloc[0]
    assert row["状态"] == "已测算" and row["坏账准备"] == 0
    assert row["待评估金额"] == 0


def test_payables_prepayments_and_reverse_balances_not_auto_provisioned():
    result = analysis([
        {},
        {"科目": "应付账款", "往来单位": "B", "借方金额": 0, "贷方金额": 100},
        {"科目": "应付账款", "往来单位": "C", "借方金额": 100},
        {"科目": "预付账款", "往来单位": "D"},
        {"科目": "应收账款", "往来单位": "E", "借方金额": 0, "贷方金额": 100},
    ], rates={"0–90天": Decimal("0.10")})
    report = result.bad_debt
    assert report["坏账准备"].dropna().sum() == 10
    assert report[report["状态"] == "已测算"]["往来单位"].tolist() == ["A"]
    assert (report[report["往来单位"] != "A"]["状态"] == "不适用自动计提").all()


def test_unknown_aging_is_pending_and_not_zero_provision():
    report = analysis([{"行类型": "期初"}], data_scope="opening").bad_debt
    assert report.iloc[0]["状态"] == "账龄未知，待评估"
    assert report.iloc[0]["待评估金额"] == 100
    assert pd.isna(report.iloc[0]["坏账准备"])


def test_samples_include_payables_reverse_balances_and_full_group_key():
    result = analysis([
        {"往来单位": "同名", "关联方": "是", "借方金额": 100},
        {"往来单位": "同名", "关联方": "是", "公司": "乙", "借方金额": 200},
        {"往来单位": "同名", "关联方": "是", "科目": "应付账款", "借方金额": 0, "贷方金额": 300},
        {"往来单位": "反向", "借方金额": 0, "贷方金额": 400},
    ], sampling=SampleConfig(top_n=0, long_days=None, include_related=True, include_abnormal=True))
    assert len(result.samples) == 4
    assert sorted(result.samples["抽样金额"]) == [100, 200, 300, 400]
    assert len(result.coverage) == 2
    assert set(result.coverage["覆盖率"]) == {Decimal("1")}
    assert result.coverage["总体绝对余额"].sum() == 1000


def test_overlapping_sample_reasons_kept_once():
    result = analysis([{"关联方": "是", "日期": "2023-01-01"}],
                      sampling=SampleConfig(top_n=1, long_days=365))
    assert len(result.samples) == 1
    reasons = result.samples.iloc[0]["抽样理由"]
    assert "关联方" in reasons and "账龄" in reasons and "大额" in reasons


def test_random_selection_is_reproducible_and_currency_coverage_separate():
    rows = [{"往来单位": str(i), "借方金额": i+1,
             "币种": "USD" if i % 2 else "CNY"} for i in range(10)]
    config = SampleConfig(top_n=0, long_days=None, random_n=2, random_seed=7)
    result = analysis(rows, sampling=config)
    again = analysis(rows, sampling=config)
    assert len(result.samples) == 4
    assert result.samples["往来单位"].tolist() == again.samples["往来单位"].tolist()
    assert len(result.coverage) == 2
    assert set(result.coverage["总体绝对余额"]) == {Decimal("25"), Decimal("30")}


def test_sample_keywords_are_explicit_rules_and_not_related_guess():
    result = analysis([{"往来单位": "集团客户"}],
                      sampling=SampleConfig(top_n=0, long_days=None, keywords=("集团",)))
    assert "关键词" in result.samples.iloc[0]["抽样理由"]
    assert "关联方" not in result.samples.iloc[0]["抽样理由"]


def test_invalid_sample_config_rejected():
    with pytest.raises(ValueError, match="选样"):
        SampleConfig(random_n=-1)


def test_export_full_audit_trail_safe_strings_and_numeric_roundtrip(tmp_path):
    from core.aging_export import export_result
    result = analysis([{"往来单位": '=HYPERLINK("x")\x0b', "借方金额": "1234.50"}],
                      rates={"0–90天": Decimal("0.05")})
    target = tmp_path / "账龄.xlsx"
    export_result(result, target)
    wb = load_workbook(target)
    assert wb.sheetnames == ["明细", "汇总", "未结明细", "勾稽", "坏账测算", "函证选样", "选样覆盖", "参数"]
    ws = wb["明细"]
    columns = {cell.value: cell.column for cell in ws[1]}
    assert ws.cell(2, columns["期末余额"]).value == 1234.5
    assert ws.cell(2, columns["往来单位"]).data_type == "s"
    assert ws.cell(2, columns["往来单位"]).value == '=HYPERLINK("x")'
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref
    assert wb["未结明细"]["H2"].value == "0–90天"
    wb.close()


def test_empty_export_keeps_headers_and_no_phantom_sample(tmp_path):
    from core.aging_export import export_result
    result = analysis([{"借方金额": 100, "贷方金额": 100}])
    assert result.samples.empty
    target = tmp_path / "空.xlsx"
    export_result(result, target)
    wb = load_workbook(target)
    assert wb["明细"].max_row == 1 and wb["明细"]["A1"].value == "公司"
    wb.close()
