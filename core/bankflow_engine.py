"""银行流水核对核心引擎 — 移植自 bank-flow-reconciliation skill

完整移植 skill 脚本 bankflow_reconcile.py 的能力：
- 序时账凭证级拆分（直接模式 + 拆分模式提取客商）
- [公司+账号] 分组核对（多账户）
- 日期范围 / 主体过滤
- 9 层递进匹配（L1~L9）
- 明细保留原始列 + 交易对手核对状态

保持原有公共 API：GLConfig/BankConfig/GLProcessor/BankProcessor/ReconciliationEngine，
内部字段名（__net_amount__ 等）与既有测试兼容。
"""
from __future__ import annotations

import itertools
import os
import re
import warnings

# 不在模块级全局 filterwarnings：那会隐藏进程内所有真实警告。
# 改为在读写 Excel 的 IO 边界用局部上下文抑制已知噪音（见 _quiet_excel_warnings）。
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from importlib.util import find_spec

import numpy as np
import pandas as pd


@contextmanager
def _quiet_excel_warnings():
    """仅在读写 Excel 期间局部抑制已知噪音警告，出了这个范围立即恢复。"""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=FutureWarning)
        warnings.filterwarnings("ignore", module="openpyxl")
        yield

HAS_RAPIDFUZZ = find_spec("rapidfuzz") is not None
if HAS_RAPIDFUZZ:
    from rapidfuzz import fuzz
else:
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

def largest_remainder_allocate(total_value: float, items: list,
                               total_cp: float, scale: int) -> list[float]:
    """最大余数法把 total_value 按比例拆到各客商，保证总额严格守恒。

    参数:
        total_value: 待分配的金额（借方或贷方毛额）
        items: [(客商名, 对方行金额), ...]，按对方行金额占比分配
        total_cp: items 中对方行金额的合计，必须 > 0 才能按比例分
        scale: 小数精度倍数（如 100 表示保留 2 位小数）
    返回:
        与 items 等长的分配结果列表，sum(结果) 与 total_value 的差 < 0.005。
        total_cp <= 0 时无法按比例分配，返回空列表由调用方兜底。
    """
    if total_cp <= 0:
        return []
    # 先换成最小货币单位的整数，避免浮点误差累积
    total_units = int(round(max(total_value, 0.0) * scale))
    raw_units = [total_units * cp_amt / total_cp for _, cp_amt in items]
    units = [int(v) for v in raw_units]
    # 取整产生的差额，按小数部分从大到小补给最靠前的几份（最大余数法）
    remainder = total_units - sum(units)
    order = sorted(
        range(len(items)),
        key=lambda i: raw_units[i] - units[i],
        reverse=True,
    )
    for i in order[:remainder]:
        units[i] += 1
    return [u / scale for u in units]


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

    # 英文月份：Jan 3 2025 / 3-Jan-2025
    if re.match(r'[A-Za-z]+', s) or re.search(r'-[A-Za-z]+-', s):
        dt2 = pd.to_datetime(s, errors='coerce', format='mixed')
        if pd.notna(dt2):
            return dt2.strftime('%Y-%m-%d')

    # 纯数字：20250103
    m = re.match(r'^(\d{4})(\d{2})(\d{2})$', s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    return None


def validate_dates(df: pd.DataFrame, date_col: str, source_name: str,
                   raw_date_col_name: str) -> None:
    """日期解析失败率 >50% 时抛异常（硬失败，提示用户检查日期列配置）"""
    if df.empty or date_col not in df.columns:
        return
    total = len(df)
    failed = df[date_col].isna().sum()
    if total == 0:
        return
    fail_rate = failed / total
    if fail_rate > 0.5:
        samples = []
        for _, row in df[df[date_col].isna()].head(5).iterrows():
            v = row.get(raw_date_col_name)
            if v is not None and not (isinstance(v, float) and pd.isna(v)):
                samples.append(str(v))
        raise ValueError(
            f"{source_name}日期列 [{raw_date_col_name}] 中 {failed}/{total} 行"
            f"（{fail_rate*100:.0f}%）的日期无法识别"
            + (f"，样本: {samples}" if samples else "")
            + "。请检查日期列映射是否正确。"
        )


def read_data_file(file_path: str, **kwargs) -> pd.DataFrame:
    """自动识别 .xlsx/.xls/.csv（CSV 编码 fallback）"""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.csv':
        for enc in ['utf-8', 'gbk', 'gb18030', 'utf-8-sig']:
            try:
                return pd.read_csv(file_path, encoding=enc, **kwargs)
            except UnicodeDecodeError:
                continue
        raise ValueError(f"无法解码 CSV: {file_path}")
    # 只在这一小段 IO 期间抑制 Excel 相关噪音警告，避免影响进程内其他模块
    with _quiet_excel_warnings():
        return pd.read_excel(file_path, **kwargs)


def read_configured_file(file_path: str, sheet_name=None,
                         header_row: int = 0, **kwargs) -> pd.DataFrame:
    """按 UI 已选择的 Sheet/表头行读取，避免预览与运行读取不同数据。"""
    kwargs['header'] = int(header_row or 0)
    if os.path.splitext(file_path)[1].lower() != '.csv' and sheet_name not in (None, ''):
        kwargs['sheet_name'] = sheet_name
    return read_data_file(file_path, **kwargs)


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
    opposing_subject_col: str = ""  # 对方科目列（仅用于底稿展示）
    counterparty_col: str = ""   # 直接模式：银行存款行上的客商列
    partner_helper_col: str = "" # 拆分模式：对方科目行的辅助列（多列逗号分隔）
    bank_subjects: list[str] = field(default_factory=list)  # 银行存款科目代码前缀
    company_col: str = ""
    account_col: str = ""
    date_range: str = ""         # "2025-01-01,2025-06-30"
    entity_filter: str = ""      # "列名,值1|值2"
    sheet_name: str | int | None = None
    header_row: int = 0           # 0-based（与 pandas header 参数一致）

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
    company_col: str = ""
    account_col: str = ""
    sheet_name: str | int | None = None
    header_row: int = 0           # 0-based（与 pandas header 参数一致）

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
        text = text.replace("\n", "").replace("\t", "")
        return text.strip()


class SimilarityEngine:
    def compute(self, a: str, b: str) -> float:
        t1 = DataCleaner.clean_name(a)
        t2 = DataCleaner.clean_name(b)
        if not t1 or not t2:
            return 0.0
        # 子串包含要求至少 3 字符，避免短串（如"公司"）误匹配任意包含它的长串
        if (len(t1) >= 3 and t1 in t2) or (len(t2) >= 3 and t2 in t1):
            return 1.0
        if HAS_RAPIDFUZZ:
            return fuzz.token_sort_ratio(t1, t2) / 100.0
        return difflib.SequenceMatcher(None, t1, t2).ratio()


# ── 序时账处理（凭证级拆分：直接模式 + 拆分模式） ──

class GLProcessor:
    """序时账处理器

    直接模式：银行存款行上有独立交易对手列，逐行读取。
    拆分模式：客商在对方科目行的辅助核算列中，按凭证拆分提取。

    拆分核心原则（源自 skill）：
    1. 拆分的唯一目的是获取交易对手信息
    2. 金额以银行存款行自身为准，按对方科目比例分配
    3. 借贷方发生额绝不改变，不产生残差
    """
    MAX_SPLIT_LIMIT = 30

    def __init__(self, cfg: GLConfig):
        self.cfg = cfg
        self.cleaner = DataCleaner()
        self.warnings: list[str] = []

    def load(self) -> pd.DataFrame:
        if not self.cfg.file_path or not os.path.exists(self.cfg.file_path):
            return pd.DataFrame()
        try:
            df = read_configured_file(
                self.cfg.file_path,
                sheet_name=self.cfg.sheet_name,
                header_row=self.cfg.header_row,
                dtype=str,
                keep_default_na=False,
            )
            df = df.where(df != '', np.nan)
        except Exception as e:
            raise ValueError(f"序时账读取失败: {e}") from e
        if df.empty:
            return df
        df.columns = [str(c).strip().replace('\u3000', '').replace('\xa0', ' ')
                      for c in df.columns]

        df = self._apply_date_range(df)
        df = self._apply_entity_filter(df)
        self._validate_required_cols(df)

        # 公司/账户列（缺省用临时列，保证分组逻辑统一）。配置了列但不存在时
        # 硬失败；实际空值使用“序时账专属”占位，禁止与银行侧缺失值交叉匹配。
        if self.cfg.company_col and self.cfg.company_col not in df.columns:
            raise ValueError(f"序时账公司列 [{self.cfg.company_col}] 不存在")
        if self.cfg.account_col and self.cfg.account_col not in df.columns:
            raise ValueError(f"序时账账户列 [{self.cfg.account_col}] 不存在")
        comp_col = self.cfg.company_col or '__temp_comp__'
        if comp_col == '__temp_comp__':
            df[comp_col] = '默认公司'
        else:
            df[comp_col] = (df[comp_col].fillna('__序时账缺失公司__').astype(str).str.strip()
                            .replace('', '__序时账缺失公司__'))
        acc_col = self.cfg.account_col or '__temp_acc__'
        if acc_col == '__temp_acc__':
            df[acc_col] = '默认账户'
        else:
            df[acc_col] = (df[acc_col].fillna('__序时账缺失账户__').astype(str).str.strip()
                           .replace('', '__序时账缺失账户__'))

        # 银行科目过滤
        subj_col = self.cfg.subject_code_col or self.cfg.subject_name_col
        if not subj_col or subj_col not in df.columns:
            raise ValueError(
                f"序时账中找不到科目列 [{subj_col}]，实际列: {list(df.columns)[:15]}"
            )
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

        # 模式判定必须查看银行存款行上的实际值，而不能只看列是否存在。
        # 若直接列仅在对方科目行有值，则自动回退到拆分模式。
        partner_direct_col = self.cfg.counterparty_col
        direct_col_exists = bool(partner_direct_col and partner_direct_col in df.columns)
        direct_nonempty = 0
        if direct_col_exists:
            direct_values = target_rows[partner_direct_col].fillna('').astype(str).str.strip()
            direct_nonempty = int((direct_values != '').sum())
        helper_cols = [
            c.strip() for c in str(self.cfg.partner_helper_col).replace('，', ',').split(',')
            if c.strip()
        ]
        existing_helper_cols = [c for c in helper_cols if c in df.columns]
        missing_helper_cols = [c for c in helper_cols if c not in df.columns]
        if missing_helper_cols:
            self.warnings.append(f"客商辅助项列不存在，已忽略: {missing_helper_cols}")
        helper_configured = bool(existing_helper_cols)
        # use_direct 表示“直接列可用”；具体某张凭证是否走直接模式在
        # _process_voucher 内按该凭证所有银行行的填充情况决定。
        use_direct = direct_col_exists and direct_nonempty > 0
        if direct_col_exists and direct_nonempty == 0 and helper_configured:
            self.warnings.append(
                f"交易对手列 [{partner_direct_col}] 在银行存款行上无值，已自动改用客商辅助项拆分模式"
            )
        elif direct_col_exists and direct_nonempty < len(target_rows) and helper_configured:
            self.warnings.append(
                f"交易对手列 [{partner_direct_col}] 在银行存款行上仅填充 "
                f"{direct_nonempty}/{len(target_rows)}，将按凭证动态选择直接/拆分模式"
            )
        elif not use_direct and not helper_configured:
            self.warnings.append(
                "序时账未配置有效交易对手信息（银行存款行交易对手为空且无有效客商辅助项列），"
                "L1/L3/L4/L5/L7 层将失效，预计匹配率从 ~97% 降至 ~40%"
            )

        # 凭证分组：[公司, 日期, 凭证号]，空值填充防止 groupby 静默丢行
        group_keys = [k for k in [comp_col, self.cfg.date_col, self.cfg.voucher_col]
                      if k in df.columns]
        for k in group_keys:
            if df[k].isna().any():
                df[k] = df[k].fillna('__missing__')

        records: list[dict] = []
        for _, group in df.groupby(group_keys, sort=False):
            records.extend(
                self._process_voucher(group, comp_col, acc_col, use_direct,
                                      partner_direct_col)
            )
        df_res = pd.DataFrame(records)
        if df_res.empty:
            return df_res

        validate_dates(df_res, '__date__', '序时账', self.cfg.date_col)

        counts = df_res['__orig_idx__'].value_counts()
        df_res['__split_status__'] = df_res['__orig_idx__'].apply(
            lambda x: "已拆分" if counts.get(x, 0) > 1 else None
        )
        return df_res

    # ── 过滤与校验 ──

    def _apply_date_range(self, df: pd.DataFrame) -> pd.DataFrame:
        rng = (self.cfg.date_range or '').strip()
        if not rng:
            return df
        parts = [p.strip() for p in rng.split(',')]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"日期范围格式错误: [{rng}]，应为 2025-01-01,2025-06-30")
        date_col = self.cfg.date_col
        if not date_col or date_col not in df.columns:
            raise ValueError(f"日期范围过滤失败：日期列 [{date_col}] 不在序时账中")
        dates = pd.to_datetime(df[date_col], errors='coerce')
        end = pd.to_datetime(parts[1]).normalize() + pd.Timedelta(days=1)
        return df[(dates >= parts[0]) & (dates < end)].copy()

    def _apply_entity_filter(self, df: pd.DataFrame) -> pd.DataFrame:
        flt = (self.cfg.entity_filter or '').strip()
        if not flt:
            return df
        parts = [p.strip() for p in flt.split(',', 1)]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(f"主体过滤格式错误: [{flt}]，应为 列名,值1|值2")
        ent_col, ent_vals = parts
        if ent_col not in df.columns:
            raise ValueError(f"主体过滤失败：列 [{ent_col}] 不在序时账中")
        allowed = [v.strip() for v in ent_vals.split('|')]
        return df[df[ent_col].astype(str).str.strip().isin(allowed)].copy()

    def _validate_required_cols(self, df: pd.DataFrame) -> None:
        missing = []
        for key in ['date_col', 'voucher_col', 'subject_code_col',
                    'debit_col', 'credit_col']:
            col = getattr(self.cfg, key)
            if not col:
                missing.append(f"{key} 未配置")
            elif col not in df.columns:
                missing.append(f"{key}=[{col}] 在序时账列中不存在")
        if missing:
            raise ValueError(
                "序时账配置错误:\n- " + "\n- ".join(missing)
                + f"\n实际列: {list(df.columns)[:15]}"
            )

    # ── 凭证处理 ──

    def _process_voucher(self, group: pd.DataFrame, comp_col: str, acc_col: str,
                         use_direct: bool, partner_direct_col: str | None) -> list[dict]:
        """处理单张凭证，返回记录列表"""
        target_rows = group[group['__is_target__']]
        if target_rows.empty:
            return []

        summary_col = self.cfg.summary_col
        debit_col = self.cfg.debit_col
        credit_col = self.cfg.credit_col

        def make_record(orig_row, base_row, amount_override=None,
                        partner_override=None, debit_override=None,
                        credit_override=None) -> dict:
            rec = orig_row.to_dict()
            d_val = safe_float(orig_row.get(debit_col))
            c_val = safe_float(orig_row.get(credit_col))
            net = d_val - c_val
            if debit_override is not None or credit_override is not None:
                rec[debit_col] = debit_override or 0.0
                rec[credit_col] = credit_override or 0.0
                net = safe_float(rec[debit_col]) - safe_float(rec[credit_col])
            elif amount_override is not None:
                net = amount_override
                if net >= 0:
                    rec[debit_col] = abs(net)
                    rec[credit_col] = 0
                else:
                    rec[debit_col] = 0
                    rec[credit_col] = abs(net)
            rec['__link_comp__'] = base_row[comp_col]
            rec['__link_acc__'] = base_row[acc_col]
            rec['__date__'] = format_date(base_row.get(self.cfg.date_col))
            rec['__voucher__'] = str(base_row.get(self.cfg.voucher_col, ''))
            rec['__net_amount__'] = net
            rec['__debit__'] = safe_float(rec.get(debit_col))
            rec['__credit__'] = safe_float(rec.get(credit_col))
            rec['__matchable__'] = abs(net) >= 0.005
            rec['__orig_idx__'] = orig_row.name
            summ = rec.get(summary_col)
            rec['__summary__'] = str(summ) if summ is not None and pd.notna(summ) else ''
            rec['__partner_raw__'] = partner_override
            rec['__partner__'] = (self.cleaner.clean_name(partner_override)
                                  if partner_override is not None else "")
            return rec

        def is_empty_amount(row) -> bool:
            return (abs(safe_float(row.get(debit_col))) < 0.005
                    and abs(safe_float(row.get(credit_col))) < 0.005)

        valid_targets = [r for _, r in target_rows.iterrows()
                         if not is_empty_amount(r)]
        if not valid_targets:
            return []

        # 净额为零但毛额非零的银行科目行保留在底稿中，但不进入自动匹配。
        zero_net_targets = [
            r for r in valid_targets
            if abs(safe_float(r.get(debit_col)) - safe_float(r.get(credit_col))) < 0.005
        ]
        match_targets = [
            r for r in valid_targets
            if abs(safe_float(r.get(debit_col)) - safe_float(r.get(credit_col))) >= 0.005
        ]
        preserved = []
        for r in zero_net_targets:
            v = r.get(partner_direct_col) if partner_direct_col else None
            partner = (str(v).strip() if v is not None and pd.notna(v)
                       and str(v).strip() else None)
            preserved.append(make_record(r, r, partner_override=partner))
        if not match_targets:
            return preserved

        match_target_df = target_rows.loc[[r.name for r in match_targets]]

        def direct_partner(row):
            if not use_direct or not partner_direct_col:
                return None
            value = row.get(partner_direct_col)
            return (str(value).strip() if value is not None and pd.notna(value)
                    and str(value).strip() else None)

        direct_targets = [r for r in match_targets if direct_partner(r)]
        missing_targets = [r for r in match_targets if not direct_partner(r)]

        # 全部银行行有直接对手：直接模式。
        if direct_targets and not missing_targets:
            return preserved + [
                make_record(r, r, partner_override=direct_partner(r))
                for r in direct_targets
            ]

        partner_cols = [c.strip() for c in
                        str(self.cfg.partner_helper_col).replace('，', ',').split(',')
                        if c.strip()]
        counter_rows = group[~group['__is_target__']]

        # 同一凭证部分填充直接对手：已知值永远保留；只有当辅助项能明确
        # 剔除已知对手且剩余分录与缺失银行行独立平衡时，才安全拆分缺失部分。
        if direct_targets:
            results = preserved + [
                make_record(r, r, partner_override=direct_partner(r))
                for r in direct_targets
            ]
            if not missing_targets or not partner_cols or counter_rows.empty:
                return results + [make_record(r, r) for r in missing_targets]

            def helper_partner(row):
                for col in partner_cols:
                    value = row.get(col)
                    if value is not None and pd.notna(value) and str(value).strip():
                        return self.cleaner.clean_name(str(value).strip())
                return ''

            direct_names = [self.cleaner.clean_name(direct_partner(r))
                            for r in direct_targets]
            helper_names = counter_rows.apply(helper_partner, axis=1)
            covered = all(any(
                name and helper and (name in helper or helper in name)
                for helper in helper_names
            ) for name in direct_names)
            keep_mask = ~helper_names.apply(lambda helper: any(
                name and helper and (name in helper or helper in name)
                for name in direct_names
            ))
            remaining_counter = counter_rows[keep_mask]
            missing_df = target_rows.loc[[r.name for r in missing_targets]]
            missing_net = sum(safe_float(r.get(debit_col)) - safe_float(r.get(credit_col))
                              for r in missing_targets)
            counter_net = sum(safe_float(r.get(debit_col)) - safe_float(r.get(credit_col))
                              for _, r in remaining_counter.iterrows())
            safe_to_split = (covered and not remaining_counter.empty
                             and len(remaining_counter) <= self.MAX_SPLIT_LIMIT
                             and abs(missing_net + counter_net) < 0.005)
            if safe_to_split:
                sub_group = pd.concat([missing_df, remaining_counter], axis=0)
                results.extend(self._split_by_matching(
                    sub_group, missing_df, remaining_counter, debit_col, credit_col,
                    partner_cols, make_record))
            else:
                results.extend(make_record(r, r) for r in missing_targets)
            return results

        # 【纯拆分模式】全凭证一次性配对，避免对方科目行被多账户重复消费。
        total_bank = sum(
            safe_float(r.get(debit_col)) - safe_float(r.get(credit_col))
            for r in match_targets
        )
        if abs(total_bank) < 0.005:
            return preserved + [make_record(r, r) for r in match_targets]

        if counter_rows.empty or len(counter_rows) > self.MAX_SPLIT_LIMIT:
            return preserved + [make_record(r, r) for r in match_targets]

        split_records = self._split_by_matching(
            group, match_target_df, counter_rows, debit_col, credit_col,
            partner_cols, make_record
        )
        return preserved + split_records

    def _split_by_matching(self, group: pd.DataFrame, target_rows: pd.DataFrame,
                           counter_rows: pd.DataFrame, debit_col: str,
                           credit_col: str, partner_cols: list[str],
                           make_record) -> list[dict]:
        """拆分匹配：先 1:1 精确配对，再 N:1 子集和，剩余按比例分配"""
        # 提取对方科目行客商信息
        counter_info = []
        for _, c_row in counter_rows.iterrows():
            c_amt = (safe_float(c_row.get(debit_col))
                     - safe_float(c_row.get(credit_col)))
            if abs(c_amt) < 0.005:
                continue
            p_val = None
            for col in partner_cols:
                v = c_row.get(col)
                if v is not None and pd.notna(v) and str(v).strip():
                    p_val = str(v).strip()
                    break
            counter_info.append({'amt': c_amt, 'abs_amt': abs(c_amt),
                                 'partner': p_val})

        # 对方科目只有一个（或没有）不同客商 → 不拆分
        unique_partners = list(dict.fromkeys(
            c['partner'] for c in counter_info if c['partner']))
        if len(unique_partners) <= 1:
            partner_str = unique_partners[0] if unique_partners else None
            return [make_record(r, r, partner_override=partner_str)
                    for _, r in target_rows.iterrows()
                    if abs(safe_float(r.get(debit_col))
                           - safe_float(r.get(credit_col))) > 0.005]

        # 借贷两侧配对
        all_lines = []
        for _, r in group.iterrows():
            net = (safe_float(r.get(debit_col)) - safe_float(r.get(credit_col)))
            if abs(net) < 0.005:
                continue
            is_target = bool(r.get('__is_target__', False))
            p_val = None
            if not is_target:
                for col in partner_cols:
                    v = r.get(col)
                    if v is not None and pd.notna(v) and str(v).strip():
                        p_val = str(v).strip()
                        break
            all_lines.append({
                'row': r, 'idx': r.name,
                'net': net, 'abs_amt': abs(net),
                'direction': 'debit' if net > 0 else 'credit',
                'is_target': is_target, 'partner': p_val,
                'matched': False, 'paired': [],
            })

        debit_group = [line for line in all_lines if line['direction'] == 'debit']
        credit_group = [line for line in all_lines if line['direction'] == 'credit']
        if not debit_group or not credit_group:
            return [make_record(r, r) for _, r in target_rows.iterrows()
                    if abs(safe_float(r.get(debit_col))
                           - safe_float(r.get(credit_col))) > 0.005]

        # 1:1 精确
        for d in debit_group:
            if d['matched']:
                continue
            for c in credit_group:
                if c['matched']:
                    continue
                if abs(d['abs_amt'] - c['abs_amt']) < 0.005:
                    d['matched'] = c['matched'] = True
                    d['paired'].append(c)
                    c['paired'].append(d)
                    break

        # N:1 子集和（2~8 个候选）
        for d in debit_group:
            if d['matched']:
                continue
            cands = [c for c in credit_group if not c['matched']]
            if len(cands) < 2 or len(cands) > 8:
                continue
            found = self._find_subset_sum_lines(cands, d['abs_amt'])
            if found:
                d['matched'] = True
                for c in found:
                    c['matched'] = True
                    d['paired'].append(c)
                    c['paired'].append(d)
        for c in credit_group:
            if c['matched']:
                continue
            cands = [d for d in debit_group if not d['matched']]
            if len(cands) < 2 or len(cands) > 8:
                continue
            found = self._find_subset_sum_lines(cands, c['abs_amt'])
            if found:
                c['matched'] = True
                for d in found:
                    d['matched'] = True
                    c['paired'].append(d)
                    d['paired'].append(c)

        # 剩余未配对行：比例关联
        rem_d = [d for d in debit_group if not d['matched']]
        rem_c = [c for c in credit_group if not c['matched']]
        if rem_d and rem_c:
            for d in rem_d:
                for c in rem_c:
                    d['paired'].append(c)
                    c['paired'].append(d)
                d['matched'] = True
            for c in rem_c:
                c['matched'] = True

        # 从配对结果提取客商并决定拆分
        results = []
        for line in all_lines:
            if not line['is_target']:
                continue
            row = line['row']
            if abs(safe_float(row.get(debit_col))
                   - safe_float(row.get(credit_col))) < 0.005:
                continue
            counterparts = [cp for cp in line['paired'] if not cp['is_target']]
            if not counterparts:
                results.append(make_record(row, row))
                continue
            cp_partners = list(dict.fromkeys(
                cp['partner'] for cp in counterparts if cp['partner']))
            if len(cp_partners) <= 1:
                results.append(make_record(
                    row, row,
                    partner_override=cp_partners[0] if cp_partners else None))
                continue

            # 多客商 → 按客商分组比例拆分（最后一份吃尾差，保证无残差）
            partner_amounts: dict[str, float] = {}
            for cp in counterparts:
                p = cp['partner'] or '__no_partner__'
                partner_amounts[p] = partner_amounts.get(p, 0.0) + cp['abs_amt']
            total_cp = sum(partner_amounts.values())
            if total_cp < 0.005:
                results.append(make_record(row, row))
                continue
            items = list(partner_amounts.items())

            def decimal_places(value) -> int:
                try:
                    d = Decimal(str(value).replace(',', '').strip())
                    exp = d.as_tuple().exponent
                    # exponent 在 NaN/Inf 时是字母而非数字，必须先判断类型再取负
                    if d.is_finite() and isinstance(exp, int):
                        return max(0, -exp)
                    return 0
                except (InvalidOperation, ValueError):
                    return 0

            precision = min(6, max(
                2,
                decimal_places(row.get(debit_col)),
                decimal_places(row.get(credit_col)),
            ))
            scale = 10 ** precision

            # 借方、贷方分别分配：两侧毛额与净额均守恒。
            # 直接用模块级的最大余数法函数（可独立测试），不再用循环内闭包
            debit_parts = largest_remainder_allocate(
                safe_float(row.get(debit_col)), items, total_cp, scale)
            credit_parts = largest_remainder_allocate(
                safe_float(row.get(credit_col)), items, total_cp, scale)
            for i, (partner, _) in enumerate(items):
                if debit_parts[i] == 0 and credit_parts[i] == 0:
                    continue
                results.append(make_record(
                    row, row,
                    debit_override=debit_parts[i],
                    credit_override=credit_parts[i],
                    partner_override=None if partner == '__no_partner__' else partner))
        return results

    @staticmethod
    def _find_subset_sum_lines(candidates: list[dict], target: float):
        """在候选中查找 abs 金额之和等于 target 的子集"""
        for size in range(2, len(candidates) + 1):
            for subset in itertools.combinations(candidates, size):
                if abs(sum(s['abs_amt'] for s in subset) - target) < 0.005:
                    return list(subset)
        return None


# ── 银行流水处理 ──

class BankProcessor:
    def __init__(self, cfg: BankConfig):
        self.cfg = cfg
        self.cleaner = DataCleaner()
        self.warnings: list[str] = []

    def load(self) -> pd.DataFrame:
        if not self.cfg.file_path or not os.path.exists(self.cfg.file_path):
            return pd.DataFrame()
        try:
            df = read_configured_file(
                self.cfg.file_path,
                sheet_name=self.cfg.sheet_name,
                header_row=self.cfg.header_row,
                dtype=str,
                keep_default_na=False,
            )
            df = df.where(df != '', np.nan)
        except Exception as e:
            raise ValueError(f"银行流水读取失败: {e}") from e
        if df.empty:
            return df
        df.columns = [str(c).strip().replace('\u3000', '').replace('\xa0', ' ')
                      for c in df.columns]

        # 必填列校验
        missing = []
        for key in ['date_col', 'income_col', 'expense_col']:
            col = getattr(self.cfg, key)
            if not col:
                missing.append(f"{key} 未配置")
            elif col not in df.columns:
                missing.append(f"{key}=[{col}] 在银行流水列中不存在")
        if missing:
            raise ValueError(
                "银行流水配置错误:\n- " + "\n- ".join(missing)
                + f"\n实际列: {list(df.columns)[:15]}"
            )

        # 公司/账户列。配置列不存在时硬失败；实际空值用银行侧专属占位，
        # 使两侧缺失键不会被误认为同一主体/账户并参与自动匹配。
        if self.cfg.company_col and self.cfg.company_col not in df.columns:
            raise ValueError(f"银行流水公司列 [{self.cfg.company_col}] 不存在")
        if self.cfg.account_col and self.cfg.account_col not in df.columns:
            raise ValueError(f"银行流水账户列 [{self.cfg.account_col}] 不存在")
        comp_col = self.cfg.company_col
        acc_col = self.cfg.account_col
        if not comp_col:
            df['__temp_comp__'] = '默认公司'
            comp_col = '__temp_comp__'
        else:
            df[comp_col] = (df[comp_col].fillna('__银行流水缺失公司__').astype(str).str.strip()
                            .replace('', '__银行流水缺失公司__'))
        if not acc_col:
            df['__temp_acc__'] = '默认账户'
            acc_col = '__temp_acc__'
        else:
            df[acc_col] = (df[acc_col].fillna('__银行流水缺失账户__').astype(str).str.strip()
                           .replace('', '__银行流水缺失账户__'))

        # 交易对手提示
        partner_col = self.cfg.counterparty_col
        if not partner_col or partner_col not in df.columns:
            self.warnings.append(
                "银行流水未配置交易对手列，L1/L3/L4/L5/L7 层将失效，匹配率大幅下降"
            )
        else:
            nonempty = df[partner_col].dropna()
            nonempty = nonempty[nonempty.astype(str).str.strip() != '']
            fill_rate = len(nonempty) / len(df) if len(df) else 0
            if fill_rate < 0.5:
                self.warnings.append(
                    f"银行流水交易对手列 [{partner_col}] 非空率仅 {fill_rate*100:.1f}%，"
                    "大量空值会显著影响匹配准确率"
                )

        records = []
        for _, row in df.iterrows():
            inc = safe_float(row.get(self.cfg.income_col))
            exp = safe_float(row.get(self.cfg.expense_col))
            amt = inc - exp
            # 收支都为零才是空交易；收支相等但毛额非零的行保留在底稿，
            # 仅标记为不可自动匹配。
            if abs(inc) < 0.005 and abs(exp) < 0.005:
                continue
            rec = row.to_dict()
            rec['__link_comp__'] = row[comp_col]
            rec['__link_acc__'] = row[acc_col]
            rec['__bank_date__'] = format_date(row.get(self.cfg.date_col))
            rec['__bank_amount__'] = amt
            rec['__matchable__'] = abs(amt) >= 0.005
            rec['__bank_summary__'] = (
                str(row.get(self.cfg.summary_col, ''))
                if self.cfg.summary_col and pd.notna(row.get(self.cfg.summary_col))
                else ''
            )
            p = row.get(self.cfg.counterparty_col) if self.cfg.counterparty_col else None
            rec['__bank_partner__'] = (self.cleaner.clean_name(p)
                                       if p is not None else "")
            records.append(rec)

        result = pd.DataFrame(records)
        if not result.empty:
            validate_dates(result, '__bank_date__', '银行流水', self.cfg.date_col)
            result['__dt__'] = pd.to_datetime(result['__bank_date__'], errors='coerce')
            result['__month__'] = result['__dt__'].dt.to_period('M')
        return result


# ── 核对引擎（9 层递进匹配） ──

class ReconciliationEngine:
    """银行流水与序时账核对引擎

    按 [公司+账号] 分组执行 9 层匹配；每层只处理上层剩余的未匹配记录。
    L1 交易对手精准 / L2 摘要精准 / L3 同客商定向凑数 / L4 同客商汇总
    L5 模糊语义 / L6 同月金额独一 / L7 定向凑数多对单 / L8 全局暴力凑数
    L9 跨月边界
    """

    COMBO_LIMIT = 8000      # 组合搜索次数上限（防爆栈）
    CANDIDATE_LIMIT = 40    # L8 候选截断数

    def __init__(self, df_bank: pd.DataFrame, df_gl: pd.DataFrame,
                 gl_cfg: GLConfig | None = None, bank_cfg: BankConfig | None = None):
        self.full_bank = df_bank.copy()
        self.full_gl = df_gl.copy()
        self.sim = SimilarityEngine()
        self.gl_cfg = gl_cfg
        self.bank_cfg = bank_cfg
        self.warnings: list[str] = []
        self.match_counter = 0
        self.l_stats: dict[str, int] = {}
        self.group_stats: dict[tuple, dict[str, int]] = {}
        self.full_bank['matched_id'] = None
        self.full_bank['match_desc'] = None
        self.full_gl['matched_id'] = None
        self.full_gl['match_desc'] = None
        self._l7_total = 0
        self._l8_total = 0

        # 防御：确保两侧都有 __dt__/__month__（正常由 Processor 生成，
        # 直接传入 DataFrame 时补齐）
        if not self.full_bank.empty and '__dt__' not in self.full_bank.columns:
            self.full_bank['__dt__'] = pd.to_datetime(
                self.full_bank.get('__bank_date__',
                                   pd.Series([None] * len(self.full_bank))),
                errors='coerce',
            )
        if not self.full_bank.empty:
            self.full_bank['__month__'] = self.full_bank['__dt__'].dt.to_period('M')

        if not self.full_gl.empty:
            self.full_gl['__dt__'] = pd.to_datetime(
                self.full_gl.get('__date__', pd.Series([None] * len(self.full_gl))),
                errors='coerce',
            )
            self.full_gl['__month__'] = self.full_gl['__dt__'].dt.to_period('M')

    # ── 主流程 ──

    def run(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """执行核对，返回 (summary_df, detail_df)"""
        if self.full_bank.empty or self.full_gl.empty:
            return pd.DataFrame(), pd.DataFrame()

        # 公司/账户信息对称性检测：默认 vs 实际、集合不相交、部分覆盖均提示。
        def check_dimension(label: str, col: str, default_value: str,
                            missing_fragment: str) -> None:
            gl_values = set(self.full_gl[col].dropna().astype(str).unique())
            bank_values = set(self.full_bank[col].dropna().astype(str).unique())
            gl_missing = {v for v in gl_values if missing_fragment in v}
            bank_missing = {v for v in bank_values if missing_fragment in v}
            if gl_missing or bank_missing:
                self.warnings.append(
                    f"{label}列存在空值（序时账 {sorted(gl_missing) or '无'}；"
                    f"银行流水 {sorted(bank_missing) or '无'}），缺失组已隔离且不会互相匹配")
            gl_real = gl_values - {default_value} - gl_missing
            bank_real = bank_values - {default_value} - bank_missing
            gl_uses_real = bool(gl_real)
            bank_uses_real = bool(bank_real)
            if gl_uses_real != bank_uses_real or (gl_uses_real and gl_real != bank_real):
                only_gl = sorted(gl_real - bank_real)[:5]
                only_bank = sorted(bank_real - gl_real)[:5]
                self.warnings.append(
                    f"检测到{label}分组不对称：仅序时账 {only_gl or '无'}，"
                    f"仅银行流水 {only_bank or '无'}。分组键不一致的记录不会互相匹配"
                )

        check_dimension('公司', '__link_comp__', '默认公司', '缺失公司')
        check_dimension('账户', '__link_acc__', '默认账户', '缺失账户')

        # [公司+账号] 分组
        group_keys: set = set()
        if not self.full_bank.empty:
            group_keys.update(zip(self.full_bank['__link_comp__'],
                              self.full_bank['__link_acc__']))
        if not self.full_gl.empty:
            group_keys.update(zip(self.full_gl['__link_comp__'],
                              self.full_gl['__link_acc__']))
        groups = sorted(group_keys, key=lambda g: tuple(str(x) for x in g))

        for comp, acc in groups:
            b_idxs = self.full_bank[
                (self.full_bank['__link_comp__'] == comp)
                & (self.full_bank['__link_acc__'] == acc)
            ].index
            g_idxs = self.full_gl[
                (self.full_gl['__link_comp__'] == comp)
                & (self.full_gl['__link_acc__'] == acc)
            ].index
            if len(b_idxs) == 0 and len(g_idxs) == 0:
                continue
            stats_before = {f'L{i}': self.l_stats.get(f'L{i}', 0)
                            for i in range(1, 10)}
            self._match_group(b_idxs, g_idxs)
            self.group_stats[(comp, acc)] = {
                f'L{i}': self.l_stats.get(f'L{i}', 0) - stats_before[f'L{i}']
                for i in range(1, 10)
            }

        if self._l7_total > 0:
            self.l_stats['L7'] = self.l_stats.get('L7', 0) + self._l7_total
            self._l7_total = 0
        if self._l8_total > 0:
            self.l_stats['L8'] = self.l_stats.get('L8', 0) + self._l8_total
            self._l8_total = 0

        return self._summary(groups), self._detail()

    def _match_group(self, b_idxs, g_idxs) -> None:
        """对单个 [公司+账号] 组执行全部匹配层。零净额毛额行仅展示，不自动配对。"""
        b_idxs = [idx for idx in b_idxs if bool(
            self.full_bank.loc[idx, '__matchable__']
            if '__matchable__' in self.full_bank.columns
            else abs(self.full_bank.loc[idx, '__bank_amount__']) >= 0.005
        )]
        g_idxs = [idx for idx in g_idxs if bool(
            self.full_gl.loc[idx, '__matchable__']
            if '__matchable__' in self.full_gl.columns
            else abs(self.full_gl.loc[idx, '__net_amount__']) >= 0.005
        )]
        if not b_idxs or not g_idxs:
            return
        self._l1_partner_exact(b_idxs, g_idxs)
        self._l2_summary_exact(b_idxs, g_idxs)
        self._l3_smart_split(b_idxs, g_idxs)
        self._l4_partner_aggregation(b_idxs, g_idxs)
        self._l5_fuzzy_semantic(b_idxs, g_idxs)
        self._l6_same_month_amount(b_idxs, g_idxs)
        self._l7_partner_aggregation_to_single(b_idxs, g_idxs)
        self._l7_nm_aggregation(b_idxs, g_idxs)
        if self._l7_total > 0:
            self.l_stats['L7'] = self.l_stats.get('L7', 0) + self._l7_total
            self._l7_total = 0
        self._l8_global_brute_force(b_idxs, g_idxs)
        self._l8_reverse_brute_force(b_idxs, g_idxs)
        if self._l8_total > 0:
            self.l_stats['L8'] = self.l_stats.get('L8', 0) + self._l8_total
            self._l8_total = 0
        self._l9_cross_month_boundary(b_idxs, g_idxs)

    def _mark(self, b_ids: list, g_ids: list, desc: str) -> bool:
        """原子标记匹配；任何行已被消费时拒绝覆盖，保护一行一匹配不变量。"""
        b_ids = list(b_ids)
        g_ids = list(g_ids)
        if not b_ids or not g_ids:
            return False
        if not all(idx in self.full_bank.index for idx in b_ids) or \
           not all(idx in self.full_gl.index for idx in g_ids):
            return False
        if self.full_bank.loc[b_ids, 'matched_id'].notna().any() or \
           self.full_gl.loc[g_ids, 'matched_id'].notna().any():
            return False
        self.match_counter += 1
        mid = f"M{self.match_counter:05d}"
        self.full_bank.loc[b_ids, 'matched_id'] = mid
        self.full_bank.loc[b_ids, 'match_desc'] = desc
        self.full_gl.loc[g_ids, 'matched_id'] = mid
        self.full_gl.loc[g_ids, 'match_desc'] = desc
        return True

    def _execute_time_match(self, b_idxs, g_idxs, type_name: str) -> bool:
        """带时间约束标注的匹配（同日/3日内/同月）"""
        dates = pd.concat([
            self.full_gl.loc[g_idxs, '__dt__'],
            self.full_bank.loc[b_idxs, '__dt__'],
        ])
        min_dt, max_dt = dates.min(), dates.max()
        diff = (max_dt - min_dt).days if pd.notna(min_dt) else 99
        sub = f"{type_name}(同月)"
        if diff == 0:
            sub = f"{type_name}(同日)"
        elif diff <= 3:
            sub = f"{type_name}(3日内)"
        return self._mark(b_idxs, g_idxs, sub)

    # ── L1: 交易对手精准匹配 ──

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
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                continue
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
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']) or \
               pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                continue
            if self._mark([b_idx], [g_idx], "L1:交易对手-精准"):
                used_g.add(g_idx)
                used_b.add(b_idx)
                cnt += 1
        if cnt:
            self.l_stats['L1'] = self.l_stats.get('L1', 0) + cnt

    # ── L2: 摘要精准匹配 ──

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
        used_b: set = set()
        for g_idx, g_row in g_valid.iterrows():
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                continue
            summary = g_row['__summary__']
            amt = g_row['__net_amount__']
            mon = g_row['__month__']
            for b_idx, b_row in self.full_bank.loc[b_idxs].iterrows():
                if b_idx in used_b or pd.notna(b_row['matched_id']):
                    continue
                if b_row['__month__'] != mon:
                    continue
                if abs(b_row['__bank_amount__'] - amt) >= 0.005:
                    continue
                b_partner = b_row['__bank_partner__']
                if b_partner and len(b_partner) > 1 and b_partner in summary:
                    if self._mark([b_idx], [g_idx], "L2:摘要-精准"):
                        used_b.add(b_idx)
                        cnt += 1
                    break
        if cnt:
            self.l_stats['L2'] = self.l_stats.get('L2', 0) + cnt

    # ── L3: 同客商定向凑数（双向） ──

    def _l3_smart_split(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return
        curr_g = curr_g[curr_g['__partner__'].fillna('') != '']
        if curr_g.empty:
            return

        cnt = 0
        used_b: set = set()
        used_g: set = set()

        def is_same_entity(b_row, partner, g_summ) -> bool:
            b_name = b_row['__bank_partner__']
            if not b_name:
                return False
            if partner in b_name or b_name in partner:
                return True
            if g_summ and b_name in str(g_summ):
                return True
            return False

        # 方向1：GL 单笔 → 银行多笔凑数
        for m, g_grp_month in curr_g.groupby('__month__'):
            b_grp_month = curr_b[curr_b['__month__'] == m]
            if b_grp_month.empty:
                continue
            for g_idx, g_row in g_grp_month.iterrows():
                if g_idx in used_g or pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                    continue
                partner = g_row['__partner__']
                target = g_row['__net_amount__']
                g_summ = g_row['__summary__']
                cands = b_grp_month[
                    (~b_grp_month.index.isin(used_b))
                    & b_grp_month.apply(lambda r, p=partner, s=g_summ: is_same_entity(r, p, s),
                                        axis=1)
                ]
                if cands.empty:
                    continue
                subset = self._find_subset_match(cands, target, '__bank_amount__')
                if subset is not None and self._execute_time_match(
                        subset.index.tolist(), [g_idx], "L3:同客商-定向凑数"):
                    used_b.update(subset.index)
                    used_g.add(g_idx)
                    cnt += 1
            # 方向2：银行单笔 → GL 多笔凑数
            b_rem = b_grp_month[~b_grp_month.index.isin(used_b)]
            g_rem = g_grp_month[~g_grp_month.index.isin(used_g)]
            if b_rem.empty or g_rem.empty:
                continue
            for b_idx, b_row in b_rem.iterrows():
                b_p = b_row['__bank_partner__']
                if not b_p:
                    continue
                target = b_row['__bank_amount__']
                partner_series = g_rem['__partner__'].fillna('')
                cands = g_rem[
                    partner_series.str.contains(b_p, regex=False)
                    & (~g_rem.index.isin(used_g))
                ]
                if cands.empty:
                    continue
                subset = self._find_subset_match(cands, target, '__net_amount__')
                if subset is not None and self._execute_time_match(
                        [b_idx], subset.index.tolist(), "L3:同客商-定向凑数"):
                    used_b.add(b_idx)
                    used_g.update(subset.index)
                    cnt += 1
        if cnt:
            self.l_stats['L3'] = self.l_stats.get('L3', 0) + cnt

    def _find_subset_match(self, df: pd.DataFrame, target: float, col_name: str):
        """子集金额匹配：全量 → 同日 → 小规模组合（3日跨度内）"""
        if abs(df[col_name].sum() - target) < 0.005:
            return df
        for _, grp in df.groupby('__dt__'):
            if abs(grp[col_name].sum() - target) < 0.005:
                return grp
        if len(df) < 12:
            idxs = df.index.tolist()
            cnt = 0
            for r in range(2, min(len(df), 6) + 1):
                for combo in itertools.combinations(idxs, r):
                    cnt += 1
                    if cnt > self.COMBO_LIMIT:
                        return None
                    sub = df.loc[list(combo)]
                    if abs(sub[col_name].sum() - target) < 0.005:
                        dates = sub['__dt__']
                        if (dates.max() - dates.min()).days <= 3:
                            return sub
                if cnt > self.COMBO_LIMIT:
                    break
        return None

    # ── L4: 同客商多对多汇总 ──

    def _l4_partner_aggregation(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return
        curr_g = curr_g[curr_g['__partner__'].fillna('') != '']
        if curr_g.empty:
            return

        cnt = 0
        used_b: set = set()

        def is_same_entity(b_row, partner, g_summs) -> bool:
            b_name = b_row['__bank_partner__']
            if not b_name:
                return False
            if partner in b_name or b_name in partner:
                return True
            for s in g_summs:
                if s and b_name in str(s):
                    return True
            return False

        # 轮1：同日同客商汇总
        for d in sorted(curr_g['__dt__'].dropna().unique()):
            g_day = curr_g[curr_g['__dt__'] == d]
            b_day = curr_b[curr_b['__dt__'] == d]
            if g_day.empty or b_day.empty:
                continue
            for partner in g_day['__partner__'].unique():
                g_sub = g_day[g_day['__partner__'] == partner]
                if g_sub.empty or pd.notna(
                        self.full_gl.loc[g_sub.index[0], 'matched_id']):
                    continue
                g_summs = g_sub['__summary__'].tolist()
                b_cands = b_day[
                    (~b_day.index.isin(used_b))
                    & b_day.apply(lambda r, p=partner, s=g_summs: is_same_entity(r, p, s),
                                  axis=1)
                ]
                if b_cands.empty:
                    continue
                if abs(g_sub['__net_amount__'].sum()
                       - b_cands['__bank_amount__'].sum()) < 0.005:
                    if self._execute_time_match(
                            b_cands.index.tolist(), g_sub.index.tolist(),
                            "L4:同客商-汇总"):
                        used_b.update(b_cands.index)
                        cnt += 1

        # 轮2：同月同客商汇总
        curr_b2 = self.full_bank.loc[b_idxs]
        curr_b2 = curr_b2[curr_b2['matched_id'].isnull()]
        curr_g2 = self.full_gl.loc[g_idxs]
        curr_g2 = curr_g2[curr_g2['matched_id'].isnull()]
        curr_g2 = curr_g2[curr_g2['__partner__'].fillna('') != '']
        for m, g_grp_month in curr_g2.groupby('__month__'):
            b_grp_month = curr_b2[curr_b2['__month__'] == m]
            if b_grp_month.empty:
                continue
            for partner in g_grp_month['__partner__'].unique():
                g_sub = g_grp_month[g_grp_month['__partner__'] == partner]
                if g_sub.empty or pd.notna(
                        self.full_gl.loc[g_sub.index[0], 'matched_id']):
                    continue
                g_summs = g_sub['__summary__'].tolist()
                b_cands = b_grp_month[
                    (~b_grp_month.index.isin(used_b))
                    & b_grp_month.apply(lambda r, p=partner, s=g_summs: is_same_entity(r, p, s),
                                        axis=1)
                ]
                if b_cands.empty:
                    continue
                if abs(g_sub['__net_amount__'].sum()
                       - b_cands['__bank_amount__'].sum()) < 0.005:
                    if self._execute_time_match(
                            b_cands.index.tolist(), g_sub.index.tolist(),
                            "L4:同客商-汇总"):
                        used_b.update(b_cands.index)
                        cnt += 1
        if cnt:
            self.l_stats['L4'] = self.l_stats.get('L4', 0) + cnt

    # ── L5: 模糊语义匹配 ──

    def _l5_fuzzy_semantic(self, b_idxs, g_idxs) -> None:
        curr_b_all = self.full_bank.loc[b_idxs]
        curr_g_all = self.full_gl.loc[g_idxs]
        for m, grp_b in curr_b_all.groupby('__month__'):
            grp_g = curr_g_all[curr_g_all['__month__'] == m]
            if grp_g.empty:
                continue
            unmatched_b = grp_b[grp_b['matched_id'].isnull()]
            unmatched_g = grp_g[grp_g['matched_id'].isnull()]
            if unmatched_b.empty or unmatched_g.empty:
                continue
            self._run_fuzzy_core(unmatched_b, unmatched_g)

    def _run_fuzzy_core(self, curr_b, curr_g) -> None:
        g_has_p = curr_g[
            curr_g['__partner__'].notna() & (curr_g['__partner__'] != '')]
        if not g_has_p.empty:
            self._fuzzy_matrix_match(curr_b, g_has_p, "交易对手-模糊")
        curr_g_rem = curr_g[curr_g['matched_id'].isnull()]
        if not curr_g_rem.empty:
            self._fuzzy_matrix_match(curr_b, curr_g_rem, "摘要-模糊",
                                     use_summary=True)

    def _fuzzy_matrix_match(self, df_b, df_g, label_prefix: str,
                            use_summary: bool = False) -> None:
        df_b = df_b[df_b['matched_id'].isnull()]
        df_g = df_g[df_g['matched_id'].isnull()]
        if df_b.empty or df_g.empty:
            return

        all_pairs = []
        for g_idx, g_row in df_g.iterrows():
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                continue
            g_text = (g_row['__summary__'] if use_summary
                      else g_row['__partner__'])
            g_amt = g_row['__net_amount__']
            cands = df_b[abs(df_b['__bank_amount__'] - g_amt) < 0.005]
            if cands.empty:
                continue
            for b_idx, b_row in cands.iterrows():
                if pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                    continue
                b_text = b_row['__bank_partner__']
                score = self.sim.compute(g_text, b_text)
                if score > 0.65:
                    all_pairs.append((g_idx, b_idx, score))

        if not all_pairs:
            return
        all_pairs.sort(key=lambda x: (-x[2], x[0], x[1]))
        used_g, used_b = set(), set()
        for g_idx, b_idx, score in all_pairs:
            if g_idx in used_g or b_idx in used_b:
                continue
            if pd.notna(self.full_gl.loc[g_idx, 'matched_id']) or \
               pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                continue
            if score > 0.92:
                level = "高"
            elif score > 0.80:
                level = "中"
            else:
                level = "低"
            if self._mark([b_idx], [g_idx], f"L5:{label_prefix}({level})"):
                self.l_stats['L5'] = self.l_stats.get('L5', 0) + 1
                used_g.add(g_idx)
                used_b.add(b_idx)

    # ── L6: 同月金额独一匹配 ──

    def _l6_same_month_amount(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return

        cnt = 0
        for m, grp_b in curr_b.groupby('__month__'):
            grp_g = curr_g[curr_g['__month__'] == m]
            if grp_g.empty:
                continue
            for b_idx, b_row in grp_b.iterrows():
                if pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                    continue
                target = b_row['__bank_amount__']
                # “独一”要求金额在两侧当前未匹配记录中都只有一个候选；
                # 重复金额留给后续低置信度层处理，避免按行顺序任意配对。
                same_b = [
                    idx for idx in grp_b.index
                    if pd.isna(self.full_bank.loc[idx, 'matched_id'])
                    and abs(self.full_bank.loc[idx, '__bank_amount__'] - target) < 0.005
                ]
                same_g = [
                    idx for idx in grp_g.index
                    if pd.isna(self.full_gl.loc[idx, 'matched_id'])
                    and abs(self.full_gl.loc[idx, '__net_amount__'] - target) < 0.005
                ]
                if len(same_b) == 1 and len(same_g) == 1 and \
                   self._mark([b_idx], [same_g[0]], "L6:同月金额-独一"):
                    cnt += 1
        if cnt:
            self.l_stats['L6'] = self.l_stats.get('L6', 0) + cnt

    # ── L7: 同月金额定向凑数（多对单） ──

    def _l7_partner_aggregation_to_single(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return
        curr_b_p = curr_b[
            curr_b['__bank_partner__'].notna() & (curr_b['__bank_partner__'] != '')]
        if curr_b_p.empty:
            return

        cnt = 0
        used_b: set = set()
        used_g: set = set()

        for m, grp_b_month in curr_b_p.groupby('__month__'):
            grp_g_month = curr_g[curr_g['__month__'] == m]
            if grp_g_month.empty:
                continue
            for partner in grp_b_month['__bank_partner__'].unique():
                flows = grp_b_month[
                    (grp_b_month['__bank_partner__'] == partner)
                    & (~grp_b_month.index.isin(used_b))
                ]
                if flows.empty:
                    continue

                def find_single(total: float, _grp=grp_g_month):
                    # 用默认参数绑定 grp_g_month，避免闭包延迟引用到下一轮的循环变量
                    cands = _grp[
                        (~_grp.index.isin(used_g))
                        & (abs(_grp['__net_amount__'] - total) < 0.005)
                    ]
                    return cands.index[0] if not cands.empty else None

                # 策略1：同日汇总
                for _, day_flows in flows.groupby('__dt__'):
                    if day_flows.index.isin(used_b).any():
                        continue
                    g_idx = find_single(day_flows['__bank_amount__'].sum())
                    if g_idx is not None and self._mark(
                            day_flows.index.tolist(), [g_idx],
                            "L7:同月金额-定向凑数(同日)"):
                        used_b.update(day_flows.index)
                        used_g.add(g_idx)
                        cnt += 1

                # 策略2：3 日窗口汇总
                remaining = flows[~flows.index.isin(used_b)]
                if not remaining.empty:
                    for start_date in sorted(remaining['__dt__'].dropna().unique()):
                        end_date = start_date + pd.Timedelta(days=2)
                        window = remaining[
                            (remaining['__dt__'] >= start_date)
                            & (remaining['__dt__'] <= end_date)
                            & (~remaining.index.isin(used_b))
                        ]
                        if len(window) < 2:
                            continue
                        g_idx = find_single(window['__bank_amount__'].sum())
                        if g_idx is not None and self._mark(
                                window.index.tolist(), [g_idx],
                                "L7:同月金额-定向凑数(3日内)"):
                            used_b.update(window.index)
                            used_g.add(g_idx)
                            cnt += 1

                # 策略3：整月汇总
                remaining = flows[~flows.index.isin(used_b)]
                if len(remaining) >= 2:
                    g_idx = find_single(remaining['__bank_amount__'].sum())
                    if g_idx is not None and self._mark(
                            remaining.index.tolist(), [g_idx],
                            "L7:同月金额-定向凑数(同月)"):
                        used_b.update(remaining.index)
                        used_g.add(g_idx)
                        cnt += 1
        self._l7_total += cnt

    # ── L7b: N:M 汇总匹配 ──

    def _l7_nm_aggregation(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return
        curr_b_p = curr_b[
            curr_b['__bank_partner__'].notna() & (curr_b['__bank_partner__'] != '')]
        if curr_b_p.empty:
            return

        cnt = 0
        used_b: set = set()
        used_g: set = set()

        def find_g_combo(b_subset, g_available):
            b_total = b_subset['__bank_amount__'].sum()
            g_pool = g_available.to_dict('records')
            g_idxs_list = g_available.index.tolist()
            if not g_idxs_list or len(g_idxs_list) > 20:
                return None
            cnt_inner = 0
            for r in range(1, min(len(g_idxs_list) + 1, 8)):
                for combo in itertools.combinations(range(len(g_pool)), r):
                    cnt_inner += 1
                    if cnt_inner > self.COMBO_LIMIT:
                        return None
                    if abs(sum(g_pool[i]['__net_amount__'] for i in combo)
                           - b_total) < 0.005:
                        return [g_idxs_list[i] for i in combo]
            return None

        for m, grp_b_month in curr_b_p.groupby('__month__'):
            grp_g_month = curr_g[curr_g['__month__'] == m]
            if grp_g_month.empty:
                continue
            for partner in grp_b_month['__bank_partner__'].unique():
                flows = grp_b_month[
                    (grp_b_month['__bank_partner__'] == partner)
                    & (~grp_b_month.index.isin(used_b))
                ]
                if len(flows) < 2:
                    continue
                g_available = grp_g_month[~grp_g_month.index.isin(used_g)]
                if g_available.empty:
                    continue

                for _, day_flows in flows.groupby('__dt__'):
                    if day_flows.index.isin(used_b).any() or len(day_flows) < 2:
                        continue
                    matched_g = find_g_combo(
                        day_flows,
                        g_available[~g_available.index.isin(used_g)])
                    if matched_g is not None and self._execute_time_match(
                            day_flows.index.tolist(), matched_g,
                            "L7:同月金额-定向凑数"):
                        used_b.update(day_flows.index)
                        used_g.update(matched_g)
                        cnt += 1

                remaining = flows[~flows.index.isin(used_b)]
                if len(remaining) >= 2:
                    for start_date in sorted(remaining['__dt__'].dropna().unique()):
                        end_date = start_date + pd.Timedelta(days=2)
                        window = remaining[
                            (remaining['__dt__'] >= start_date)
                            & (remaining['__dt__'] <= end_date)
                            & (~remaining.index.isin(used_b))
                        ]
                        if len(window) < 2:
                            continue
                        matched_g = find_g_combo(
                            window, grp_g_month[~grp_g_month.index.isin(used_g)])
                        if matched_g is not None and self._execute_time_match(
                                window.index.tolist(), matched_g,
                                "L7:同月金额-定向凑数"):
                            used_b.update(window.index)
                            used_g.update(matched_g)
                            cnt += 1

                remaining = flows[~flows.index.isin(used_b)]
                if len(remaining) >= 2:
                    matched_g = find_g_combo(
                        remaining, grp_g_month[~grp_g_month.index.isin(used_g)])
                    if matched_g is not None and self._execute_time_match(
                            remaining.index.tolist(), matched_g,
                            "L7:同月金额-定向凑数"):
                        used_b.update(remaining.index)
                        used_g.update(matched_g)
                        cnt += 1
        self._l7_total += cnt

    # ── L8: 全局暴力凑数（双向） ──

    def _l8_global_brute_force(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return

        cnt = 0
        for m, grp_b in curr_b.groupby('__month__'):
            grp_g = curr_g[curr_g['__month__'] == m]
            if grp_g.empty:
                continue
            g_pool = grp_g.to_dict('records')
            g_pool_idxs = grp_g.index.tolist()
            for b_idx, b_row in grp_b.iterrows():
                if pd.notna(self.full_bank.loc[b_idx, 'matched_id']):
                    continue
                target = b_row['__bank_amount__']
                candidates = []
                for i, g in enumerate(g_pool):
                    if pd.notna(self.full_gl.loc[g_pool_idxs[i], 'matched_id']):
                        continue
                    g_dt = g.get('__dt__')
                    diff = (abs((g_dt - b_row['__dt__']).days)
                            if pd.notna(g_dt) and pd.notna(b_row['__dt__']) else 999)
                    candidates.append((diff, i))
                candidates.sort(key=lambda x: x[0])
                # 用新变量存候选下标，避免把 list[tuple] 直接覆盖成 list[int]
                candidate_ids = [i for _, i in candidates[:self.CANDIDATE_LIMIT]]
                found = False
                cnt_inner = 0
                for r in range(1, 6):
                    if found:
                        break
                    for combo in itertools.combinations(candidate_ids, r):
                        cnt_inner += 1
                        if cnt_inner > self.COMBO_LIMIT:
                            break
                        if abs(sum(g_pool[i]['__net_amount__'] for i in combo)
                               - target) < 0.005:
                            real_g_idxs = [g_pool_idxs[i] for i in combo]
                            if self._execute_time_match(
                                    [b_idx], real_g_idxs, "L8:同月金额-凑数"):
                                found = True
                                cnt += 1
                                break
                    if cnt_inner > self.COMBO_LIMIT:
                        break
        self._l8_total += cnt

    def _l8_reverse_brute_force(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return

        cnt = 0
        for m, grp_g in curr_g.groupby('__month__'):
            grp_b = curr_b[curr_b['__month__'] == m]
            if grp_b.empty:
                continue
            b_pool = grp_b.to_dict('records')
            b_pool_idxs = grp_b.index.tolist()
            for g_idx, g_row in grp_g.iterrows():
                if pd.notna(self.full_gl.loc[g_idx, 'matched_id']):
                    continue
                target = g_row['__net_amount__']
                candidates = []
                for i, b in enumerate(b_pool):
                    if pd.notna(self.full_bank.loc[b_pool_idxs[i], 'matched_id']):
                        continue
                    b_dt = b.get('__dt__')
                    diff = (abs((b_dt - g_row['__dt__']).days)
                            if pd.notna(b_dt) and pd.notna(g_row['__dt__']) else 999)
                    candidates.append((diff, i))
                candidates.sort(key=lambda x: x[0])
                # 用新变量存候选下标，避免把 list[tuple] 直接覆盖成 list[int]
                candidate_ids = [i for _, i in candidates[:self.CANDIDATE_LIMIT]]
                found = False
                cnt_inner = 0
                for r in range(2, 6):
                    if found:
                        break
                    for combo in itertools.combinations(candidate_ids, r):
                        cnt_inner += 1
                        if cnt_inner > self.COMBO_LIMIT:
                            break
                        if abs(sum(b_pool[i]['__bank_amount__'] for i in combo)
                               - target) < 0.005:
                            real_b_idxs = [b_pool_idxs[i] for i in combo]
                            if self._execute_time_match(
                                    real_b_idxs, [g_idx], "L8:同月金额-凑数"):
                                found = True
                                cnt += 1
                                break
                    if cnt_inner > self.COMBO_LIMIT:
                        break
        self._l8_total += cnt

    # ── L9: 跨月边界匹配 ──

    def _l9_cross_month_boundary(self, b_idxs, g_idxs) -> None:
        curr_b = self.full_bank.loc[b_idxs]
        curr_b = curr_b[curr_b['matched_id'].isnull()]
        curr_g = self.full_gl.loc[g_idxs]
        curr_g = curr_g[curr_g['matched_id'].isnull()]
        if curr_b.empty or curr_g.empty:
            return

        # 只允许“本月月初 ↔ 上月月末”，避免 2月1日误配 1月1日。
        b_early = curr_b[curr_b['__dt__'].dt.day <= 3].index
        b_late = curr_b[curr_b['__dt__'].dt.day >= 28].index
        g_early = curr_g[curr_g['__dt__'].dt.day <= 3].index
        g_late = curr_g[curr_g['__dt__'].dt.day >= 28].index
        if (len(b_early) == 0 or len(g_late) == 0) and \
           (len(g_early) == 0 or len(b_late) == 0):
            return

        counter_before = self.match_counter
        stats_before = self.l_stats.copy()
        l7_before, l8_before = self._l7_total, self._l8_total

        # 轮1：银行流水月初 → 上月，候选仅为序时账上月月末
        if len(b_early) > 0 and len(g_late) > 0:
            b_orig = self.full_bank.loc[b_early, '__month__'].copy()
            try:
                for idx in b_early:
                    dt = self.full_bank.loc[idx, '__dt__']
                    if pd.notna(dt):
                        self.full_bank.loc[idx, '__month__'] = \
                            (dt - pd.DateOffset(months=1)).to_period('M')
                self._run_l1_l8(b_early, g_late)
            finally:
                self.full_bank.loc[b_orig.index, '__month__'] = b_orig

        # 轮2：序时账月初 → 上月，候选仅为银行流水上月月末
        if len(g_early) > 0 and len(b_late) > 0:
            g_orig = self.full_gl.loc[g_early, '__month__'].copy()
            try:
                for idx in g_early:
                    dt = self.full_gl.loc[idx, '__dt__']
                    if pd.notna(dt):
                        self.full_gl.loc[idx, '__month__'] = \
                            (dt - pd.DateOffset(months=1)).to_period('M')
                self._run_l1_l8(b_late, g_early)
            finally:
                self.full_gl.loc[g_orig.index, '__month__'] = g_orig

        # 跨月复用了 L1-L8 的算法，但统计只计入 L9，避免一组重复显示在两层。
        self.l_stats = stats_before
        self._l7_total, self._l8_total = l7_before, l8_before

        new_cnt = self.match_counter - counter_before
        if new_cnt > 0:
            for i in range(counter_before + 1, self.match_counter + 1):
                mid = f"M{i:05d}"
                b_mask = self.full_bank['matched_id'] == mid
                if b_mask.any():
                    old = self.full_bank.loc[b_mask, 'match_desc'].iloc[0]
                    self.full_bank.loc[b_mask, 'match_desc'] = f"L9:跨月-{old}"
                g_mask = self.full_gl['matched_id'] == mid
                if g_mask.any():
                    old = self.full_gl.loc[g_mask, 'match_desc'].iloc[0]
                    self.full_gl.loc[g_mask, 'match_desc'] = f"L9:跨月-{old}"
            self.l_stats['L9'] = self.l_stats.get('L9', 0) + new_cnt

    def _run_l1_l8(self, b_idxs, g_idxs) -> None:
        """L9 复用 L1-L8"""
        self._l1_partner_exact(b_idxs, g_idxs)
        self._l2_summary_exact(b_idxs, g_idxs)
        self._l3_smart_split(b_idxs, g_idxs)
        self._l4_partner_aggregation(b_idxs, g_idxs)
        self._l5_fuzzy_semantic(b_idxs, g_idxs)
        self._l6_same_month_amount(b_idxs, g_idxs)
        self._l7_partner_aggregation_to_single(b_idxs, g_idxs)
        self._l7_nm_aggregation(b_idxs, g_idxs)
        self._l8_global_brute_force(b_idxs, g_idxs)
        self._l8_reverse_brute_force(b_idxs, g_idxs)

    # ── 交易对手核对状态 ──

    def get_partner_check_status(self, match_type, b_partner, g_partner) -> str:
        if not match_type or match_type == '未匹配':
            return "未匹配"
        b_p = str(b_partner).strip() if b_partner is not None else ''
        g_p = str(g_partner).strip() if g_partner is not None else ''
        if b_p and g_p:
            if b_p == g_p or b_p in g_p or g_p in b_p:
                return "一致"
            return "一致" if self.sim.compute(b_p, g_p) > 0.65 else "不一致"
        level = str(match_type).split(':')[0]
        if level in ['L1', 'L3', 'L4', 'L5']:
            return "一致"
        if not b_p and not g_p:
            return "无交易对手"
        return "无交易对手"

    # ── 汇总输出 ──

    def _summary(self, groups) -> pd.DataFrame:
        rows = []
        inc_col = self.bank_cfg.income_col if self.bank_cfg else ''
        exp_col = self.bank_cfg.expense_col if self.bank_cfg else ''
        deb_col = self.gl_cfg.debit_col if self.gl_cfg else ''
        cre_col = self.gl_cfg.credit_col if self.gl_cfg else ''

        for comp, acc in groups:
            grp_b = self.full_bank[
                (self.full_bank['__link_comp__'] == comp)
                & (self.full_bank['__link_acc__'] == acc)
            ]
            grp_g = self.full_gl[
                (self.full_gl['__link_comp__'] == comp)
                & (self.full_gl['__link_acc__'] == acc)
            ]
            if grp_b.empty and grp_g.empty:
                continue

            b_inc = (grp_b[inc_col].apply(safe_float).sum()
                     if inc_col and inc_col in grp_b.columns else 0)
            b_exp = (grp_b[exp_col].apply(safe_float).sum()
                     if exp_col and exp_col in grp_b.columns else 0)
            g_deb = (grp_g[deb_col].apply(safe_float).sum()
                     if deb_col and deb_col in grp_g.columns else 0)
            g_cre = (grp_g[cre_col].apply(safe_float).sum()
                     if cre_col and cre_col in grp_g.columns else 0)

            b_matched = grp_b[grp_b['matched_id'].notna()]
            b_total_abs = grp_b['__bank_amount__'].abs().sum()
            b_rate_amt = (b_matched['__bank_amount__'].abs().sum() / b_total_abs
                          if b_total_abs > 0 else 0)
            g_matched = grp_g[grp_g['matched_id'].notna()]
            g_total_abs = grp_g['__net_amount__'].abs().sum()
            g_rate_amt = (g_matched['__net_amount__'].abs().sum() / g_total_abs
                          if g_total_abs > 0 else 0)
            b_rate_cnt = (len(b_matched) / len(grp_b) if len(grp_b) else 0)
            g_rate_cnt = (len(g_matched) / len(grp_g) if len(grp_g) else 0)

            rows.append({
                '公司': comp,
                '账号': acc,
                '银行流水收入金额': b_inc,
                '银行流水支出金额': b_exp,
                '银行流水总笔数': len(grp_b),
                '银行流水匹配笔数': len(b_matched),
                '银行流水匹配率(金额)': b_rate_amt,
                '银行流水匹配率(条数)': b_rate_cnt,
                '序时账借方金额': g_deb,
                '序时账贷方金额': g_cre,
                '序时账总笔数': len(grp_g),
                '序时账匹配笔数': len(g_matched),
                '序时账匹配率(金额)': g_rate_amt,
                '序时账匹配率(条数)': g_rate_cnt,
                '综合匹配率(金额)': min(b_rate_amt, g_rate_amt),
                '综合匹配率(条数)': min(b_rate_cnt, g_rate_cnt),
                **{f'L{i}': self.group_stats.get((comp, acc), {}).get(f'L{i}', 0)
                   for i in range(1, 10)},
            })
        return pd.DataFrame(rows)

    # ── 明细输出 ──

    def _detail(self) -> pd.DataFrame:
        """左右对照明细：保留原始列 + 核对状态 + 交易对手核对"""
        bank_raw_cols = [c for c in self.full_bank.columns
                         if not str(c).startswith('__')
                         and c not in ('matched_id', 'match_desc',
                                       '__temp_comp__', '__temp_acc__')]
        gl_raw_cols = [c for c in self.full_gl.columns
                       if not str(c).startswith('__')
                       and c not in ('matched_id', 'match_desc',
                                     '__temp_comp__', '__temp_acc__')]

        rows = []
        all_mids = (set(self.full_bank['matched_id'].dropna())
                    | set(self.full_gl['matched_id'].dropna()))

        for mid in all_mids:
            b_sub = self.full_bank[self.full_bank['matched_id'] == mid]
            g_sub = self.full_gl[self.full_gl['matched_id'] == mid]
            dates = []
            if not b_sub.empty:
                dates.append(b_sub.iloc[0]['__dt__'])
            if not g_sub.empty:
                dates.append(g_sub.iloc[0]['__dt__'])
            sort_date = min(dates) if dates else pd.Timestamp.max
            base = b_sub.iloc[0] if not b_sub.empty else g_sub.iloc[0]
            m_type = base['match_desc']
            b_p_ref = (next((x for x in b_sub['__bank_partner__'] if x), "")
                       if not b_sub.empty else "")
            g_p_ref = (next((x for x in g_sub['__partner__'] if x), "")
                       if not g_sub.empty else "")
            check = self.get_partner_check_status(m_type, b_p_ref, g_p_ref)

            max_len = max(len(b_sub), len(g_sub))
            for i in range(max_len):
                row = {
                    '__sort_comp__': base['__link_comp__'],
                    '__sort_acc__': base['__link_acc__'],
                    '__sort_date__': sort_date,
                    '__sort_vouch__': (g_sub.iloc[0]['__voucher__']
                                       if not g_sub.empty else ''),
                    '__sort_matched__': 0,
                    '公司': base['__link_comp__'],
                    '账号': base['__link_acc__'],
                    '核对状态': '已匹配',
                    '匹配编号': mid,
                    '匹配类型': m_type,
                    '交易对手核对': check,
                }
                if i < len(b_sub):
                    for c in bank_raw_cols:
                        row[f'银行流水_{c}'] = b_sub.iloc[i][c]
                if i < len(g_sub):
                    gl_row = g_sub.iloc[i]
                    for c in gl_raw_cols:
                        row[f'序时账_{c}'] = gl_row[c]
                    row['辅助信息_计算交易对手(原始)'] = gl_row.get('__partner_raw__')
                    if self.gl_cfg and self.gl_cfg.opposing_subject_col:
                        row['辅助信息_对方科目'] = gl_row.get(
                            self.gl_cfg.opposing_subject_col, '')
                    row['拆分说明'] = gl_row.get('__split_status__')
                rows.append(row)

        for _, r in self.full_bank[self.full_bank['matched_id'].isnull()].iterrows():
            row = {
                '__sort_comp__': r['__link_comp__'],
                '__sort_acc__': r['__link_acc__'],
                '__sort_date__': r['__dt__'],
                '__sort_vouch__': '',
                '__sort_matched__': 1,
                '公司': r['__link_comp__'],
                '账号': r['__link_acc__'],
                '核对状态': '未匹配-银行流水',
                '匹配编号': None,
                '匹配类型': '未匹配',
                '交易对手核对': '未匹配',
            }
            for c in bank_raw_cols:
                row[f'银行流水_{c}'] = r[c]
            rows.append(row)

        for _, r in self.full_gl[self.full_gl['matched_id'].isnull()].iterrows():
            row = {
                '__sort_comp__': r['__link_comp__'],
                '__sort_acc__': r['__link_acc__'],
                '__sort_date__': r['__dt__'],
                '__sort_vouch__': r['__voucher__'],
                '__sort_matched__': 1,
                '公司': r['__link_comp__'],
                '账号': r['__link_acc__'],
                '核对状态': '未匹配-序时账',
                '匹配编号': None,
                '匹配类型': '未匹配',
                '交易对手核对': '未匹配',
            }
            for c in gl_raw_cols:
                row[f'序时账_{c}'] = r[c]
            row['辅助信息_计算交易对手(原始)'] = r.get('__partner_raw__')
            if self.gl_cfg and self.gl_cfg.opposing_subject_col:
                row['辅助信息_对方科目'] = r.get(
                    self.gl_cfg.opposing_subject_col, '')
            row['拆分说明'] = r.get('__split_status__')
            rows.append(row)

        df_out = pd.DataFrame(rows)
        if df_out.empty:
            return df_out
        return df_out.sort_values(
            by=['__sort_comp__', '__sort_acc__', '__sort_date__',
                '__sort_vouch__', '__sort_matched__'],
        ).drop(columns=['__sort_comp__', '__sort_acc__', '__sort_date__',
                        '__sort_vouch__', '__sort_matched__']).reset_index(drop=True)
