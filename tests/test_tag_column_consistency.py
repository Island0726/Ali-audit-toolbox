"""全功能排查：打标结果的「打标」列已改名为「报表科目」，各处是否都已跟上。

背景：打标输出的列名从「打标」改成了「报表科目」。改名时如果只改了引擎、
漏了某个界面或工具，就会出现「数据完全没问题，但功能报错」的情况
（之前合并汇总的四费表导出就踩过这个坑）。

本测试把**所有**依赖这一列的功能点集中锁定，以后再改名/再漏改会立刻被发现。

检查范围（按功能）：
  ① 税务四费表生成     —— 筛选 + 透视 + 小计
  ② 对方科目计算       —— 优先取报表科目列
  ③ 按法人公司拆分合并 —— 读打标后数据并改写名称列
  ④ 合并汇总引擎       —— 表头检查 + 列名统一
  ⑤ 凭证抽查自动映射   —— 「一级科目」字段应映射到报表科目列
  ⑥ 分月分项损益表     —— 行维度含报表科目
"""
from __future__ import annotations

import pandas as pd

# 四费口径（与 core.tbd_tagger.FOUR_FEES 一致）
FOUR_FEES = ["销售费用", "管理费用", "研发费用", "财务费用"]


def _make_tagged_df(tag_col: str = "报表科目") -> pd.DataFrame:
    """造一份打标后的数据（tag_col 为「报表科目」或旧名「打标」）"""
    return pd.DataFrame({
        "公司代码": ["AY3", "AY3", "AY3"],
        "法人公司名称": ["浙江酷动优选网络科技有限公司"] * 3,
        "会计科目代码": ["6601", "6602", "6603"],
        "会计科目描述": ["销售费用-差旅费", "管理费用-办公费", "研发费用-开发费"],
        tag_col: ["销售费用", "管理费用", "研发费用"],
        "BS/PL": ["PL", "PL", "PL"],
        "本币发生净额(借-贷)": [100, 200, 300],
        "专账段描述": ["", "", ""],
        "财审附注披露口径": ["", "", ""],
        "纳税申报表-期间费用表": ["", "", ""],
        "职工薪酬纳税调整明细表取数": ["", "", ""],
        "期间": ["202601", "202601", "202601"],
        "单据编号": ["A1", "A2", "A3"],
        "日记帐行号": ["1", "2", "3"],
        "GL日期": ["2026-01-01"] * 3,
        "日记帐行说明": ["摘要1", "摘要2", "摘要3"],
        "本币借项发生额": ["100", "200", "300"],
        "本币贷项发生额": ["0", "0", "0"],
    })


class TestTaxFeeReport:
    """① 税务四费表"""

    def test_new_column_name_works(self):
        """用「报表科目」列能生成四费表"""
        from core.tbd_tagger import build_tax_fee_report
        pivot = build_tax_fee_report(_make_tagged_df("报表科目"))
        assert not pivot.empty, "应能生成四费表"

    def test_old_column_name_still_works(self):
        """老数据（只有「打标」列）仍能生成四费表"""
        from core.tbd_tagger import build_tax_fee_report
        pivot = build_tax_fee_report(_make_tagged_df("打标"))
        assert not pivot.empty, "老文件仍应能生成四费表"

    def test_amount_conserved(self):
        """金额守恒：四费表各费用小计之和 = 原始明细之和"""
        from core.tbd_tagger import build_tax_fee_report, filter_four_fees
        df = _make_tagged_df("报表科目")
        df["本币发生净额(借-贷)"] = pd.to_numeric(df["本币发生净额(借-贷)"], errors="coerce")
        sub = filter_four_fees(df)
        pivot = build_tax_fee_report(df)

        for fee in FOUR_FEES:
            raw = sub[sub["报表科目"] == fee]["本币发生净额(借-贷)"].sum()
            col = f"{fee}_小计"
            assert col in pivot.columns, f"四费表应含「{col}」列"
            got = pd.to_numeric(pivot[col], errors="coerce").fillna(0).sum()
            assert abs(raw - got) < 0.01, (
                f"{fee} 金额不守恒：原始 {raw} vs 四费表 {got}"
            )


class TestCounterpartAccount:
    """② 对方科目计算"""

    def test_prefers_new_column_name(self):
        """有「报表科目」列时应优先用它算对方科目"""
        from core.tbd_tagger import add_counterpart_account
        df = _make_tagged_df("报表科目")
        result = add_counterpart_account(df.copy(), log=lambda m: None)
        assert "对方科目" in result.columns, "应算出对方科目列"

    def test_works_with_old_column_name(self):
        """老数据（只有「打标」列）也能算对方科目"""
        from core.tbd_tagger import add_counterpart_account
        df = _make_tagged_df("打标")
        result = add_counterpart_account(df.copy(), log=lambda m: None)
        assert "对方科目" in result.columns, "老文件也应能算出对方科目列"


class TestSplitter:
    """③ 按法人公司拆分/合并"""

    def test_reads_new_column_name_and_rewrites_it(self, tmp_path):
        """拆分时能读懂「报表科目」列，并按索引表改写它"""
        from core.tbd_splitter import split_by_company
        tagged = tmp_path / "tagged.csv"
        df = _make_tagged_df("报表科目")
        df["公司代码"] = ["001", "001", "001"]
        df.to_csv(tagged, index=False, encoding="utf-8-sig")

        index = tmp_path / "index.xlsx"
        pd.DataFrame(
            [["001", "F001", "甲方总公司", "张三"],
             ["002", "F001", "甲方北京分公司", "张三"]],
            columns=["公司代码", "法人公司代码", "法人公司名称", "项目负责人"],
        ).to_excel(index, index=False)

        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))
        csvs = list((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csvs, "应生成拆分文件"

        merged = pd.read_csv(csvs[0], dtype=str)
        assert "报表科目" in merged.columns, "拆分结果应含「报表科目」列"
        assert "打标" not in merged.columns, "旧列名不应残留"


class TestMergeEngine:
    """④ 合并汇总引擎"""

    def test_normalizes_old_column_name(self, tmp_path):
        """旧列名会被统一改成新列名"""
        from core.tbd_merge_engine import TBDMergeEngine
        f = tmp_path / "old.xlsx"
        _make_tagged_df("打标").to_excel(f, index=False)

        result = TBDMergeEngine().check_and_merge([str(f)])
        assert result.merged_df is not None
        assert "报表科目" in result.merged_df.columns
        assert "打标" not in result.merged_df.columns

    def test_no_header_warning_between_old_and_new(self, tmp_path):
        """新旧版本文件混合合并不应报表头不一致"""
        from core.tbd_merge_engine import TBDMergeEngine
        f1 = tmp_path / "old.xlsx"
        f2 = tmp_path / "new.xlsx"
        _make_tagged_df("打标").to_excel(f1, index=False)
        _make_tagged_df("报表科目").to_excel(f2, index=False)

        result = TBDMergeEngine().check_and_merge([str(f1), str(f2)])
        header_issues = [i for i in result.issues if i.issue_type == "header"]
        assert not header_issues, (
            f"新旧列名应视为同一列，实际: {[i.detail for i in header_issues]}"
        )


class TestSampleAutoMap:
    """⑤ 凭证抽查自动映射"""

    def test_maps_level1_to_new_column(self):
        """「一级科目」应映射到「报表科目」列"""
        from core.utils import auto_map_columns
        df = _make_tagged_df("报表科目")
        auto = auto_map_columns(df.columns, fields=["一级科目"])
        assert auto.get("一级科目") == "报表科目", (
            f"应映射到「报表科目」，实际 {auto.get('一级科目')}"
        )

    def test_maps_level1_to_old_column(self):
        """老数据应映射到「打标」列"""
        from core.utils import auto_map_columns
        df = _make_tagged_df("打标")
        auto = auto_map_columns(df.columns, fields=["一级科目"])
        assert auto.get("一级科目") == "打标", (
            f"老文件应映射到「打标」，实际 {auto.get('一级科目')}"
        )


class TestMonthlyPnl:
    """⑥ 分月分项损益表"""

    def test_row_dimension_uses_new_column_name(self):
        """分月分项损益表的行维度应含「报表科目」"""
        import inspect

        from core.tbd_tagger import tag_tbd
        src = inspect.getsource(tag_tbd)
        assert '"报表科目"' in src, "分月分项损益表的行维度应使用「报表科目」列"

    def test_output_renames_to_new_column_name(self):
        """打标内部用「打标」作中间列可以，但输出前必须统一改名成「报表科目」。

        背景：tag_tbd 内部先算出一个「打标」中间列（优先级：无据支出 > 研发费用 >
        费用分类 > 报表科目），算完后再 rename 成「报表科目」。
        这个中间列是有意为之，不能因为改名而改掉计算逻辑，
        但「改名」这一步必须一直在。
        """
        import inspect

        from core.tbd_tagger import tag_tbd
        src = inspect.getsource(tag_tbd)
        assert 'rename(columns={"打标": "报表科目"})' in src, (
            "tag_tbd 末尾必须把「打标」改名成「报表科目」"
        )
