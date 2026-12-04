"""公共工具函数测试"""
from __future__ import annotations

import pandas as pd

from core.utils import (
    BANKFLOW_KEYWORD_TABLE,
    auto_map_columns,
    safe_name,
    sanitize_csv_cells,
)


class TestSanitizeCSVCells:
    def test_formula_prefix_sanitized(self):
        """= + @ 开头的字符串被消毒"""
        df = pd.DataFrame({"文本": ["=SUM(1,1)", "+1", "@x", "正常"]})
        out = sanitize_csv_cells(df)
        assert str(out["文本"].iloc[0]).startswith("'")
        assert str(out["文本"].iloc[1]).startswith("'")
        assert str(out["文本"].iloc[2]).startswith("'")
        assert out["文本"].iloc[3] == "正常"

    def test_negative_numbers_preserved(self):
        """负数金额不被破坏"""
        df = pd.DataFrame({"数值": [-100.5, 200, -3.14, 0]})
        out = sanitize_csv_cells(df)
        assert out["数值"].iloc[0] == -100.5
        assert out["数值"].iloc[2] == -3.14

    def test_pandas_string_dtype_formula_prefix_sanitized(self):
        """pandas StringDtype 列也必须消毒公式前缀。"""
        df = pd.DataFrame({"文本": pd.Series(["=危险"], dtype="string")})
        out = sanitize_csv_cells(df)
        assert out["文本"].iloc[0] == "'=危险"


class TestSafeName:
    def test_windows_illegal_chars_replaced(self):
        assert safe_name("a/b:c*d") == "a_b_c_d"

    def test_empty_falls_back(self):
        assert safe_name("   ") == "unnamed"

    def test_normal_name_preserved(self):
        assert safe_name("天猫校园") == "天猫校园"


class TestDetectTbdHeaderRow:
    """TBD 表头自动识别（表头可能在第一行或第三行）"""

    def _write_xlsx(self, tmp_path, rows):
        """rows: list[list]，每行一个 list；写入 xlsx"""
        import pandas as pd
        path = tmp_path / "tbd.xlsx"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    def _header_row(self):
        """52 列左右的表头行"""
        return ["日期", "凭证号", "科目代码", "科目名称", "摘要"] + [f"列{i}" for i in range(47)]

    def _data_row(self):
        return ["2024-01-01", "P001", "1001", "银行存款", "测试摘要"] + [f"d{i}" for i in range(47)]

    def test_header_on_row_1(self, tmp_path):
        """表头在第 1 行（0-based 0）"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [self._header_row(), self._data_row()])
        assert detect_tbd_header_row(path) == 0

    def test_header_on_row_3(self, tmp_path):
        """表头在第 3 行（0-based 2），前两行是标题说明"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [
            ["XX公司TBD明细"],
            ["项目周期：202513-4"],
            self._header_row(),
            self._data_row(),
        ])
        assert detect_tbd_header_row(path) == 2

    def test_header_on_row_4(self, tmp_path):
        """表头在第 4 行（0-based 3）"""
        from core.utils import detect_tbd_header_row
        path = self._write_xlsx(tmp_path, [
            ["XX公司"],
            ["TBD 明细数据"],
            ["导出时间：2025-01-01"],
            self._header_row(),
            self._data_row(),
        ])
        assert detect_tbd_header_row(path) == 3

    def test_csv_returns_zero(self, tmp_path):
        """CSV 文件不检测，直接返回 0"""
        from core.utils import detect_tbd_header_row
        path = tmp_path / "tbd.csv"
        path.write_text("日期,凭证号,科目代码\n2024-01-01,P001,1001\n", encoding="utf-8")
        assert detect_tbd_header_row(path) == 0


class TestAutoMapColumns:
    """统一关键字索引表自动映射列（core.utils.auto_map_columns）"""

    def test_basic_chinese_columns(self):
        """常规中文序时帐列全部正确映射"""
        cols = ["日期", "凭证编号", "科目代码", "科目名称", "摘要", "借方金额", "贷方金额"]
        auto = auto_map_columns(cols, fields=[
            "日期", "凭证号", "科目代码", "科目名称",
            "摘要", "借方金额", "贷方金额",
        ])
        assert auto["日期"] == "日期"
        assert auto["凭证号"] == "凭证编号"
        assert auto["科目代码"] == "科目代码"
        assert auto["科目名称"] == "科目名称"
        assert auto["摘要"] == "摘要"
        assert auto["借方金额"] == "借方金额"
        assert auto["贷方金额"] == "贷方金额"

    def test_code_column_not_stolen_by_name_field(self):
        """回归测试：没有科目名称列时，科目名称字段不能抢走科目代码列。

        旧版按列顺序优先，「科目代码」包含笼统关键词「科目」，会被
        错误映射到科目名称字段上；新版关键字精确度优先 + 认领防重叠。
        """
        cols = ["科目代码", "日期", "借方", "贷方"]
        auto = auto_map_columns(cols, fields=["日期", "科目代码", "科目名称", "借方金额", "贷方金额"])
        assert auto["科目代码"] == "科目代码"
        # 没有真正的名称列 → 科目名称字段不应出现在结果里
        assert "科目名称" not in auto

    def test_account_number_column_prefers_account_code(self):
        """「科目编号」必须优先映射为科目代码，不能被凭证号的「编号」抢占。"""
        auto = auto_map_columns(["科目编号"], fields=["凭证号", "科目代码"])
        assert auto == {"科目代码": "科目编号"}

    def test_specific_keyword_priority(self):
        """精确关键词优先：一级科目列不会被科目名称字段错误认领"""
        cols = ["一级科目", "科目代码", "日期", "借方", "贷方"]
        auto = auto_map_columns(cols, fields=["日期", "科目代码", "科目名称", "一级科目"])
        assert auto["一级科目"] == "一级科目"
        assert auto["科目代码"] == "科目代码"
        assert "科目名称" not in auto

    def test_claim_prevents_overlap(self):
        """任何两个字段都不会映射到同一列"""
        cols = ["日期", "凭证类型", "凭证号", "科目代码", "科目名称", "摘要",
                "借方金额", "贷方金额", "对方科目", "交易对手"]
        auto = auto_map_columns(cols)
        values = list(auto.values())
        assert len(values) == len(set(values)), f"存在重复认领: {auto}"

    def test_ali_journal_columns(self):
        """阿里 Oracle 日记帐导出列（GL日期/单据编号/本币借项发生额等）"""
        cols = ["GL日期", "单据编号", "科目代码", "会计科目描述",
                "日记帐行说明", "本币借项发生额", "本币贷项发生额"]
        auto = auto_map_columns(cols, fields=[
            "日期", "凭证号", "科目代码", "科目名称", "摘要", "借方金额", "贷方金额",
        ])
        assert auto["日期"] == "GL日期"
        assert auto["凭证号"] == "单据编号"
        assert auto["科目名称"] == "会计科目描述"
        assert auto["摘要"] == "日记帐行说明"
        assert auto["借方金额"] == "本币借项发生额"
        assert auto["贷方金额"] == "本币贷项发生额"

    def test_english_columns_case_insensitive(self):
        """英文列名大小写不敏感"""
        cols = ["Date", "Voucher_No", "Account_Code", "Debit", "Credit"]
        auto = auto_map_columns(cols, fields=["日期", "凭证号", "科目代码", "借方金额", "贷方金额"])
        assert auto["日期"] == "Date"
        assert auto["凭证号"] == "Voucher_No"
        assert auto["科目代码"] == "Account_Code"

    def test_bankflow_table(self):
        """银行流水专用表：交易日期/收入/支出/对手识别"""
        cols = ["交易日期", "收入金额", "支出金额", "对方户名", "摘要"]
        auto = auto_map_columns(cols, keyword_table=BANKFLOW_KEYWORD_TABLE)
        assert auto["日期"] == "交易日期"
        assert auto["收入金额"] == "收入金额"
        assert auto["支出金额"] == "支出金额"
        assert auto["交易对手"] == "对方户名"

    def test_no_match_returns_empty(self):
        """完全不相关的列名 → 返回空结果，不报错"""
        assert auto_map_columns(["foo", "bar"], fields=["日期", "借方金额"]) == {}

    def test_riji_zhai_shuo_beats_generic_zhaiyao(self):
        """回归测试：摘要字段优先命中精确的「日记帐行说明」列。

        阿里日记帐同时有「日记帐摘要」和「日记帐行说明」两列时，
        笼统关键词「摘要」不能因为列顺序靠前而抢先匹配错列。
        """
        cols = ["日记帐摘要", "日记帐行说明", "日期", "借方金额", "贷方金额"]
        auto = auto_map_columns(cols, fields=["日期", "摘要", "借方金额", "贷方金额"])
        assert auto["摘要"] == "日记帐行说明"

    def test_only_riji_zhaiyao_still_matches(self):
        """只有「日记帐摘要」列（无行说明）时，兜底关键词「摘要」仍能命中"""
        auto = auto_map_columns(["日记帐摘要", "日期"], fields=["日期", "摘要"])
        assert auto["摘要"] == "日记帐摘要"

    def test_claims_each_column_only_once(self):
        """科目代码应先认领代码列，科目名称不得重复使用该列。"""
        mapped = auto_map_columns(["会计科目代码", "会计科目描述"],
                                  fields=["科目代码", "科目名称"])
        assert mapped == {"科目代码": "会计科目代码", "科目名称": "会计科目描述"}

    def test_maps_ali_journal_columns(self):
        """阿里序时账的常见列名应映射到预期标准字段。"""
        mapped = auto_map_columns([
            "GL日期", "单据编号", "会计科目代码", "会计科目描述",
            "日记帐行说明", "本币借项发生额", "本币贷项发生额",
        ], fields=["日期", "凭证号", "科目代码", "科目名称", "摘要", "借方金额", "贷方金额"])
        assert mapped == {
            "日期": "GL日期",
            "凭证号": "单据编号",
            "科目代码": "会计科目代码",
            "科目名称": "会计科目描述",
            "摘要": "日记帐行说明",
            "借方金额": "本币借项发生额",
            "贷方金额": "本币贷项发生额",
        }

class TestUniqueSheetName:
    """P0-4：Excel sheet 名截断后可能重名，导致分组保存时数据被静默覆盖。
    必须保证：截断到 31 字符 + 重名时加序号后缀，且最终不超过 31 字符。"""

    def test_truncates_to_31_chars(self):
        """超长名称截断到 Excel 上限 31 字符"""
        from core.utils import unique_sheet_name
        used: set[str] = set()
        name = unique_sheet_name("A" * 40, used)
        assert len(name) == 31
        assert name in used

    def test_same_truncated_name_gets_suffix(self):
        """两个前 31 字符相同的名称不得重名（否则 openpyxl 覆盖前一个 sheet）"""
        from core.utils import unique_sheet_name
        used: set[str] = set()
        n1 = unique_sheet_name("A" * 35, used)
        n2 = unique_sheet_name("A" * 35 + "B", used)
        assert n1 != n2, "截断后重名会导致数据被静默覆盖"
        assert len(n2) <= 31
        assert n1 in used and n2 in used

    def test_third_duplicate_increments_suffix(self):
        """三个同名时序号递增，且都不同"""
        from core.utils import unique_sheet_name
        used: set[str] = set()
        names = [unique_sheet_name("A" * 35 + str(i), used) for i in range(3)]
        assert len(set(names)) == 3, f"三个名称应各不相同: {names}"
        assert all(len(n) <= 31 for n in names)

    def test_short_name_unchanged(self):
        """短名称且不重复时保持原样"""
        from core.utils import unique_sheet_name
        used: set[str] = set()
        assert unique_sheet_name("应收账款", used) == "应收账款"

    def test_empty_name_fallback(self):
        """空名称给兜底名，不产生空 sheet 名"""
        from core.utils import unique_sheet_name
        used: set[str] = set()
        name = unique_sheet_name("", used)
        assert name != ""
        assert len(name) <= 31
