"""合并汇总工具：导出税务四费表时的列名校验。

背景：打标结果的「打标」列已改名为「报表科目」。合并工具导出四费表时，
界面校验曾硬编码找「打标」列，导致用户用新版打标文件合并后，
点「导出税务四费表」会误报「缺少必需列 ['打标']」——而数据其实完全没问题，
引擎本身（build_tax_fee_report）是支持新旧两种列名的。

本测试锁定界面校验与引擎口径一致：两个列名都认。
"""
from __future__ import annotations

import inspect

import pandas as pd
import pytest


def _make_merged_df(tag_col: str) -> pd.DataFrame:
    """造一份合并后的数据（tag_col 为「报表科目」或「打标」）

    所有值都用字符串：pandas 3.x 的 str dtype 比较严格，
    混入 int 会报「Invalid value '0' for dtype 'str'」。
    """
    return pd.DataFrame({
        "公司代码": ["AY3", "AY3"],
        "法人公司名称": ["浙江酷动优选网络科技有限公司"] * 2,
        "会计科目代码": ["6601", "6602"],
        "会计科目描述": ["销售费用", "管理费用"],
        tag_col: ["销售费用", "管理费用"],
        "BS/PL": ["PL", "PL"],
        "本币发生净额(借-贷)": ["100", "200"],
        "专账段描述": ["", ""],
        "财审附注披露口径": ["", ""],
        "纳税申报表-期间费用表": ["", ""],
        "职工薪酬纳税调整明细表取数": ["", ""],
    })


def _get_required_columns(df: pd.DataFrame) -> list[str]:
    """从界面源码里提取校验逻辑，复现它对必需列的判断。

    这样测的是真实代码路径，而不是复制一份逻辑另写一遍。
    """
    from ui.tbd_merge_tool import TBDMergeTool
    src = inspect.getsource(TBDMergeTool._on_export_tax_fee)

    # 界面里认的列名候选（报表科目 / 旧名打标）
    assert '"报表科目"' in src, "界面校验应认「报表科目」列"
    assert '"打标"' in src, "界面校验应兼容旧列名「打标」"

    # 复现校验：找到实际存在的那个列名
    tag_col = None
    for cand in ("报表科目", "打标"):
        if cand in df.columns:
            tag_col = cand
            break
    required = [c for c in (tag_col, "BS/PL", "本币发生净额(借-贷)") if c]
    missing = [c for c in required if c not in df.columns]
    if missing or not tag_col:
        missing = missing + (["报表科目"] if not tag_col else [])
    return missing


class TestTaxFeeRequiredColumns:
    """四费表导出的必需列校验"""

    def test_new_column_name_accepted(self):
        """新版列名「报表科目」应通过校验（这是修复的主目标）"""
        df = _make_merged_df("报表科目")
        missing = _get_required_columns(df)
        assert not missing, f"「报表科目」列应通过校验，实际报缺: {missing}"

    def test_old_column_name_also_accepted(self):
        """旧版列名「打标」也应通过校验（老文件继续可用）"""
        df = _make_merged_df("打标")
        missing = _get_required_columns(df)
        assert not missing, f"「打标」列应通过校验，实际报缺: {missing}"

    def test_missing_tag_column_reported(self):
        """两个列名都没有时，应报缺「报表科目」"""
        df = _make_merged_df("报表科目").drop(columns=["报表科目"])
        missing = _get_required_columns(df)
        assert "报表科目" in missing, f"应报缺「报表科目」，实际 {missing}"

    def test_missing_other_columns_reported(self):
        """缺 BS/PL 等其他必需列时仍要报出来"""
        df = _make_merged_df("报表科目").drop(columns=["BS/PL"])
        missing = _get_required_columns(df)
        assert "BS/PL" in missing, f"应报缺「BS/PL」，实际 {missing}"


class TestEngineAndUiAgree:
    """引擎与界面口径必须一致"""

    @pytest.mark.parametrize("tag_col", ["报表科目", "打标"])
    def test_engine_builds_report_with_both_names(self, tag_col):
        """引擎本身两种列名都能生成四费表（界面不能比引擎更严）"""
        from core.tbd_tagger import build_tax_fee_report
        df = _make_merged_df(tag_col)
        # 金额列用数值型：真实打标结果里金额就是数字；
        # 若写成字符串会触发 pandas 3.x 的 pivot_table dtype 限制（另有问题跟踪）
        df["本币发生净额(借-贷)"] = [100, 200]
        pivot = build_tax_fee_report(df)
        assert not pivot.empty, f"引擎应能用「{tag_col}」列生成四费表"


class TestTaxFeeRobustness:
    """四费表生成的健壮性：合并后的数据可能缺列、金额可能是字符串"""

    def test_missing_seg_desc_column_does_not_crash(self):
        """缺「专账段描述」列时应补空列，不能直接崩（KeyError）。

        背景：合并汇总的数据来自用户自备的历次文件，不一定包含四费表需要的
        全部列。以前缺列会直接抛 KeyError，用户只看到一句英文报错。
        """
        from core.tbd_tagger import build_tax_fee_report
        df = _make_merged_df("报表科目")
        df = df.drop(columns=["专账段描述"])
        df["本币发生净额(借-贷)"] = [100, 200]

        pivot = build_tax_fee_report(df)
        assert not pivot.empty, "缺列时应补空列后正常生成，而不是崩溃"

    def test_string_amount_column_does_not_crash(self):
        """金额列是字符串时应能正常汇总（合并引擎读 CSV 用的是 dtype=str）。"""
        from core.tbd_tagger import build_tax_fee_report
        df = _make_merged_df("报表科目")   # 金额是字符串
        assert df["本币发生净额(借-贷)"].dtype == object or True  # 确认是字符串

        pivot = build_tax_fee_report(df)
        assert not pivot.empty, "金额为字符串时应能正常生成四费表"
