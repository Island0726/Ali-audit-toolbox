"""P0-8：按法人公司拆分的防串户测试。

背景：`core/tbd_splitter.py` 的 `split_by_company` 把打标后 TBD 按法人公司
拆成客户交付物。若公司代码匹配错或输出串户，会把 A 公司的底稿交成 B 公司——
这是最严重的业务事故类型。此前该函数零行为测试。

本测试覆盖：正常拆分、未匹配代码被跳过并告警、输出文件名消毒、
同公司多行不丢数据、索引表缺列时报错。

2026-12-14 扩展：支持「按法人公司代码合并」——同一法人公司下的分公司
（公司代码不同、法人公司代码相同）应合并进同一个文件；文件名带项目负责人；
「法人公司名称」列按索引表改写；加行数守恒校验防止静默丢数据。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from core.tbd_splitter import split_by_company
from core.tbd_tagger import TaggerError


def _make_tagged_csv(path: Path, rows: list[tuple]) -> Path:
    """rows: [(公司代码, 金额, 备注), ...]"""
    df = pd.DataFrame(rows, columns=["公司代码", "本币发生净额(借-贷)", "备注"])
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path

def _make_index(path: Path, rows: list[tuple]) -> Path:
    """rows: [(公司代码, 法人公司代码, 法人公司名称, 项目负责人), ...]"""
    df = pd.DataFrame(rows, columns=["公司代码", "法人公司代码", "法人公司名称", "项目负责人"])
    df.to_excel(path, index=False)
    return path

class TestSplitByCompany:
    def test_splits_into_one_file_per_company(self, tmp_path):
        """两家公司应生成两套文件（CSV + XLSX），且文件名含法人公司代码"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "A"),
            ("001", 200, "A2"),
            ("002", 300, "B"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "张三"),
            ("002", "F002", "乙方公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        # 负责人改为单独建文件夹存放，所以要递归找（rglob）而不是只找当前层
        csv_files = sorted(p.name for p in (out / "按公司拆分_CSV").rglob("*.csv"))
        assert len(csv_files) == 2, f"应生成 2 个 CSV，实际 {csv_files}"
        assert any("F001" in n for n in csv_files), f"文件名应含法人公司代码: {csv_files}"
        assert any("F002" in n for n in csv_files)
        # CSV + XLSX 各 2 个
        assert len(list((out / "按公司拆分_XLSX").rglob("*.xlsx"))) == 2

    def test_company_data_not_mixed(self, tmp_path):
        """防串户：甲方公司的文件里不得出现乙方公司的数据"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "甲方数据"),
            ("002", 300, "乙方数据"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "张三"),
            ("002", "F002", "乙方公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        for csv_path in (out / "按公司拆分_CSV").rglob("*.csv"):
            content = csv_path.read_text(encoding="utf-8-sig")
            if "F001" in csv_path.name:
                assert "甲方数据" in content
                assert "乙方数据" not in content, f"{csv_path.name} 混入了别家公司数据"
            else:
                assert "乙方数据" in content
                assert "甲方数据" not in content, f"{csv_path.name} 混入了别家公司数据"

    def test_same_company_rows_all_kept(self, tmp_path):
        """同一公司多行不得丢失（行数守恒）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "行1"),
            ("001", 200, "行2"),
            ("001", 300, "行3"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "张三")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        df = pd.read_csv(csv_path)
        assert len(df) == 3, f"同一公司 3 行应全部保留，实际 {len(df)}"

    def test_unmatched_code_skipped_with_warning(self, tmp_path):
        """索引表中没有的公司代码应被跳过并给出告警日志"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "命中"),
            ("999", 500, "未命中"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "张三")])
        out = tmp_path / "out"
        logs: list[str] = []
        split_by_company(str(tagged), str(index), "202513-4", str(out), log=logs.append)

        assert any("未找到" in m for m in logs), f"应告警未匹配代码，实际日志: {logs}"
        # 未匹配的公司不应产生任何输出文件
        assert len(list((out / "按公司拆分_CSV").rglob("*.csv"))) == 1

    def test_filename_sanitized(self, tmp_path):
        """法人公司名含非法字符时文件名应被消毒，不应逃出输出目录"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "含/斜杠:冒号*星号", "张三"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_files = list((out / "按公司拆分_CSV").rglob("*.csv"))
        assert len(csv_files) == 1
        # 文件允许放在负责人子文件夹里，但不能写到「按公司拆分_CSV」之外
        assert csv_files[0].parent.parent == out / "按公司拆分_CSV", "文件不得写到子目录里"
        for bad in ["/", ":", "*"]:
            assert bad not in csv_files[0].name, f"文件名仍含非法字符 {bad}: {csv_files[0].name}"

    def test_missing_required_column_raises(self, tmp_path):
        """索引表缺列应抛中文错误，而不是静默出错"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        bad_index = tmp_path / "bad.xlsx"
        pd.DataFrame([["001", "F001"]], columns=["公司代码", "法人公司代码"]).to_excel(bad_index, index=False)

        with pytest.raises(TaggerError) as exc:
            split_by_company(str(tagged), str(bad_index), "202513-4", str(tmp_path / "out"))
        assert "缺少必需列" in str(exc.value)

    def test_manager_column_added(self, tmp_path):
        """项目负责人不再插入到拆分结果的数据列里（改用文件夹体现归属）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "王五")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        df = pd.read_csv(csv_path)
        assert "项目负责人" not in df.columns, "不应再插入'项目负责人'列"
        # 原始列必须原样保留
        assert list(df.columns) == ["公司代码", "本币发生净额(借-贷)", "备注"]


class TestManagerFolder:
    """项目负责人改为单独建文件夹存放（不再往数据里塞列）。"""

    def test_file_placed_in_manager_folder(self, tmp_path):
        """拆分文件应放进以负责人命名的子文件夹"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "王五")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csv_path.parent.name == "王五", f"应放在负责人文件夹下，实际 {csv_path.parent}"
        xlsx_path = next((out / "按公司拆分_XLSX").rglob("*.xlsx"))
        assert xlsx_path.parent.name == "王五", f"应放在负责人文件夹下，实际 {xlsx_path.parent}"

    def test_same_manager_shares_one_folder(self, tmp_path):
        """同一负责人的多家公司应放在同一个文件夹里"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "王五"),
            ("002", "F002", "乙方公司", "王五"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        manager_dir = out / "按公司拆分_CSV" / "王五"
        assert manager_dir.is_dir(), "同一负责人应共用一个文件夹"
        assert len(list(manager_dir.glob("*.csv"))) == 2, "两家公司的文件应在同一文件夹"

    def test_different_manager_separate_folder(self, tmp_path):
        """不同负责人应分到不同文件夹"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "王五"),
            ("002", "F002", "乙方公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        assert (out / "按公司拆分_CSV" / "王五").is_dir()
        assert (out / "按公司拆分_CSV" / "李四").is_dir()

    def test_manager_folder_name_sanitized(self, tmp_path):
        """负责人名含非法字符时文件夹名应被消毒，不能逃出输出目录"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "张/三:王")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csv_path.parent.parent == out / "按公司拆分_CSV", "文件夹不得写到输出目录之外"
        for bad in ["/", ":", "*"]:
            assert bad not in csv_path.parent.name, f"文件夹名仍含非法字符 {bad}: {csv_path.parent.name}"

    def test_manager_column_not_in_split_data(self, tmp_path):
        """拆分结果里不应出现'项目负责人'列，负责人只体现在文件夹名"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "x")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方公司", "王五")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        for csv_path in (out / "按公司拆分_CSV").rglob("*.csv"):
            df = pd.read_csv(csv_path)
            assert "项目负责人" not in df.columns, f"{csv_path.name} 不应含'项目负责人'列"
            assert df.columns[0] == "公司代码", "第一列应恢复为原始 TBD 的第一列"


def _make_tagged_with_name(path: Path, rows: list[tuple]) -> Path:
    """造带「法人公司名称」列的打标后 CSV：rows: [(公司代码, 法人公司名称, 金额), ...]"""
    df = pd.DataFrame(rows, columns=["公司代码", "法人公司名称", "本币发生净额(借-贷)"])
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


class TestMergeByLegalEntity:
    """按「法人公司代码」合并：同一法人下的分公司应合进同一个文件。

    背景：审计场景里 TBD 数据按「公司代码」分文件导出，但交付时要求
    同一法人公司（含各分公司）合并成一份底稿。此前只能按公司代码拆，
    导致 AY3/YB8/YC1 三家被拆成三份，无法直接交付。
    """

    def test_same_legal_entity_merged_into_one_file(self, tmp_path):
        """法人公司代码相同的两家分公司应合并成一个文件"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F001", "甲方北京分公司", "王五"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_files = list((out / "按公司拆分_CSV").rglob("*.csv"))
        assert len(csv_files) == 1, f"同一法人应只生成 1 个文件，实际 {[f.name for f in csv_files]}"
        df = pd.read_csv(csv_files[0])
        assert len(df) == 2, "两家公司的数据都应在同一个文件里"

    def test_different_legal_entity_stays_separate(self, tmp_path):
        """法人公司代码不同的应分开成两个文件"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F002", "乙方总公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_files = list((out / "按公司拆分_CSV").rglob("*.csv"))
        assert len(csv_files) == 2, f"不同法人应生成 2 个文件，实际 {[f.name for f in csv_files]}"

    def test_filename_contains_manager_and_legal_entity(self, tmp_path):
        """上传索引表时文件名应为「法人公司代码_法人公司名称_期间」（不带负责人）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A")])
        index = _make_index(tmp_path / "index.xlsx", [("001", "F001", "甲方总公司", "王五")])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csv_path.name == "F001_甲方总公司_202513-4.csv", f"文件名不对: {csv_path.name}"
        # 负责人不应出现在文件名里（只在文件夹名体现）
        assert "王五" not in csv_path.name, f"文件名不应含负责人: {csv_path.name}"

    def test_legal_entity_name_uses_parent_company_name(self, tmp_path):
        """合并后文件名用母公司的法人公司名称（而不是分公司的）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F001", "甲方北京分公司", "王五"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert "甲方总公司" in csv_path.name, f"文件名应含母公司名: {csv_path.name}"
        assert "北京分公司" not in csv_path.name, f"文件名不应含分公司名: {csv_path.name}"

    def test_legal_entity_name_column_rewritten_from_index(self, tmp_path):
        """「法人公司名称」列应按索引表改写（方案 B）"""
        tagged = _make_tagged_with_name(tmp_path / "tagged.csv", [
            ("001", "打标截出来的母公司名", 100),
            ("002", "打标截出来的母公司名", 300),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F001", "甲方北京分公司", "王五"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        # 用 dtype=str 读，否则 pandas 会把 "001" 推断成数字 1，导致断言误报
        df = pd.read_csv(csv_path, dtype=str)
        names = dict(zip(df["公司代码"], df["法人公司名称"]))
        assert names["001"] == "甲方总公司", f"001 应写成母公司名，实际 {names['001']}"
        assert names["002"] == "甲方北京分公司", f"002 应写成分公司名，实际 {names['002']}"

    def test_company_code_column_preserved(self, tmp_path):
        """合并后仍保留原始「公司代码」列，能看出每行来自哪家"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F001", "甲方北京分公司", "王五"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        # 用 dtype=str 读，否则 pandas 会把 "001" 推断成数字 1，导致断言误报
        df = pd.read_csv(csv_path, dtype=str)
        assert "公司代码" in df.columns, "应保留公司代码列"
        assert set(df["公司代码"]) == {"001", "002"}

    def test_rows_never_lost(self, tmp_path):
        """合并后行数必须守恒（防静默丢数据）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [
            ("001", 100, "A"), ("001", 200, "A2"), ("002", 300, "B"), ("003", 400, "C"),
        ])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方总公司", "王五"),
            ("002", "F001", "甲方北京分公司", "王五"),
            ("003", "F002", "乙方总公司", "李四"),
        ])
        out = tmp_path / "out"
        split_by_company(str(tagged), str(index), "202513-4", str(out))

        total = sum(len(pd.read_csv(p)) for p in (out / "按公司拆分_CSV").rglob("*.csv"))
        assert total == 4, f"总行数应为 4，实际 {total}"

    def test_no_index_table_splits_by_company_code(self, tmp_path):
        """没上传索引表时按公司代码拆，不合并"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        out = tmp_path / "out"
        split_by_company(str(tagged), None, "202513-4", str(out))

        csv_files = list((out / "按公司拆分_CSV").rglob("*.csv"))
        assert len(csv_files) == 2, f"无索引表时应按公司代码拆成 2 个文件，实际 {len(csv_files)}"

    def test_no_index_table_filename_without_manager(self, tmp_path):
        """没上传索引表时文件名不带负责人：法人公司代码_法人公司名称_期间"""
        tagged = _make_tagged_with_name(tmp_path / "tagged.csv", [("001", "甲方总公司", 100)])
        out = tmp_path / "out"
        split_by_company(str(tagged), None, "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csv_path.name == "001_甲方总公司_202513-4.csv", f"文件名不对: {csv_path.name}"

    def test_no_index_table_no_manager_folder(self, tmp_path):
        """没上传索引表时不建负责人文件夹（无从得知负责人）"""
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A")])
        out = tmp_path / "out"
        split_by_company(str(tagged), None, "202513-4", str(out))

        csv_path = next((out / "按公司拆分_CSV").rglob("*.csv"))
        assert csv_path.parent.name == "按公司拆分_CSV", f"不应有负责人子文件夹: {csv_path.parent}"

    def test_duplicate_filename_aborts_instead_of_overwriting(self, tmp_path):
        """同名文件必须报错中止，不能静默覆盖丢数据。

        背景：早期版本直接按文件名写入，同名就覆盖，曾把 AY3/YB8/YC1 三家
        8576 行的底稿压成 2094 行而不报错。这是审计事故级隐患，必须有防护。

        本例模拟“不同法人公司但消毒后撞名”：两个法人代码里的非法字符
        （斜杠、冒号）被替换成下划线后，文件名变得一样。
        """
        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            # 法人代码含非法字符，消毒后变成 "F_001"；名称也故意相同
            ("001", "F/001", "甲方公司", "王五"),
            ("002", "F:001", "甲方公司", "王五"),
        ])
        out = tmp_path / "out"
        with pytest.raises(TaggerError) as exc:
            split_by_company(str(tagged), str(index), "202513-4", str(out))
        assert "文件名重复" in str(exc.value), f"应报文件名重复，实际: {exc.value}"
        # 中止后不应留下半成品文件
        assert not list((out / "按公司拆分_CSV").rglob("*.csv")), "报错中止不应留下半成品"

    def test_row_conservation_check_catches_data_loss(self, tmp_path, monkeypatch):
        """行数守恒校验必须能真的发现丢数据（而不是恒等式摆设）。

        做法：把写文件函数换成一个「会偷偷少写几行」的假实现，
        期望引擎报错中止，而不是静默输出少数据。
        """
        import core.utils as utils_mod
        real_write = utils_mod.write_dataframe_atomic

        def lossy_write(df, target, **kwargs):
            """假装写盘时丢了 1 行数据"""
            return real_write(df.iloc[1:], target, **kwargs)

        # 引擎在函数内部 `from core.utils import write_dataframe_atomic`，
        # 所以要改 core.utils 里的那个名字
        monkeypatch.setattr(utils_mod, "write_dataframe_atomic", lossy_write)

        tagged = _make_tagged_csv(tmp_path / "tagged.csv", [("001", 100, "A"), ("002", 300, "B")])
        index = _make_index(tmp_path / "index.xlsx", [
            ("001", "F001", "甲方公司", "王五"),
            ("002", "F002", "乙方公司", "王五"),
        ])
        out = tmp_path / "out"
        with pytest.raises(TaggerError) as exc:
            split_by_company(str(tagged), str(index), "202513-4", str(out))
        assert "行数校验失败" in str(exc.value), f"应报行数校验失败，实际: {exc.value}"
