"""心动tool 网页版 — Streamlit 实现
运行: streamlit run web_app.py
所有核心引擎直接复用 core/*.py
"""
import os
import io
import sys
import tempfile
import pandas as pd
import streamlit as st

# 确保项目目录在 path 中
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

st.set_page_config(page_title="心动tool", layout="wide")
st.title("心动tool")

# 侧边栏工具选择
tool = st.sidebar.radio("工具", [
    "📝 批量修改文件名",
    "📋 序时帐处理",
    "🏷️ 阿里TBD打标",
    "🔀 阿里TBD对方科目",
    "🎯 凭证抽查",
    "🏦 银行流水核对",
    "🔗 外部链接提取替换",
])

# ════════════════════════════════════════════════════════
# 工具1: 批量修改文件名
# ════════════════════════════════════════════════════════
if tool == "📝 批量修改文件名":
    st.subheader("批量修改文件名")
    folder = st.text_input("文件夹路径")
    include_sub = st.checkbox("包含子文件夹")

    mode = st.radio("模式", ["关键字替换", "对照表导入"])

    if mode == "关键字替换":
        find = st.text_input("查找")
        replace = st.text_input("替换为")
        first_only = st.checkbox("仅替换首次出现")
        if st.button("预览") and folder and find:
            from core.rename_engine import RenameEngine
            engine = RenameEngine()
            try:
                files = engine.scan_folder(folder, include_sub)
                items = engine.preview_keyword_replace(files, find, replace, first_only)
                df = pd.DataFrame([(i.status, i.old_name, i.new_name) for i in items],
                                    columns=["状态", "原文件名", "新文件名"])
                st.dataframe(df)
                if st.button("执行重命名"):
                    result = engine.execute(items, "skip")
                    st.success(f"成功 {result.success}, 跳过 {result.skipped}")
            except Exception as e:
                st.error(str(e))
    else:
        mapping_file = st.file_uploader("对照表 (.xlsx/.csv)", type=["xlsx", "csv"])
        if mapping_file:
            from core.rename_engine import RenameEngine
            engine = RenameEngine()
            try:
                df_map = pd.read_csv(mapping_file) if mapping_file.name.endswith('.csv') else pd.read_excel(mapping_file)
                old_col = st.selectbox("原文件名列", df_map.columns)
                new_col = st.selectbox("新文件名列", df_map.columns)
                if st.button("导出文件名模板") and folder:
                    files = engine.scan_folder(folder, include_sub)
                    tpl = pd.DataFrame({"原文件名": [f.filename for f in files], "新文件名": ""})
                    st.dataframe(tpl)
                    csv = tpl.to_csv(index=False).encode('utf-8')
                    st.download_button("下载模板", csv, "对照表模板.csv")
            except Exception as e:
                st.error(str(e))

# ════════════════════════════════════════════════════════
# 工具2: 序时帐处理
# ════════════════════════════════════════════════════════
elif tool == "📋 序时帐处理":
    st.subheader("序时帐处理")

    balance_file = st.file_uploader("1. 科目余额表", type=["xlsx", "csv"], key="bal")
    journal_file = st.file_uploader("2. 序时帐", type=["xlsx", "csv"], key="jrn")

    if balance_file and journal_file:
        from core.journal_engine import JournalEngine, ColumnMapping, HierarchyRule
        engine = JournalEngine()

        bal_df = pd.read_csv(balance_file) if balance_file.name.endswith('.csv') else pd.read_excel(balance_file)
        jrn_df = pd.read_csv(journal_file) if journal_file.name.endswith('.csv') else pd.read_excel(journal_file)

        # 列映射
        cols = list(jrn_df.columns)
        date_col = st.selectbox("日期列", cols, index=_find_col(cols, ["日期", "凭证日期"]))
        vtype_col = st.selectbox("凭证类型列", cols, index=_find_col(cols, ["凭证类型"]))
        vno_col = st.selectbox("凭证编号列", cols, index=_find_col(cols, ["凭证号", "凭证编号"]))
        debit_col = st.selectbox("借方金额列", cols, index=_find_col(cols, ["借方"]))
        credit_col = st.selectbox("贷方金额列", cols, index=_find_col(cols, ["贷方"]))
        code_col = st.selectbox("科目代码列", cols, index=_find_col(cols, ["科目代码"]))
        name_col = st.selectbox("科目名称列", cols, index=_find_col(cols, ["科目名称"]))

        bal_code = st.selectbox("余额表-科目代码列", list(bal_df.columns))

        if st.button("处理"):
            mapping = ColumnMapping(date=date_col, voucher_type=vtype_col, voucher_no=vno_col,
                                     debit=debit_col, credit=credit_col,
                                     account_code=code_col, account_name=name_col)
            hierarchy = engine.infer_hierarchy(bal_df, bal_code)
            result = engine.process(jrn_df, mapping, hierarchy)
            st.dataframe(result.head(100))
            buf = io.BytesIO()
            result.to_excel(buf, index=False)
            st.download_button("下载结果", buf.getvalue(), "序时帐处理结果.xlsx")

# ════════════════════════════════════════════════════════
# 工具3: 阿里TBD打标
# ════════════════════════════════════════════════════════
elif tool == "🏷️ 阿里TBD打标":
    st.subheader("阿里TBD打标")
    st.info("TBD打标功能建议使用桌面版（功能完整度更高）")
    st.markdown("上传TBD文件 + 配比表后点击处理即可。完整UI请使用桌面版 `心动tool.app`。")

# ════════════════════════════════════════════════════════
# 工具4: 阿里TBD对方科目
# ════════════════════════════════════════════════════════
elif tool == "🔀 阿里TBD对方科目":
    st.subheader("阿里TBD对方科目")

    journal_file = st.file_uploader("序时帐", type=["xlsx", "csv"], key="ali_jrn")
    if journal_file:
        from core.journal_engine import JournalEngine, ColumnMapping
        engine = JournalEngine()
        df = pd.read_csv(journal_file) if journal_file.name.endswith('.csv') else pd.read_excel(journal_file)
        cols = list(df.columns)

        date_c = st.selectbox("日期列", cols, index=_find_col(cols, ["GL日期", "日期"]))
        vno_c = st.selectbox("凭证号列", cols, index=_find_col(cols, ["单据编号", "凭证号"]))
        debit_c = st.selectbox("借方列", cols, index=_find_col(cols, ["本币借项发生额", "借方"]))
        credit_c = st.selectbox("贷方列", cols, index=_find_col(cols, ["本币贷项发生额", "贷方"]))
        code_c = st.selectbox("科目代码列", cols, index=_find_col(cols, ["科目代码"]))
        name_c = st.selectbox("科目名称列", cols, index=_find_col(cols, ["会计科目描述", "科目名称"]))
        abstract_c = st.selectbox("摘要列", cols, index=_find_col(cols, ["日记帐行说明", "摘要"]))

        if st.button("计算对方科目"):
            mapping = ColumnMapping(date=date_c, voucher_type="", voucher_no=vno_c,
                                     debit=debit_c, credit=credit_c,
                                     account_code=code_c, account_name=name_c,
                                     abstract=abstract_c)
            counterpart, debug = engine._compute_counterparts(df, mapping)
            result = df.copy()
            result["对方科目"] = counterpart.values
            st.dataframe(result.head(100))
            buf = io.BytesIO()
            result.to_excel(buf, index=False)
            st.download_button("下载结果", buf.getvalue(), "阿里对方科目结果.xlsx")

# ════════════════════════════════════════════════════════
# 工具5: 凭证抽查
# ════════════════════════════════════════════════════════
elif tool == "🎯 凭证抽查":
    st.subheader("凭证抽查")

    journal_file = st.file_uploader("序时帐", type=["xlsx", "csv"], key="sample_jrn")
    if journal_file:
        from core.sample_engine import *
        from core.journal_engine import JournalEngine
        engine = JournalEngine()
        df = pd.read_csv(journal_file) if journal_file.name.endswith('.csv') else pd.read_excel(journal_file)
        cols = list(df.columns)

        c1, c2 = st.columns(2)
        with c1:
            date_c = st.selectbox("日期列", cols, index=_find_col(cols, ["日期"]))
            vno_c = st.selectbox("凭证号列", cols, index=_find_col(cols, ["凭证号"]))
            debit_c = st.selectbox("借方列", cols, index=_find_col(cols, ["借方"]))
            credit_c = st.selectbox("贷方列", cols, index=_find_col(cols, ["贷方"]))
        with c2:
            code_c = st.selectbox("科目代码列", cols, index=_find_col(cols, ["科目代码"]))
            name_c = st.selectbox("科目名称列", cols, index=_find_col(cols, ["科目名称"]))
            abstract_c = st.selectbox("摘要列", cols, index=_find_col(cols, ["摘要"]))
            lv1_c = st.selectbox("一级科目列(可选)", ["(无)"] + cols)

        subj_mode = st.radio("科目过滤", ["全科目", "指定代码/名称", "一级科目", "模糊匹配"])
        subj_val = st.text_input("过滤值") if subj_mode != "全科目" else ""

        rule_mode = st.radio("抽样规则", ["全量", "按金额", "按比例", "按日期", "两端抽样"])
        params = {"big_threshold": 50000, "small_ratio": 0.1}
        if rule_mode == "按金额":
            params["big_threshold"] = st.number_input("大额阈值", value=50000)
            params["small_ratio"] = st.number_input("小额比例(%)", value=10) / 100
        elif rule_mode == "按比例":
            params["percentage"] = st.number_input("比例(%)", value=5) / 100
        elif rule_mode == "按日期":
            params["per_month_count"] = st.number_input("每月笔数", value=5)
        elif rule_mode == "两端抽样":
            params["top_n"] = st.number_input("最大N笔", value=10)
            params["bottom_n"] = st.number_input("最小N笔", value=5)

        if st.button("执行抽样"):
            mode_map = {"全科目": "all", "指定代码/名称": "specific", "一级科目": "toplevel", "模糊匹配": "fuzzy"}
            sf = build_subject_filter(mode_map[subj_mode], subj_val)
            rule_map = {"全量": "full", "按金额": "amount", "按比例": "ratio", "按日期": "date", "两端抽样": "extreme"}
            sr = build_sample_rule(rule_map[rule_mode], params)

            config = SampleConfig(subject_filter=sf, sample_rule=sr,
                                   date_col=date_c, voucher_col=vno_c, summary_col=abstract_c,
                                   account_code_col=code_c, account_name_col=name_c,
                                   debit_col=debit_c, credit_col=credit_c, abstract_col=abstract_c,
                                   level1_col=lv1_c if lv1_c != "(无)" else "")
            result = execute_sampling(df, config, engine)
            st.dataframe(result.head(100))
            buf = io.BytesIO()
            result.to_excel(buf, index=False)
            st.download_button("下载抽查底稿", buf.getvalue(), "凭证抽查底稿.xlsx")

# ════════════════════════════════════════════════════════
# 工具6: 银行流水核对
# ════════════════════════════════════════════════════════
elif tool == "🏦 银行流水核对":
    st.subheader("银行流水核对")

    gl_file = st.file_uploader("序时帐", type=["xlsx", "csv"], key="gl")
    bank_file = st.file_uploader("银行流水", type=["xlsx", "csv"], key="bank")

    if gl_file and bank_file:
        from core.bankflow_engine import GLConfig, BankConfig, GLProcessor, BankProcessor, ReconciliationEngine

        gl_df = pd.read_csv(gl_file) if gl_file.name.endswith('.csv') else pd.read_excel(gl_file)
        bank_df = pd.read_csv(bank_file) if bank_file.name.endswith('.csv') else pd.read_excel(bank_file)

        st.markdown("**序时帐列映射**")
        gcols = list(gl_df.columns)
        g_date = st.selectbox("日期列", gcols, key="g_date", index=_find_col(gcols, ["日期"]))
        g_vno = st.selectbox("凭证号列", gcols, key="g_vno", index=_find_col(gcols, ["凭证号"]))
        g_code = st.selectbox("科目代码列", gcols, key="g_code", index=_find_col(gcols, ["科目代码"]))
        g_name = st.selectbox("科目名称列", gcols, key="g_name", index=_find_col(gcols, ["科目名称"]))
        g_debit = st.selectbox("借方列", gcols, key="g_debit", index=_find_col(gcols, ["借方"]))
        g_credit = st.selectbox("贷方列", gcols, key="g_credit", index=_find_col(gcols, ["贷方"]))
        g_subj = st.text_input("银行科目代码前缀", "1002")

        st.markdown("**银行流水列映射**")
        bcols = list(bank_df.columns)
        b_date = st.selectbox("日期列", bcols, key="b_date", index=_find_col(bcols, ["日期", "交易日期"]))
        b_inc = st.selectbox("收入列", bcols, key="b_inc", index=_find_col(bcols, ["收入", "贷方"]))
        b_exp = st.selectbox("支出列", bcols, key="b_exp", index=_find_col(bcols, ["支出", "借方"]))
        b_partner = st.selectbox("交易对手列", bcols, key="b_part", index=_find_col(bcols, ["对手", "对方户名"]))

        if st.button("开始核对"):
            gl_cfg = GLConfig(file_path="", date_col=g_date, voucher_col=g_vno,
                               subject_code_col=g_code, subject_name_col=g_name,
                               debit_col=g_debit, credit_col=g_credit,
                               bank_subjects=g_subj.split(","))
            bank_cfg = BankConfig(file_path="", date_col=b_date, income_col=b_inc,
                                   expense_col=b_exp, counterparty_col=b_partner)

            # 临时保存到文件再加载（引擎设计）
            with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
                gl_df.to_excel(f.name, index=False)
                gl_cfg.file_path = f.name
            with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
                bank_df.to_excel(f.name, index=False)
                bank_cfg.file_path = f.name

            gl_proc = GLProcessor(gl_cfg)
            b_proc = BankProcessor(bank_cfg)
            gl_data = gl_proc.load()
            bank_data = b_proc.load()
            eng = ReconciliationEngine(bank_data, gl_data)
            summary, detail = eng.run()
            st.dataframe(detail.head(200))
            buf = io.BytesIO()
            detail.to_excel(buf, index=False)
            st.download_button("下载核对底稿", buf.getvalue(), "银行流水核对底稿.xlsx")

# ════════════════════════════════════════════════════════
# 工具7: 外部链接提取替换
# ════════════════════════════════════════════════════════
elif tool == "🔗 外部链接提取替换":
    st.subheader("外部链接提取替换")
    st.info("批量扫描文件夹模式建议使用桌面版。网页版仅支持单文件上传。")

    excel_files = st.file_uploader("上传 Excel 文件", type=["xlsx", "xlsm"], accept_multiple_files=True)
    if excel_files:
        from core.link_engine import LinkEngine
        engine = LinkEngine()
        links = {}

        for f in excel_files:
            with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tf:
                tf.write(f.read())
                fp = tf.name
            try:
                file_links = engine.extract_links([fp])
                links.update(file_links)
            except Exception as e:
                st.warning(f"{f.name}: {e}")

        if links:
            st.write(f"找到 {len(links)} 条唯外部链接:")
            link_list = list(links.keys())
            replacements = {}
            for i, link in enumerate(link_list):
                c1, c2 = st.columns([3, 2])
                with c1:
                    st.code(link, language=None)
                with c2:
                    new_link = st.text_input(f"替换为", key=f"link_{i}")
                    if new_link:
                        replacements[link] = new_link
            if st.button("执行替换"):
                # Web 版只读报告，不修改原文件
                st.warning("网页版仅展示扫描结果，替换请使用桌面版")


# ════════════════════════════════════════════════════════
# 辅助函数
# ════════════════════════════════════════════════════════
def _find_col(cols: list[str], keywords: list[str]) -> int:
    """在列名列表中查找匹配关键词的列索引"""
    for kw in keywords:
        for i, c in enumerate(cols):
            if kw in str(c):
                return i
    return 0
