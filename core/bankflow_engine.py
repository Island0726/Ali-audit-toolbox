"""银行流水核对核心引擎 — 封装 skill 中的逻辑，提供 Python API

基于 bank-flow-reconciliation skill 的脚本（bankflow_precheck/merge/reconcile）
重构而来，保留核心算法但提供直接调用的接口。
"""
from __future__ import annotations

import os
import re
import math
import json
import itertools
from dataclasses import dataclass, field
from datetime import datetime
from collections import Counter

import pandas as pd
import numpy as np
import warnings

warnings.filterwarnings('ignore')

try:
    from rapidfuzz import fuzz
    HAS_RAPIDFUZZ = True
except ImportError:
    HAS_RAPIDFUZZ = False
    import difflib


# ── 工具函数 ──

def safe_float(val) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0.0
    try:
        s = str(val).replace(',', '').strip()
        return float(s) if s else 0.0
    except Exception:
        return 0.0


def format_date(val):
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        pass

    if isinstance(val, (pd.Timestamp, datetime)):
        return val.strftime('%Y-%m-%d')

    s = str(val).strip()
    if not s:
        return None

    try:
        dt = pd.to_datetime(s, errors='coerce', dayfirst=False)
        if pd.notna(dt):
            return dt.strftime('%Y-%m-%d')
    except Exception:
        pass

    # 中文：2025年1月3日
    m = re.match(r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?', s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    # 点：2025.01.03
    m = re.match(r'(\d{4})\.(\d{1,2})\.(\d{1,2})', s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    # 纯数字：20250103
    m = re.match(r'^(\d{4})(\d{2})(\d{2})$', s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return None


def read_data_file(file_path: str, **kwargs) -> pd.DataFrame:
    """自动识别 .xlsx/.xls/.csv"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.csv':
        for enc in ['utf-8', 'gbk', 'gb18030', 'utf-8-sig']:
            try:
                return pd.read_csv(file_path, encoding=enc, **kwargs)
            except UnicodeDecodeError:
                continue
        raise ValueError(f"无法解码 CSV: {file_path}")
    return pd.read_excel(file_path, **kwargs)


def smart_header_row(file_path: str, max_check: int = 15) -> int:
    """智能检测表头行：哪一行命中关键词最多"""
    HEADER_KEYWORDS = [
        "日期", "凭证", "借", "贷", "科目", "摘要", "金额",
        "代码", "名称", "余额", "类型", "编号", "对手", "账户",
        "date", "voucher", "debit", "credit", "code", "name", "amount",
    ]
    try:
        raw = read_data_file(file_path, header=None, dtype=str)
    except Exception:
        return 0

    if raw.empty or len(raw.columns) < 2:
        return 0

    best_row = 0
    best_score = -1
    for i in range(min(len(raw), max_check)):
        score = sum(
            1 for c in raw.iloc[i]
            if pd.notna(c) and any(kw in str(c) for kw in HEADER_KEYWORDS)
        )
        if score > best_score:
            best_score = score
            best_row = i

    return best_row if best_score > 0 else 0


# ── 配置 ──

@dataclass
class GLConfig:
    """序时账配置"""
    file_path: str = ""
    date_col: str = ""
    voucher_col: str = ""
    subject_code_col: str = ""
    subject_name_col: str = ""
    debit_col: str = ""
    credit_col: str = ""
    summary_col: str = ""
    counterparty_col: str = ""   # 直接模式：银行存款行上的客商列
    partner_helper_col: str = "" # 拆分模式：对方科目行的辅助列
    bank_subjects: list[str] = field(default_factory=list)  # 银行存款科目代码前缀
    company_col: str = ""
    account_col: str = ""

    def is_valid(self) -> bool:
        return all([self.file_path, self.date_col, self.voucher_col,
                     self.subject_code_col, self.debit_col, self.credit_col,
                     self.bank_subjects])


@dataclass
class BankConfig:
    """银行流水配置"""
    file_path: str = ""
    date_col: str = ""
    income_col: str = ""
    expense_col: str = ""
    counterparty_col: str = ""
    summary_col: str = ""
    account_col: str = ""

    def is_valid(self) -> bool:
        return all([self.file_path, self.date_col, self.income_col, self.expense_col])


# ── 数据预处理 ──

class DataCleaner:
    @staticmethod
    def clean_name(text: str) -> str:
        if not isinstance(text, str):
            return ""
        text = text.strip().replace('　', ' ')
        text = re.sub(r'\(.*?\)', '', text)
        text = re.sub(r'（.*?）', '', text)
        text = text.replace("()", "").replace("（）", "")
        return text.strip()


class SimilarityEngine:
    def compute(self, a: str, b: str) -> float:
        t1 = DataCleaner.clean_name(a)
        t2 = DataCleaner.clean_name(b)
        if not t1 or not t2:
            return 0.0
        if t1 in t2 or t2 in t1:
            return 1.0
        if HAS_RAPIDFUZZ:
            return fuzz.token_sort_ratio(t1, t2) / 100.0
        return difflib.SequenceMatcher(None, t1, t2).ratio()


# ── 序时账处理（拆分模式） ──

class GLProcessor:
    MAX_SPLIT_LIMIT = 30

    def __init__(self, cfg: GLConfig):
        self.cfg = cfg
        self.cleaner = DataCleaner()

    def load(self) -> pd.DataFrame:
        if not self.cfg.file_path or not os.path.exists(self.cfg.file_path):
            return pd.DataFrame()
        try:
            df = read_data_file(self.cfg.file_path, dtype=str, keep_default_na=False)
            df = df.replace('', np.nan)
        except Exception:
            return pd.DataFrame()
        if df.empty:
            return df
        df.columns = [str(c).strip() for c in df.columns]

        subj_col = self.cfg.subject_code_col or self.cfg.subject_name_col
        if not subj_col or subj_col not in df.columns:
            return pd.DataFrame()

        bank_subjects = [s.strip() for s in self.cfg.bank_subjects if s.strip()]
        if not bank_subjects:
            return pd.DataFrame()

        df['__is_target__'] = df[subj_col].apply(
            lambda v: bool(v) and not pd.isna(v)
            and any(str(v).startswith(s) for s in bank_subjects)
        )

        target_rows = df[df['__is_target__']]
        if target_rows.empty:
            return pd.DataFrame()

        records = []
        for _, r in target_rows.iterrows():
            d = safe_float(r.get(self.cfg.debit_col))
            c = safe_float(r.get(self.cfg.credit_col))
            if abs(d - c) < 0.005:
                continue

            rec = r.to_dict()
            net = d - c
            rec['__net_amount__'] = net
            rec['__debit__'] = d
            rec['__credit__'] = c

            date_raw = r.get(self.cfg.date_col)
            rec['__date__'] = format_date(date_raw)
            rec['__voucher__'] = str(r.get(self.cfg.voucher_col, ''))
            rec['__summary__'] = str(r.get(self.cfg.summary_col, '')) if pd.notna(r.get(self.cfg.summary_col)) else ''

            # 交易对手
            partner = None
            if self.cfg.counterparty_col and self.cfg.counterparty_col in df.columns:
                v = r.get(self.cfg.counterparty_col)
                if pd.notna(v) and str(v).strip():
                    partner = str(v).strip()
            rec['__partner_raw__'] = partner
            rec['__partner__'] = self.cleaner.clean_name(partner)
            records.append(rec)

        return pd.DataFrame(records)


# ── 银行流水处理 ──

class BankProcessor:
    def __init__(self, cfg: BankConfig):
        self.cfg = cfg
        self.cleaner = DataCleaner()

    def load(self) -> pd.DataFrame:
        if not self.cfg.file_path or not os.path.exists(self.cfg.file_path):
            return pd.DataFrame()
        try:
            df = read_data_file(self.cfg.file_path, dtype=str, keep_default_na=False)
            df = df.replace('', np.nan)
        except Exception:
            return pd.DataFrame()
        if df.empty:
            return df
        df.columns = [str(c).strip() for c in df.columns]

        records = []
        for _, row in df.iterrows():
            inc = safe_float(row.get(self.cfg.income_col))
            exp = safe_float(row.get(self.cfg.expense_col))
            amt = inc - exp
            if abs(amt) < 0.005:
                continue

            rec = row.to_dict()
            rec['__bank_date__'] = format_date(row.get(self.cfg.date_col))
            rec['__bank_amount__'] = amt
            rec['__bank_summary__'] = str(row.get(self.cfg.summary_col, '')) if pd.notna(row.get(self.cfg.summary_col)) else ''

            p = row.get(self.cfg.counterparty_col) if self.cfg.counterparty_col else None
            rec['__bank_partner__'] = self.cleaner.clean_name(p)

            records.append(rec)

        result = pd.DataFrame(records)
        if not result.empty:
            result['__dt__'] = pd.to_datetime(result['__bank_date__'], errors='coerce')
            result['__month__'] = result['__dt__'].dt.to_period('M')
        return result


# ── 核对引擎（9 层匹配） ──

class ReconciliationEngine:
    def __init__(self, df_bank: pd.DataFrame, df_gl: pd.DataFrame):
        self.full_bank = df_bank.copy()
        self.full_gl = df_gl.copy()
        self.sim = SimilarityEngine()
        self.match_counter = 0
        self.l_stats = {}
        self.full_bank['matched_id'] = None
        self.full_bank['match_desc'] = None
        self.full_gl['matched_id'] = None
        self.full_gl['match_desc'] = None

        if not self.full_gl.empty:
            self.full_gl['__dt__'] = pd.to_datetime(
                self.full_gl.get('__date__', pd.Series([None] * len(self.full_gl))),
                errors='coerce',
            )
            self.full_gl['__month__'] = self.full_gl['__dt__'].dt.to_period('M')

    def run(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """执行核对，返回 (summary_df, detail_df)"""
        if self.full_bank.empty or self.full_gl.empty:
            return pd.DataFrame(), pd.DataFrame()

        # 按月份分组处理
        months_b = set(self.full_bank['__month__'].dropna().unique())
        months_g = set(self.full_gl['__month__'].dropna().unique())
        all_months = sorted(months_b | months_g)

        for m in all_months:
            b_idxs = self.full_bank[self.full_bank['__month__'] == m].index.tolist()
            g_idxs = self.full_gl[self.full_gl['__month__'] == m].index.tolist()
            if not b_idxs or not g_idxs:
                continue
            self._run_all_layers(b_idxs, g_idxs)

        # 跨月边界（月末/月初）
        self._l9_cross_month()

        return self._summary(), self._detail()

    def _mark(self, b_ids: list, g_ids: list, desc: str) -> None:
        self.match_counter += 1
        mid = f"M{self.match_counter:05d}"
        if b_ids:
            self.full_bank.loc[b_ids, 'matched_id'] = mid
            self.full_bank.loc[b_ids, 'match_desc'] = desc
        if g_ids:
            self.full_gl.loc[g_ids, 'matched_id'] = mid
            self.full_gl.loc[g_ids, 'match_desc'] = desc

    def _run_all_layers(self, b_idxs, g_idxs) -> None:
        self._l1_partner_exact(b_idxs, g_idxs)
        self._l2_summary_exact(b_idxs, g_idxs)
        self._l3_smart_split(b_idxs, g_idxs)
        self._l6_same_month_amount(b_idxs, g_idxs)
        self._l8_brute_force(b_idxs, g_idxs)

    # L1: 交易对手精准匹配
    def _l1_partner_exact(self, b_idxs, g_idxs) -> None:
        g_valid = self.full_gl.loc[g_idxs]
        g_valid = g_valid[
            g_valid['matched_id'].isnull()
            & g_valid['__partner__'].notna()
            & (g_valid['__partner__'] != '')
        ]
        if g_valid.empty:
            return

        pairs = []
        for g_idx, g_row in g_valid.iterrows():
            partner = g_row['__partner__']
            amt = g_row['__net_amount__']
            mon = g_row['__month__']
            for b_idx, b_row in self.full_bank.loc[b_idxs].iterrows():
                if pd.notna(b_row['matched_id']):
                    continue
                if b_row['__month__'] != mon:
                    continue
                if abs(b_row['__bank_amount__'] - amt) >= 0.005:
                    continue
                b_partner = b_row['__bank_partner__']
                if not b_partner:
                    continue
                if partner == b_partner:
                    score = 3.0
                elif partner in b_partner:
                    score = 2.0 + len(partner) / max(len(b_partner), 1)
                elif len(b_partner) >= 2 and b_partner in partner:
                    score = 1.0 + len(b_partner) / max(len(partner), 1)
                else:
                    continue
                pairs.append((g_idx, b_idx, score))

        pairs.sort(key=lambda x: (-x[2], x[0], x[1]))
        used_g, used_b = set(), set()
        cnt = 0
        for g_idx, b_idx, _ in pairs:
            if g_idx in used_g or b_idx in used_b:
                continue
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']) or pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                continue
            self._mark([b_idx], [g_idx], "L1:交易对手-精准")
            used_g.add(g_idx)
            used_b.add(b_idx)
            cnt += 1
        if cnt:
            self.l_stats['L1'] = self.l_stats.get('L1', 0) + cnt

    # L2: 摘要精准匹配
    def _l2_summary_exact(self, b_idxs, g_idxs) -> None:
        g_valid = self.full_gl.loc[g_idxs]
        g_valid = g_valid[
            g_valid['matched_id'].isnull()
            & g_valid['__summary__'].notna()
            & (g_valid['__summary__'] != '')
        ]
        if g_valid.empty:
            return

        cnt = 0
        for g_idx, g_row in g_valid.iterrows():
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                continue
            summary = g_row['__summary__']
            amt = g_row['__net_amount__']
            mon = g_row['__month__']
            for b_idx, b_row in self.full_bank.loc[b_idxs].iterrows():
                if pd.notna(b_row['matched_id']):
                    continue
                if b_row['__month__'] != mon:
                    continue
                if abs(b_row['__bank_amount__'] - amt) >= 0.005:
                    continue
                b_partner = b_row['__bank_partner__']
                if b_partner and len(b_partner) > 1 and b_partner in summary:
                    self._mark([b_idx], [g_idx], "L2:摘要-精准")
                    cnt += 1
                    break
        if cnt:
            self.l_stats['L2'] = self.l_stats.get('L2', 0) + cnt

    # L3: 同商户定向凑数
    def _l3_smart_split(self, b_idxs, g_idxs) -> None:
        # 简化版：同月同金额按日期邻近聚合
        b_avail = self.full_bank.loc[b_idxs]
        b_avail = b_avail[b_avail['matched_id'].isnull() & b_avail['__bank_partner__'].notna()
                       & (b_avail['__bank_partner__'] != '')]
        if b_avail.empty:
            return

        # 按 partner + month 分组
        g_avail = self.full_gl.loc[g_idxs]
        g_avail = g_avail[g_avail['matched_id'].isnull() & g_avail['__partner__'].notna()
                       & (g_avail['__partner__'] != '')]

        cnt = 0
        used_b, used_g = set(), set()
        for (partner, mon), b_grp in b_avail.groupby(['__bank_partner__', '__month__']):
            if len(b_grp) < 2:
                continue
            g_grp = g_avail[(g_avail['__partner__'] == partner) & (g_avail['__month__'] == mon)]
            if g_grp.empty:
                continue

            for b_idx, b_row in b_grp.iterrows():
                if b_idx in used_b:
                    continue
                target = b_row['__bank_amount__']
                # 找 N:1 组合
                for r in range(2, min(len(g_grp), 6) + 1):
                    for combo in itertools.combinations(g_grp.index.tolist(), r):
                        if any(g in used_g for g in combo):
                            continue
                        combo_sum = sum(
                            self.full_gl.loc[g, '__net_amount__'] for g in combo
                        )
                        if abs(combo_sum - target) < 0.005:
                            self._mark([b_idx], list(combo), "L3:同商户-定向凑数")
                            used_b.add(b_idx)
                            used_g.update(combo)
                            cnt += 1
                            break
                    else:
                        continue
                    break

        if cnt:
            self.l_stats['L3'] = self.l_stats.get('L3', 0) + cnt

    # L6: 同月同金额（无对手辅助）
    def _l6_same_month_amount(self, b_idxs, g_idxs) -> None:
        b_avail = self.full_bank.loc[b_idxs]
        b_avail = b_avail[b_avail['matched_id'].isnull()]
        g_avail = self.full_gl.loc[g_idxs]
        g_avail = g_avail[g_avail['matched_id'].isnull()]

        cnt = 0
        for b_idx, b_row in b_avail.iterrows():
            if pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                continue
            target = b_row['__bank_amount__']
            mon = b_row['__month__']
            for g_idx, g_row in g_avail[g_avail['__month__'] == mon].iterrows():
                if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                    continue
                if abs(g_row['__net_amount__'] - target) < 0.005:
                    self._mark([b_idx], [g_idx], "L6:同月金额")
                    cnt += 1
                    break
        if cnt:
            self.l_stats['L6'] = self.l_stats.get('L6', 0) + cnt

    # L8: 暴力凑数（双向）
    def _l8_brute_force(self, b_idxs, g_idxs) -> None:
        b_avail = self.full_bank.loc[b_idxs]
        b_avail = b_avail[b_avail['matched_id'].isnull()]
        g_avail = self.full_gl.loc[g_idxs]
        g_avail = g_avail[g_avail['matched_id'].isnull()]
        if b_avail.empty or g_avail.empty:
            return

        cnt = 0
        # 按月处理
        for m, grp_b in b_avail.groupby('__month__'):
            grp_g = g_avail[g_avail['__month__'] == m]
            if grp_g.empty:
                continue
            g_pool = list(grp_g.iterrows())
            for b_idx, b_row in grp_b.iterrows():
                if pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                    continue
                target = b_row['__bank_amount__']
                # 1:1
                for g_idx, g_row in g_pool:
                    if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                        continue
                    if abs(g_row['__net_amount__'] - target) < 0.005:
                        self._mark([b_idx], [g_idx], "L8:凑数")
                        cnt += 1
                        break
                else:
                    # N:1
                    avail_g = [(g_idx, g_row) for g_idx, g_row in g_pool
                                if pd.isna(self.full_gl.loc[g_idx, 'matched_id'])]
                    avail_g.sort(key=lambda x: abs((x[1]['__dt__'] - b_row['__dt__']).days
                                                   if pd.notna(x[1]['__dt__']) else 999))
                    avail_g = avail_g[:30]
                    found = False
                    for r in range(2, 6):
                        if found:
                            break
                        for combo in itertools.combinations(avail_g, r):
                            s = sum(g[1]['__net_amount__'] for g in combo)
                            if abs(s - target) < 0.005:
                                self._mark([b_idx], [g[0] for g in combo], "L8:凑数")
                                cnt += 1
                                found = True
                                break
        if cnt:
            self.l_stats['L8'] = self.l_stats.get('L8', 0) + cnt

    # L9: 跨月边界（月初/月末）
    def _l9_cross_month(self) -> None:
        """对月初/月末记录尝试跨月匹配"""
        if self.full_gl.empty or self.full_bank.empty:
            return

        # 暂存原始月份，标记月初/月末记录
        b_orig = self.full_bank['__month__'].copy()
        g_orig = self.full_gl['__month__'].copy()

        # 月初（1-3 日）→ 上个月
        for df in [self.full_bank, self.full_gl]:
            mask = df['__dt__'].dt.day <= 3
            df.loc[mask, '__month__'] = (df.loc[mask, '__dt__'] - pd.DateOffset(months=1)).dt.to_period('M')

        # 重新匹配
        all_months = set(self.full_bank['__month__'].dropna().unique()) | set(self.full_gl['__month__'].dropna().unique())
        cnt = 0
        for m in all_months:
            b_idxs = self.full_bank[self.full_bank['__month__'] == m].index.tolist()
            g_idxs = self.full_gl[self.full_gl['__month__'] == m].index.tolist()
            if not b_idxs or not g_idxs:
                continue
            before = self.match_counter
            self._run_all_layers(b_idxs, g_idxs)
            cnt += self.match_counter - before

        # 还原月份
        self.full_bank['__month__'] = b_orig
        self.full_gl['__month__'] = g_orig

        if cnt:
            self.l_stats['L9'] = self.l_stats.get('L9', 0) + cnt

    # ── 汇总输出 ──

    def _summary(self) -> pd.DataFrame:
        if self.full_bank.empty:
            return pd.DataFrame()
        b_total = len(self.full_bank)
        b_matched = self.full_bank['matched_id'].notna().sum()
        b_amt = self.full_bank['__bank_amount__'].abs().sum()
        b_matched_amt = self.full_bank[self.full_bank['matched_id'].notna()]['__bank_amount__'].abs().sum()

        g_total = len(self.full_gl)
        g_matched = self.full_gl['matched_id'].notna().sum()
        g_amt = self.full_gl['__net_amount__'].abs().sum()
        g_matched_amt = self.full_gl[self.full_gl['matched_id'].notna()]['__net_amount__'].abs().sum()

        rate_b_amt = b_matched_amt / b_amt if b_amt > 0 else 0
        rate_b_cnt = b_matched / b_total if b_total > 0 else 0
        rate_g_amt = g_matched_amt / g_amt if g_amt > 0 else 0
        rate_g_cnt = g_matched / g_total if g_total > 0 else 0

        return pd.DataFrame([{
            '银行流水总笔数': b_total,
            '银行流水匹配笔数': b_matched,
            '银行流水匹配率(条数)': rate_b_cnt,
            '银行流水匹配率(金额)': rate_b_amt,
            '序时账总笔数': g_total,
            '序时账匹配笔数': g_matched,
            '序时账匹配率(条数)': rate_g_cnt,
            '序时账匹配率(金额)': rate_g_amt,
            'L1': self.l_stats.get('L1', 0),
            'L2': self.l_stats.get('L2', 0),
            'L3': self.l_stats.get('L3', 0),
            'L6': self.l_stats.get('L6', 0),
            'L8': self.l_stats.get('L8', 0),
            'L9': self.l_stats.get('L9', 0),
        }])

    def _detail(self) -> pd.DataFrame:
        """生成左右对照明细"""
        rows = []
        matched_ids = set(self.full_bank['matched_id'].dropna()) | set(self.full_gl['matched_id'].dropna())

        for mid in sorted(matched_ids, key=lambda x: str(x)):
            b_sub = self.full_bank[self.full_bank['matched_id'] == mid]
            g_sub = self.full_gl[self.full_gl['matched_id'] == mid]
            mtype = (b_sub['match_desc'].iloc[0] if not b_sub.empty
                     else g_sub['match_desc'].iloc[0])
            max_len = max(len(b_sub), len(g_sub))
            for i in range(max_len):
                row = {
                    '匹配编号': mid,
                    '匹配类型': mtype,
                    '核对状态': '已匹配',
                }
                if i < len(b_sub):
                    br = b_sub.iloc[i]
                    row.update({
                        '银行流水_日期': br.get('__bank_date__', ''),
                        '银行流水_收入': br.get(self.full_bank.get('income_col_attr', '__bank_amount__'), ''),
                        '银行流水_支出': '',
                        '银行流水_对手': br.get('__bank_partner__', ''),
                        '银行流水_摘要': br.get('__bank_summary__', ''),
                    })
                    if br['__bank_amount__'] < 0:
                        row['银行流水_支出'] = abs(br['__bank_amount__'])
                        row['银行流水_收入'] = ''
                if i < len(g_sub):
                    gr = g_sub.iloc[i]
                    row.update({
                        '序时账_日期': gr.get('__date__', ''),
                        '序时账_凭证号': gr.get('__voucher__', ''),
                        '序时账_借方': gr.get('__debit__', ''),
                        '序时账_贷方': gr.get('__credit__', ''),
                        '序时账_对手': gr.get('__partner__', ''),
                        '序时账_摘要': gr.get('__summary__', ''),
                    })
                rows.append(row)

        # 未匹配 - 银行
        for _, r in self.full_bank[self.full_bank['matched_id'].isnull()].iterrows():
            rows.append({
                '核对状态': '未匹配-银行流水',
                '银行流水_日期': r.get('__bank_date__', ''),
                '银行流水_收入': r['__bank_amount__'] if r['__bank_amount__'] > 0 else '',
                '银行流水_支出': abs(r['__bank_amount__']) if r['__bank_amount__'] < 0 else '',
                '银行流水_对手': r.get('__bank_partner__', ''),
                '银行流水_摘要': r.get('__bank_summary__', ''),
            })

        # 未匹配 - 序时账
        for _, r in self.full_gl[self.full_gl['matched_id'].isnull()].iterrows():
            rows.append({
                '核对状态': '未匹配-序时账',
                '序时账_日期': r.get('__date__', ''),
                '序时账_凭证号': r.get('__voucher__', ''),
                '序时账_借方': r.get('__debit__', 0),
                '序时账_贷方': r.get('__credit__', 0),
                '序时账_对手': r.get('__partner__', ''),
                '序时账_摘要': r.get('__summary__', ''),
            })

        return pd.DataFrame(rows)