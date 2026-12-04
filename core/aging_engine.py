"""往来款账龄：严格校验输入、按独立往来分组、双向FIFO或最早发生日分档。"""
from __future__ import annotations

import re
import unicodedata
from collections import deque
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import pandas as pd

from core.aging_types import AgingConfig, AgingResult, ColumnMapping
from core.utils import auto_map_columns

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
KEYS = ["公司", "科目", "往来单位", "币种"]
KEYWORDS = {
    "date": ["凭证日期", "记账日期", "业务日期", "GL日期", "日期", "date"],
    "origin_date": ["原始发生日期", "期初原始日期"],
    "debit": ["借方金额", "本币借项发生额", "借方发生额", "借方", "debit"],
    "credit": ["贷方金额", "本币贷项发生额", "贷方发生额", "贷方", "credit"],
    "account": ["科目代码", "会计科目代码", "科目编码", "科目", "account_code"],
    "account_name": ["科目名称", "会计科目描述", "会计科目", "account_name"],
    "counterparty": ["往来单位", "对方单位", "客户名称", "供应商名称", "客户描述", "供应商", "客户", "counterparty"],
    "company": ["公司代码", "公司名称", "公司", "账套", "company"],
    "currency": ["币种", "货币代码", "currency"],
    "voucher": ["凭证号", "凭证编号", "voucher"],
    "abstract": ["日记帐行说明", "摘要", "abstract"],
    "row_type": ["行类型", "记录类型"],
    "related": ["关联方标记", "是否关联方", "关联方"],
}
DETAIL_PREFIX = KEYS + ["科目名称", "正常方向", "余额方向", "期末余额"]
DETAIL_SUFFIX = ["账龄未知", "最长账龄天数", "关联方", "红冲/异常"]
OUT_COLUMNS = KEYS + ["发生日期", "未结金额", "账龄天数", "账龄区间", "来源行", "凭证号"]
REC_COLUMNS = KEYS + ["期初余额", "期间净发生", "账面期末余额", "分档合计", "差额"]


def text_value(value) -> str:
    """仅归一化全半角及首尾空白，不模糊合并不同单位。"""
    if value is None or pd.isna(value):
        return ""
    return unicodedata.normalize("NFKC", str(value)).strip()


def money(value) -> Decimal:
    """兼容千分位和括号负数；非法文本不能悄悄变成零。"""
    s = text_value(value).replace(",", "")
    if s in ("", "-", "—"):
        return ZERO
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        number = Decimal(s)
        if not number.is_finite() or abs(number) >= Decimal("1e16"):
            raise ValueError("金额超出支持范围")
        return number.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"金额无法识别：{value}") from exc


def parse_date(value) -> date:
    """读取日期和Excel序列日期，不把整数误当纳秒时间戳。"""
    if isinstance(value, (datetime, pd.Timestamp)) and not pd.isna(value):
        return value.date()
    if isinstance(value, date):
        return value
    s = text_value(value)
    try:
        if re.fullmatch(r"\d{8}", s):
            return datetime.strptime(s, "%Y%m%d").date()
        if re.fullmatch(r"\d+(\.\d+)?", s):
            return (datetime(1899, 12, 30) + timedelta(days=float(s))).date()
        if not s:
            raise ValueError("日期为空")
        parsed = pd.to_datetime(s.replace("年", "-").replace("月", "-").replace("日", ""), errors="raise")
        if pd.isna(parsed):
            raise ValueError("日期为空")
        return parsed.date()
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"日期无法识别：{value}") from exc


def resolve_columns(df: pd.DataFrame, explicit: ColumnMapping) -> dict[str, str]:
    """使用公共映射器；用户手工选择优先，重复认领立即提示。"""
    inferred = auto_map_columns(df.columns, keyword_table=KEYWORDS)
    result = {key: inferred.get(key, "") if value is None else value
              for key, value in asdict(explicit).items()}
    if not result["account"] and result["account_name"]:
        result["account"], result["account_name"] = result["account_name"], ""
    for key in ("date", "debit", "credit", "account", "counterparty"):
        if not result[key]:
            raise ValueError(f"请映射必填列：{KEYWORDS[key][0]}")
    selected = [v for v in result.values() if v]
    if len(set(selected)) != len(selected):
        raise ValueError("同一列不能重复映射到多个字段")
    if any(v not in df.columns for v in selected):
        raise ValueError("映射的列在数据中不存在，请重新选择")
    return result


def normal_direction(account: str, name: str, mode: str) -> int:
    """按科目判断正常方向；未知科目交由用户明确指定。"""
    if mode != "auto":
        return 1 if mode == "debit" else -1
    label = name + account
    if any(s in label for s in ("应收", "预付")) or account.startswith(("1121", "1122", "1123", "1221", "1131", "1133", "1151")):
        return 1
    if any(s in label for s in ("应付", "预收", "合同负债")) or account.startswith(("2201", "2202", "2203", "2241", "2121", "2131", "2181")):
        return -1
    raise ValueError(f"科目“{account} {name}”正常方向无法判断，请选择借方或贷方")


class AgingEngine:
    """输入一张明细账；同一组内双方发生按时序抵销，余额始终守恒。"""

    def __init__(self, df: pd.DataFrame, config: AgingConfig):
        self.df = df.copy()
        self.config = config
        if not df.columns.is_unique:
            raise ValueError("列名重复，请先区分重复列")
        self.columns = resolve_columns(df, config.mapping)

    def _rows(self):
        """校验后输出规范记录；空行和明确合计行排除并计数。"""
        cfg, mapping = self.config, self.columns
        records, excluded, totals = [], 0, 0
        for index, values in enumerate(self.df.itertuples(index=False, name=None)):
            raw = dict(zip(self.df.columns, values))
            rowno = cfg.source_row_start + index

            def get(key, _raw=raw):
                return _raw.get(mapping.get(key, ""), "")
            if all(not text_value(v) for v in values):
                continue
            kind = text_value(get("row_type"))
            account = text_value(get("account"))
            if kind in ("合计", "小计", "本月合计", "本年累计") or account in ("合计", "小计", "本月合计", "本年累计"):
                totals += 1
                continue
            if kind not in ("", "发生", "明细", "期初"):
                raise ValueError(f"第{rowno}行：行类型只能是期初、发生或合计")
            name = text_value(get("account_name"))
            if cfg.account_keywords and not any(k in account or k in name for k in cfg.account_keywords):
                continue
            try:
                day = parse_date(get("date"))
                if day > cfg.cutoff_date:
                    excluded += 1
                    continue
                for field, label in (("account", "科目"), ("counterparty", "往来单位")):
                    if not text_value(get(field)):
                        raise ValueError(f"{label}不能为空")
                for field, label in (("company", "公司"), ("currency", "币种")):
                    if mapping[field] and not text_value(get(field)):
                        raise ValueError(f"已映射的{label}不能为空")
                sign = normal_direction(account, name, cfg.direction)
                debit, credit = money(get("debit")), money(get("credit"))
                opening = kind == "期初"
                if opening and cfg.data_scope != "opening":
                    raise ValueError("检测到期初行，请使用期初余额+期间发生口径，避免重复计算")
                origin = None if opening else day
                if opening and text_value(get("origin_date")):
                    origin = parse_date(get("origin_date"))
                    if origin > day:
                        raise ValueError("期初原始发生日期不能晚于期初日期")
                key = (text_value(get("company")) or "当前公司", account,
                       text_value(get("counterparty")), text_value(get("currency")) or "本币")
                related_text = text_value(get("related"))
                if related_text.lower() not in ("", "是", "否", "1", "0", "true", "false", "y", "n", "关联方", "非关联方"):
                    raise ValueError("关联方标记须为是/否、1/0或true/false")
                records.append(dict(key=key, day=day, origin=origin, amount=(debit-credit)*sign,
                                    debit=debit, credit=credit, opening=opening, sign=sign, name=name,
                                    row=rowno, voucher=text_value(get("voucher")),
                                    related=related_text.lower() in ("是", "1", "true", "y", "关联方")))
            except ValueError as exc:
                raise ValueError(f"第{rowno}行：{exc}") from exc
        return records, excluded, totals

    def analyze(self) -> AgingResult:
        """计算明细、分档及勾稽；两种算法使用同一组借贷余额。"""
        cfg = self.config
        cfg.__post_init__()
        records, excluded, totals = self._rows()
        groups: dict[tuple, list[dict]] = {}
        for rec in records:
            groups.setdefault(rec["key"], []).append(rec)
        details, outstanding, reconciliations = [], [], []
        bucket_names = [b.name for b in cfg.intervals]
        for key, rows in groups.items():
            openings = [r for r in rows if r["opening"]]
            moves = [r for r in rows if not r["opening"]]
            if openings and (len({r["day"] for r in openings}) != 1 or
                             any(r["day"] < openings[0]["day"] for r in moves)):
                raise ValueError(f"{key}：期初日期须一致，期间发生不得早于期初")
            rows = sorted(rows, key=lambda r: (not r["opening"], r["day"], r["row"]))
            total = sum((r["amount"] for r in rows), ZERO)
            queue: deque[dict] = deque()
            for row in rows:
                rest = row["amount"]
                while rest and queue and rest * queue[0]["amount"] < 0:
                    head = queue[0]
                    used = min(abs(rest), abs(head["amount"]))
                    head["amount"] += used if rest > 0 else -used
                    rest += used if rest < 0 else -used
                    if not head["amount"]:
                        queue.popleft()
                if rest:
                    queue.append({**row, "amount": rest})
            if cfg.method == "earliest" and total:
                candidates = [r for r in rows if r["amount"] * total > 0]
                first = min(candidates, key=lambda r: (r["origin"] or date.min, r["row"]))
                queue = deque([{**first, "amount": total}])
            base = dict(zip(KEYS, key))
            flags = []
            if any(r["debit"] < 0 or r["credit"] < 0 for r in rows):
                flags.append("红字发生额（按净额参与冲销）")
            if any(r["debit"] and r["credit"] for r in rows):
                flags.append("同行借贷均有发生")
            if total < 0:
                flags.append("反向余额，需复核重分类")
            buckets = dict.fromkeys(bucket_names + ["账龄未知"], ZERO)
            max_days = None
            for lot in queue:
                origin = lot["origin"]
                days = (cfg.cutoff_date - origin).days if origin else None
                bucket = "账龄未知" if days is None else next(b.name for b in cfg.intervals
                                                           if days >= b.lower and (b.upper is None or days <= b.upper))
                buckets[bucket] += lot["amount"]
                if days is not None:
                    max_days = max(max_days or 0, days)
                outstanding.append({**base, "发生日期": origin, "未结金额": lot["amount"],
                                    "账龄天数": days, "账龄区间": bucket, "来源行": lot["row"], "凭证号": lot["voucher"]})
            if buckets["账龄未知"]:
                flags.append("期初原始日期缺失")
            bucket_total = sum(buckets.values(), ZERO)
            opening_total = sum((r["amount"] for r in openings), ZERO)
            reconciliations.append({**base, "期初余额": opening_total, "期间净发生": total-opening_total,
                                    "账面期末余额": total, "分档合计": bucket_total, "差额": total-bucket_total})
            if total:
                normal = "借" if rows[0]["sign"] == 1 else "贷"
                actual = normal if total > 0 else ("贷" if normal == "借" else "借")
                details.append({**base, "科目名称": rows[0]["name"], "正常方向": normal,
                                "余额方向": actual, "期末余额": total, **buckets,
                                "最长账龄天数": max_days, "关联方": any(r["related"] for r in rows),
                                "红冲/异常": "；".join(flags)})
        detail = pd.DataFrame(details, columns=DETAIL_PREFIX + bucket_names + DETAIL_SUFFIX)
        summary_rows = []
        # 不同币种、公司和方向分别汇总，避免应收应付净额掩盖风险。
        for group, part in detail.groupby(["公司", "币种", "正常方向", "余额方向"], sort=False):
            for bucket in bucket_names + ["账龄未知"]:
                summary_rows.append(dict(zip(["公司", "币种", "正常方向", "余额方向"], group),
                                         账龄区间=bucket, 金额=sum(part[bucket], ZERO)))
        result = AgingResult(detail, pd.DataFrame(summary_rows, columns=["公司", "币种", "正常方向", "余额方向", "账龄区间", "金额"]),
                             pd.DataFrame(outstanding, columns=OUT_COLUMNS),
                             pd.DataFrame(reconciliations, columns=REC_COLUMNS), metadata={
                                 "截止日期": cfg.cutoff_date.isoformat(), "算法": cfg.method,
                                 "数据口径": cfg.data_scope, "数据来源": cfg.source,
                                 "输入行数": len(self.df), "参与行数": len(records),
                                 "截止日后排除行数": excluded, "合计排除行数": totals,
                                 "金额口径": "正常方向为正，反向余额为负；金额保留2位小数",
                                 "区间": "; ".join(f"{b.name}: {b.lower}~{b.upper}" for b in cfg.intervals),
                             })
        from core.aging_sampler import recommend_samples, sample_coverage
        from core.bad_debt import compute_bad_debt

        result.bad_debt = compute_bad_debt(detail, cfg)
        result.samples = recommend_samples(detail, cfg)
        result.coverage = sample_coverage(detail, result.samples)
        result.metadata["坏账率"] = "; ".join(f"{b.name}={cfg.rates.get(b.name, '未设置')}" for b in cfg.intervals)
        result.metadata["选样参数"] = str(asdict(cfg.sampling))
        result.metadata["列映射"] = str(self.columns)
        result.metadata["说明"] = "独立账龄估算；尚未与鼎信诺对照。勾稽基于导入数据，不代表已与总账核对。"
        return result
