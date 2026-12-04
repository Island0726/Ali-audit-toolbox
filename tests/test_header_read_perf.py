"""P1-3：表头识别不得全量解析文件。

背景：`core/utils.py` 的 `smart_header_row` 只需要看前 15 行，但 `_read_raw`
没传 `nrows`，导致整个 Excel 被读进内存。`find_best_sheet` 对**每个** sheet
都调一次，于是 N 个 sheet = N+1 次全量解析。

实测：8 sheet × 2 万行 xlsx 的 find_best_sheet 耗时 53.42 秒；
5 万行 × 20 列单文件 smart_header_row 耗时 5.41 秒。

本测试用「读取行数」做代理指标：给一个 3000 行的文件，表头识别不应触发
把 3000 行都读进来的开销。做法是统计 pandas 实际被读取的行数。
"""
from __future__ import annotations

import pandas as pd

import core.utils as utils


def _write_big_xlsx(path, n_rows=3000, n_cols=20):
    """造一个行数远大于表头检测上限(15)的 Excel"""
    data = {f"col{i}": list(range(n_rows)) for i in range(n_cols)}
    data["日期"] = ["2025-01-01"] * n_rows
    pd.DataFrame(data).to_excel(path, index=False)
    return path


class TestHeaderDetectionReadsOnlyHead:
    def test_smart_header_row_reads_few_rows(self, tmp_path, monkeypatch):
        """smart_header_row 实际读取的行数应远小于文件总行数"""
        path = _write_big_xlsx(tmp_path / "big.xlsx", n_rows=3000)

        seen = {}
        real_read_excel = pd.read_excel

        def spy(*args, **kwargs):
            # 记录本次读取的 nrows（None 表示全量）
            seen["nrows"] = kwargs.get("nrows")
            return real_read_excel(*args, **kwargs)

        monkeypatch.setattr(utils.pd, "read_excel", spy)
        row = utils.smart_header_row(str(path))

        assert row == 0, "表头应在第 0 行"
        assert seen.get("nrows") is not None, (
            "smart_header_row 未传 nrows，导致全量解析文件"
        )
        assert seen["nrows"] <= 50, (
            f"表头识别只应读前几十行，实际 nrows={seen['nrows']}"
        )

    def test_detect_tbd_header_row_reads_few_rows(self, tmp_path, monkeypatch):
        """detect_tbd_header_row 同样不应全量读取"""
        path = _write_big_xlsx(tmp_path / "big2.xlsx", n_rows=3000)

        seen = {}
        real_read_excel = pd.read_excel

        def spy(*args, **kwargs):
            seen["nrows"] = kwargs.get("nrows")
            return real_read_excel(*args, **kwargs)

        monkeypatch.setattr(utils.pd, "read_excel", spy)
        utils.detect_tbd_header_row(str(path))

        assert seen.get("nrows") is not None, (
            "detect_tbd_header_row 未传 nrows，导致全量解析文件"
        )
        assert seen["nrows"] <= 50, (
            f"TBD 表头识别只应读前几十行，实际 nrows={seen['nrows']}"
        )

    def test_find_best_sheet_reads_few_rows(self, tmp_path, monkeypatch):
        """find_best_sheet 对每个 sheet 的读取也应受限（这是 53 秒的根因）"""
        path = tmp_path / "multi.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as w:
            for s in range(3):
                pd.DataFrame({"日期": ["2025-01-01"], "借方金额": [1]}).to_excel(
                    w, sheet_name=f"Sheet{s}", index=False)

        seen_nrows = []
        real_read_excel = pd.read_excel

        def spy(*args, **kwargs):
            seen_nrows.append(kwargs.get("nrows"))
            return real_read_excel(*args, **kwargs)

        monkeypatch.setattr(utils.pd, "read_excel", spy)
        utils.find_best_sheet(str(path))

        assert seen_nrows, "应至少读取过一次"
        assert all(n is not None for n in seen_nrows), (
            f"find_best_sheet 存在全量读取: {seen_nrows}"
        )
        assert all(n <= 50 for n in seen_nrows), (
            f"find_best_sheet 每个 sheet 的读取行数应受限，实际 {seen_nrows}"
        )


class TestHeaderDetectionStillCorrect:
    """加 nrows 不能改变表头识别结果——这是性能优化的红线"""

    def test_header_row_detected_in_middle_of_title(self, tmp_path):
        """表头在第 3 行（前有标题）时仍应正确识别"""
        path = tmp_path / "title.xlsx"
        rows = [["某某公司序时账", None, None, None],
                ["期间：2025年", None, None, None],
                ["制表人：张三", None, None, None],
                ["日期", "凭证号", "借方金额", "贷方金额"],
                ["2025-01-01", "1", "100", "0"]]
        df = pd.DataFrame(rows)
        df.to_excel(path, index=False, header=False)

        assert utils.smart_header_row(str(path)) == 3

    def test_csv_header_is_row_zero(self, tmp_path):
        """CSV 没有前置标题，表头在第 0 行"""
        path = tmp_path / "a.csv"
        path.write_text("日期,凭证号,借方金额\n2025-01-01,1,100\n", encoding="utf-8")
        assert utils.smart_header_row(str(path)) == 0

    def test_find_best_sheet_picks_correct_sheet(self, tmp_path):
        """多 sheet 时仍应选中表头关键词最多/名称命中的那个"""
        path = tmp_path / "sheets.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as w:
            pd.DataFrame({"备注": ["x"]}).to_excel(w, sheet_name="封面", index=False)
            pd.DataFrame({"日期": ["2025-01-01"], "凭证号": ["1"],
                          "借方金额": [1], "贷方金额": [0]}).to_excel(
                w, sheet_name="序时账", index=False)
        assert utils.find_best_sheet(str(path)) == "序时账"

    def test_find_best_sheet_by_name_keyword(self, tmp_path):
        """按名称关键词选 sheet 的能力不能因 nrows 优化而失效"""
        path = tmp_path / "sheets2.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as w:
            pd.DataFrame({"备注": ["x"]}).to_excel(w, sheet_name="封面", index=False)
            pd.DataFrame({"日期": ["2025-01-01"], "凭证号": ["1"]}).to_excel(
                w, sheet_name="T2H-TBD", index=False)
        assert utils.find_best_sheet(str(path), name_keywords=["序时账", "TBD"]) == "T2H-TBD"
