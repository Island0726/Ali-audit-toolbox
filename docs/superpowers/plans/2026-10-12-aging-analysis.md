# 账龄分析 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在「心动tool」中新增一个往来款账龄分析桌面工具：从 Excel 序时帐还原未结清余额，按 FIFO 或最早借方算法计算账龄，支持自定义区间分档、坏账准备测算、发函抽样推荐。

**Architecture:** 分层严格遵循现有约定 —— `core/` 放纯逻辑引擎（零 PySide6 依赖），`ui/` 放界面组件。核心计算走 pandas 向量化；UI 用 PySide6，复用 `core.utils.auto_map_columns()`、`core.sheet_selector.SheetSelector`、`core.theme.PRIMARY_BUTTON_STYLE` 等共享工具。账龄还原算法抽象为可插拔（FIFO 为默认、最早借方为备选）；坏账测算与抽样推荐作为独立的两个小引擎，由 `AgingEngine.analyze()` 整合调度。

**Tech Stack:** Python 3.9+ · pandas · openpyxl · PySide6 · pytest

**Spec:** 本计划同时是规格文档；鼎信诺逆向参考见 `/Users/island/Documents/AI 知识库/逆向工程/鼎信诺审计系统6100系列(单机版)-6180-20250928/逆账龄分析报告.md`（上一轮对话产物，本任务不再深入查阅）。

---

## Global Constraints

- **中文优先**：所有用户可见文本、CHANGELOG、提交信息、代码注释、docstring 一律简体中文（参见 AGENTS.md 铁律）。
- **分层**：`core/` 不允许 `import PySide6`；UI 通过 `core.utils.auto_map_columns()` 做列映射，不要在 UI 里写硬编码列名。
- **备份**：每次交付前用 `bash scripts/backup.sh [版本名]` 备份；备份目录名登记到 CHANGELOG.md。
- **测试**：所有交付必须含对应单元测试；新增/修改文件涉及逻辑时同步加测试。
- **质量门**：`make test`、`make lint`、`make typecheck` 必须全绿（不强制整改历史告警）。
- **跨平台**：路径用 `os.path` / `pathlib`；不在代码里硬编码 `/` 或 `\`。
- **注册**：新工具必须在 `ui/main_window.py` 的 `_tools` 列表加注册条目，否则主窗口不显示。
- **PyInstaller**：新增模块需检查 `xindongtool.spec` / `xindongtool_onefile.spec` 是否需要列在 `hiddenimports` 里（pandas / openpyxl 通常已含）。
- **不引入新依赖**：除已有的 `requirements.txt` 6 个包，不引入新第三方包。
- **数据来源限制**：仅支持 Excel 拖放，不做 MySQL 直连（用户决策 #2）；`core.db_connector` 不动。

---

## File Structure

新增 / 修改文件一览：

```
core/
  aging_types.py            # NEW  数据类：AgingConfig / AgingInterval / AgingResult / AgingMode / BadDebtRate / SampleRecommendation
  aging_engine.py           # NEW  核心：列映射 + 余额还原 (FIFO & earliest) + 区间分配 + 总入口 analyze()
  bad_debt.py               # NEW  坏账准备测算引擎
  aging_sampler.py          # NEW  发函抽样推荐引擎
  utils.py                  # MOD 加：对方单位/发生日期等关键词索引条目（沿用现有 COLUMN_KEYWORD_TABLE 模式）

ui/
  aging_tool.py             # NEW  PySide6 界面：4 区（数据源 / 参数 / 区间 / 结果 + 坏账 + 抽样）+ Excel 导出 + 拖放
  main_window.py            # MOD 加 _tools 注册项 {"name": "账龄分析", "icon": "⏳", "widget": AgingTool}

tests/
  test_aging_types.py       # NEW  AgingConfig / AgingInterval / AgingResult 等数据类的校验
  test_aging_engine.py      # NEW  列映射 + FIFO + earliest + 区间分配 + analyze 综合测试（≥15 用例）
  test_bad_debt.py          # NEW  坏账测算测试（≥5 用例）
  test_aging_sampler.py     # NEW  抽样推荐测试（≥5 用例）
  test_aging_tool.py        # NEW  UI 冒烟：构造最小 QApplication 跑通 handle_dropped_file → analyze → 导出

docs/
  账龄分析使用说明.md        # NEW  用户使用手册（含算法选择、坏账率模板、抽样推荐解释）
  superpowers/plans/
    2026-10-12-aging-analysis.md  # 本计划文档

CHANGELOG.md                # MOD 顶部追加一条账龄分析交付记录
```

---

## Review Focus

下面是 5 个最容易在实际使用中被踩到的 "输入类别 / 失败模式"，对应的测试分散在各 Task 里，这里集中列出：

| # | 容易踩坑的场景 | 期望行为 | 归属 Task |
|---|---|---|---|
| 1 | 同一对方单位跨年有多笔借方、一笔贷方冲销其中一部分 | FIFO 应保留最早未冲销的借方，余额账龄 = 该最早日期（不被贷方日期干扰） | Task 3 |
| 2 | 贷方总额 > 借方总额（红冲 / 预收性质） | 未结清余额允许为负，归入"红冲/异常"列（不混入正常区间），并在行备注里打 FLAG | Task 3 / Task 5 |
| 3 | 截止日之后发生的凭证（结账日后凭证） | 一律忽略（截止日后的余额改动不算"未审定期末数"） | Task 3 |
| 4 | 对方单位名称含空格、特殊字符、左右全角/半角混用 | 视为同一单位（先做 strip + 全半角归一化） | Task 5（汇总阶段） |
| 5 | 区间含 None 或 `upper=None`（无穷） | 边界值落在 None 上界区间内；超所有区间额计入"超出区间"列 | Task 5 |

---

### Task 0: 备份现状 + 创建计划分支

**Files:**
- Create: `docs/superpowers/plans/2026-10-12-aging-analysis.md`（本文件）
- Modify: `CHANGELOG.md`（顶端追加"2026-10-12 启动账龄分析"）

- [ ] **Step 1: 跑备份脚本**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" \
  && bash scripts/backup.sh aging-tool-plan
```
预期输出：`✅ 备份完成：/Users/island/.../backups/aging-tool-plan`

- [ ] **Step 2: 在 CHANGELOG.md 顶部追加一条启动记录**

格式（中文，含三要素）：
```markdown
## 2026-10-12 启动账龄分析功能开发

**改动内容**：新增 docs/superpowers/plans/2026-10-12-aging-analysis.md 实施计划；core/ 与 ui/ 尚未变更
**备份路径**：`backups/aging-tool-plan`
**验证**：本任务为计划阶段，无代码改动

---
```

- [ ] **Step 3: 验证当前测试基线全绿**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" && make test
```
预期：226+ 个用例全 PASS（项目现有测试应不受影响，因为没动 core/utils.py 外的任何文件）。

---

### Task 1: 数据类型 AgingTypes（TDD）

**Files:**
- Create: `tests/test_aging_types.py`
- Create: `core/aging_types.py`

**Interfaces:**
- Consumes: 无
- Produces: `AgingMode(str, Enum)`、`AgingInterval`、`AgingConfig`、`AgingResult`、`BadDebtRate`、`SampleRecommendation`

- [ ] **Step 1: 写 failing 测试 `tests/test_aging_types.py`**

至少覆盖：
- `AgingInterval("1-90天", 0, 90)` 三个属性
- `AgingInterval(name="", lower=-1, upper=0)` 在 `__post_init__` 抛 `ValueError`（lower 不能 < 0）
- `AgingInterval("∞", 361, None)` 允许 `upper=None`
- `AgingConfig.default_intervals()` 返回通用版 6 段（0-90/91-180/181-360/1-2年/2-3年/3年+）
- `AgingConfig` 内置金融版、长账龄版预设
- `BadDebtRate` 必填 `bucket_name -> rate` 字典，缺 key 查询时返 0
- `SampleRecommendation.bucket_name` 默认 "推荐抽样金额"

- [ ] **Step 2: 跑测试看 RED**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" && \
  python3 -m pytest tests/test_aging_types.py -v
```
预期：`ModuleNotFoundError: No module named 'core.aging_types'`

- [ ] **Step 3: 实现最小代码 `core/aging_types.py`**

约定：
- 所有 dataclass + 中文 docstring
- `AgingMode` 用 `str, Enum`，值 `"fifo"`、`"earliest"`
- `AgingInterval` 在 `__post_init__` 校验 `lower >= 0`、`isinstance(upper, (int, type(None)))`、若非 None 则 `upper >= lower`
- `AgingConfig` 给 `@staticmethod default_intervals()` / `financial_intervals()` / `long_aging_intervals()`
- 不 import pandas（纯数据类）

- [ ] **Step 4: 跑测试看 GREEN**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" && \
  python3 -m pytest tests/test_aging_types.py -v
```
预期：所有用例 PASS

- [ ] **Step 5: 跑全套测试确认无回归**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" && make test
```
预期：所有用例 PASS

- [ ] **Step 6: 更新 CHANGELOG.md**

追加一条"Task 1 完成"日志（精简一句话 + 备份路径 + 验证结果）。

---

### Task 2: 列映射 + AgingEngine 骨架（TDD）

**Files:**
- Create: `tests/test_aging_engine.py`（含本 Task 的列映射测试）
- Create: `core/aging_engine.py`

**Interfaces:**
- Consumes: `AgingConfig`（Task 1）
- Produces: `AgingEngine(df, config).columns -> ColumnMapping`

- [ ] **Step 1: 写 failing 测试（仅本 Task 的列映射部分）**

```python
class TestAgingEngineColumns:
    def test_auto_map_columns_中国序时帐(self):
        df = pd.DataFrame({
            "日期": pd.to_datetime(["2024-01-15", "2024-02-01"]),
            "凭证号": ["P001", "P001"],
            "会计科目": ["1122.01", "1122.02"],
            "对方单位": ["客户A", "客户B"],
            "摘要": ["销售商品", "退货"],
            "借方金额": [1000.0, 0.0],
            "贷方金额": [0.0, 1000.0],
        })
        eng = AgingEngine(df, AgingConfig())
        mapping = eng.columns
        assert mapping.date == "日期"
        assert mapping.debit == "借方金额"
        assert mapping.credit == "贷方金额"
        assert mapping.account_code == "会计科目"  # 通过科目代码关键词识别
        assert mapping.counterparty == "对方单位"
        assert mapping.abstract_ == "摘要"

    def test_alibaba_keywords_alias(self):
        # 测试阿里导出列名：GL日期 / 会计科目代码 / 借方发生额 / 客户描述
        df = pd.DataFrame({
            "GL日期": pd.to_datetime(["2024-01-15"]),
            "会计科目代码": ["1122.01"],
            "客户描述": ["客户X"],
            "借方发生额": [500.0],
            "贷方发生额": [0.0],
            "日记帐行说明": ["测试"],
        })
        mapping = AgingEngine(df, AgingConfig()).columns
        assert mapping.date == "GL日期"
        assert mapping.account_code == "会计科目代码"
        assert mapping.counterparty == "客户描述"
```

- [ ] **Step 2: 跑测试看 RED**

预期：`ModuleNotFoundError: No module named 'core.aging_engine'`

- [ ] **Step 3: 实现 `AgingEngine.__init__` + `columns` 属性**

约定：
- 在 `core/utils.py::COLUMN_KEYWORD_TABLE` 中新增 `"对方单位": ["对方单位", "客户名称", "供应商名称", "往来单位", "对方", "客户", "供应商", "单位名称"]` 与 `"发生日期"`、`"发生额"`、`"业务摘要"` 等条目（不要破坏现有映射行为）
- `core/aging_engine.py` 中定义 `ColumnMapping` dataclass（`date/voucher_no/account_code/counterparty/abstract_/debit/credit`）
- `AgingEngine.__init__(self, df: pd.DataFrame, config: AgingConfig)` 调现有 `auto_map_columns(df, FIELD_TO_ATTR)` 模式（参见 `core/journal_engine.py`）

- [ ] **Step 4: 跑测试看 GREEN**

- [ ] **Step 5: 跑全套测试**

- [ ] **Step 6: 更新 CHANGELOG.md**

---

### Task 3: FIFO 未结清余额还原算法（TDD）

**Files:**
- Modify: `tests/test_aging_engine.py`（在已有文件追加 `class TestFIFOOutstanding`）
- Modify: `core/aging_engine.py`

**Interfaces:**
- Produces: `AgingEngine._outstanding_balance() -> pd.DataFrame` 含字段 `[counterparty, debit_date, balance]`

- [ ] **Step 1: 写 failing 测试**

至少 5 用例：
1. **简单冲销**：客户 A 借 100 / 贷 60 → 余额 40，账龄 = 借方日期
2. **多笔 FIFO 顺序**：客户 A 借 100(1月) / 借 50(3月) / 贷 80(4月) → 余额 70(30 = 1月 + 40 = 3月)，账龄分别为 1月、3月
3. **跨年红冲**：2024-12-15 借 100 / 2025-01-10 贷 100 → 截止 2024-12-31 时未结清 100，账龄 2024-12-15
4. **贷方大于借方（红冲）**：借 100 / 贷 150 → 余额为 -50，FLAG="红冲"
5. **截止日后凭证**：2024-12-31 截止，但 2025-01-05 有借 100 → 忽略，余额为 0

- [ ] **Step 2: 跑测试看 RED**（函数不存在）

- [ ] **Step 3: 实现 FIFO 算法**

约定：
- 用 `collections.deque` 维护每个 counterparty 的"未结清借方栈"
- 按凭证日期升序遍历；凭证日期相同按行索引稳定排序
- 截止日过滤：丢弃 `voucher_date > cutoff` 的所有凭证
- 借方金额 ≤0 直接 skip；贷方金额 ≤0 直接 skip
- `balance = debit - credit`，但只在循环末尾产出"已结清/未结清"汇总
- 算法完输出 `pd.DataFrame` 列：`counterparty, debit_date, balance`，加 `__is_negative__` bool 标记
- 出口对 `debit_date` 做 NaT 校验（无借方 → 跳过）

- [ ] **Step 4-6**: 跑测试 GREEN、全套测试、CHANGELOG

---

### Task 4: Earliest 算法（TDD）

**Files:**
- Modify: `tests/test_aging_engine.py`（追加 `class TestEarliestOutstanding`）
- Modify: `core/aging_engine.py`

**Interfaces:**
- Produces: `AgingEngine._outstanding_balance(method="earliest")` 复用 `_outstanding_balance(method=...)` 参数

- [ ] **Step 1: 写 failing 测试**

至少 3 用例：
1. **简单**：借 100(1月) / 贷 100(4月) → 余额 0，**不**产出任何行（FIFO 也是 0；若贷 < 借则最早借方日期当账龄）
2. **部分冲销 + 最早**：借 100(1月) / 贷 30(4月) → 余额 70，**全部归 1月**（earliest 模式不区分逐笔日期）
3. **多客户不混**：客户 A 借 100(1月) / 客户 B 贷 100(2月) → A 余额 100 账龄 1月，B 不参与

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：FIFO 函数加 `method: Literal["fifo", "earliest"]` 参数，earliest 模式跳过队列维护，每行借方独立累计到对应 counterparty，最终余额=借方合计-贷方合计，账龄 = 该 counterparty 的最早借方日期。

---

### Task 5: 区间分配 + 红冲/异常列（TDD）

**Files:**
- Modify: `tests/test_aging_engine.py`（追加 `class TestBuckets`）
- Modify: `core/aging_engine.py`

**Interfaces:**
- Produces: `AgingEngine._assign_buckets(outstanding_df, intervals, cutoff_date) -> pd.DataFrame` 含 `[counterparty, balance_total, anormally_count, <每区间一列>, 超出区间, 红冲]`

- [ ] **Step 1: 写 failing 测试**

至少 6 用例：
1. **边界值**：账龄 0、90 各落 0-90；91 落 91-180
2. **None 边界**：interval `[180, None]` 包含 180、500、10000
3. **空区间**：无 outstanding → 返回空 DataFrame
4. **红冲列正确**：balance<0 进"红冲"列不进任何区间列
5. **超出区间**：账龄 9999 落在所有区间外 → 进"超出区间"列
6. **同名对方单位 strip 后合并**：客户 A / 客户A / 客户A　（全角空格）合并为同一行

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- 先按 `counterparty` 标准化（str.strip + 全角空格→半角 + 多个连续空格合并为单个）后再 group
- 调用 `pandas.cut(aging_days, bins=[lower_upper...], labels=[name...], right=True, include_lowest=True)` 处理区间
- 红冲列：`balance_total < 0` 的行
- 超出区间：`balance_total > 0` 且 `aging_days` 不在任何区间内

---

### Task 6: 坏账准备测算（TDD）

**Files:**
- Create: `tests/test_bad_debt.py`
- Create: `core/bad_debt.py`

**Interfaces:**
- Produces: `compute_bad_debt(buckets_df: pd.DataFrame, rates: BadDebtRate, cfg: AgingConfig) -> BadDebtReport`

- [ ] **Step 1: 写 failing 测试**

```python
class TestBadDebtProvision:
    def test_按区间比例汇总(self):
        # buckets_df: 客户A 在 0-90天 有 10000, 1-2年 有 50000
        rates = BadDebtRate({"0-90天": 0.01, "1-2年": 0.20})  # 金融版
        report = compute_bad_debt(buckets_df, rates)
        assert report.total == 10000 * 0.01 + 50000 * 0.20
        assert report.by_bucket == {"0-90天": 100.0, "1-2年": 10000.0}

    def test_缺key_rate_returns_0(self):
        rates = BadDebtRate({})  # 空表
        report = compute_bad_debt(buckets_df, rates)
        assert report.total == 0

    def test_红冲行不计提(self):
        # 客户A 红冲 -1000：坏账按 0 计算
        # ...

    def test_空buckets(self): ...
```

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `core/bad_debt.py` 定义 `BadDebtReport` dataclass（`total: Decimal`, `by_bucket: dict[str, Decimal]`, `excluded_negative: Decimal`）
- 不导 pandas（用 Python dict 完成汇总，从 `buckets_df` 提取列即可）

---

### Task 7: 发函抽样推荐（TDD）

**Files:**
- Create: `tests/test_aging_sampler.py`
- Create: `core/aging_sampler.py`

**Interfaces:**
- Produces: `recommend_samples(buckets_df, aging_cfg, sample_cfg) -> pd.DataFrame`

- [ ] **Step 1: 写 failing 测试**

至少 5 用例：
1. **必抽：关联方/长期挂账 ≥2 年** → 自动入选
2. **按余额排序 top-N**：默认按期末余额前 N 大
3. **按账龄加权**：用户要求"重点抽超过 1 年的"，自动追加 1 年以上的所有金额 > 0 单位
4. **去重**：上面规则出现重复时，仅一份
5. **空数据** → 空 DataFrame

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `SampleConfig` dataclass：`top_n: int = 20`、`must_include_keywords: list[str] = ["关联方", ...]`、`force_one_year_plus: bool = True`、`random_seed: int = 42`（默认）
- `SampleRecommendation` 输出 `pd.DataFrame` 含 `[counterparty, 期末余额, 推荐层级, 抽样理由]`
- 推荐层级：必抽 / 高优先级 / 中优先级 / 低优先级
- 不导 pandas 之外的依赖

---

### Task 8: AgingEngine 总入口（TDD）

**Files:**
- Modify: `tests/test_aging_engine.py`（追加 `class TestAnalyzeIntegration`）
- Modify: `core/aging_engine.py`

**Interfaces:**
- Produces: `AgingEngine.analyze() -> AgingResult`，含 `detail`, `summary`, `bad_debt_report`, `samples`, `intervals_used`, `method_used`, `cutoff_date`

- [ ] **Step 1: 写 failing 测试**

端到端：
1. 给一个简单 2 个客户的小 DataFrame，`AgingEngine` 直接产出 AgingResult，verify：
   - `detail` 行数 = 不重复的 counterparty 数
   - `summary` 含每个区间合计（按 cfg 默认 6 段）
   - `bad_debt_report.total > 0`
   - `samples` 非空 DataFrame，类型字段不空

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `AgingEngine.analyze()` 串联 columns → outstanding → buckets → bad_debt → samples
- `_outstanding_balance` 内部按 `cfg.method` 分派
- `AgingResult` 在 `core/aging_types.py` 中定义（Task 1 漏掉的补在这一步）

---

### Task 9: UI 主框架 + 注册

**Files:**
- Create: `tests/test_aging_tool.py`
- Create: `ui/aging_tool.py`（仅框架 + 拖放 + 注册）
- Modify: `ui/main_window.py`（注册入口）

- [ ] **Step 1: 写 failing UI 冒烟测试**

```python
def test_aging_tool_loads_excel(qtbot):
    with tempfile.TemporaryDirectory() as tmp:
        # 写入一个最小 xlsx
        df = pd.DataFrame({...})
        path = os.path.join(tmp, "test.xlsx")
        df.to_excel(path, index=False)
        tool = AgingTool()
        qtbot.addWidget(tool)
        tool.handle_dropped_file(path)
        assert tool._engine is not None or tool.status_message 受影响
```

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `ui/aging_tool.py::AgingTool(QWidget)` 顶层三段：
  - 顶部 `QGroupBox("数据源")`：文件路径 + 拖放提示 + "重新加载"按钮
  - 中部 `QGroupBox("参数")`：截止日期 `QDateEdit`、应收/应付 `QComboBox`、对方列 `QComboBox`、科目关键字 `QLineEdit`
  - 右侧选项卡：`QTabWidget` 含"明细表"/"汇总表"/"坏账测算"/"抽样推荐"
  - 底部状态显示 `status_message = Signal(str)`
- 跟 `ui/sample_tool.py` / `ui/bankflow_tool.py` 保持一致风格
- `main_window.py` `_tools` 列表追加 `{"name": "账龄分析", "icon": "⏳", "widget": AgingTool}`
- `handle_dropped_file(path)` 接收 .xlsx/.xls/.csv 路径；调用 `SheetSelector` 让用户选 sheet；然后 `pandas.read_excel/ read_csv`

---

### Task 10: UI - 列映射面板

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing UI 测试（列映射改变后能立刻 re-analyze）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- 参数区下方加一个 `QGroupBox("列映射")`：7 个 `QComboBox`（日期 / 凭证号 / 会计科目 / 对方单位 / 摘要 / 借方金额 / 贷方金额），值 = DataFrame 的所有列名 + "(自动)"
- 用户改任何一个下拉 → 触发 `AgingEngine._rebuild` → 重新 analyze

---

### Task 11: UI - 区间配置面板

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing 测试（区间增删改能同步更新结果表）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- 新加 `QGroupBox("账龄区间")`：
  - `QComboBox` 选预设：通用版 / 金融版 / 长账龄版 / 自定义
  - 区间列表 `QListWidget` + 添加 / 删除 / 上移 / 下移按钮
  - 选中一条 → `lower/upper` `QSpinBox` 编辑
- 区间变更后 → `AgingConfig` 重建 → 重新 analyze

---

### Task 12: UI - 结果预览（明细 + 汇总）

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing 测试（analyze 后 QTableWidget 能展示明细）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `QTabWidget` 第一/二标签：`QTableWidget`，列 = `AgingResult.detail.columns` / `summary.columns`
- 用 `enable_table_copy` 等现成辅助（见 `core/theme.py`）

---

### Task 13: UI - 坏账测算面板

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing 测试（坏账率表可编辑，结果实时刷新）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `QTabWidget` 第三标签：每区间一行 `QTableWidget`（区间名 / 余额 / 坏账率 / 坏账准备），坏账率 `QDoubleSpinBox` 可编辑
- 默认值取内置 `BadDebtRate` 模板（金融版 / 通用版 / 工业版），用户可保存为下次预设（持久化到 `~/.audit_tools/aging_presets.json`）

---

### Task 14: UI - 抽样推荐面板

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing 测试（点"生成抽样"按钮 → 表格更新）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- `QTabWidget` 第四标签：左侧 `SampleConfig` 表单（top N / 必抽关键字 / 是否必抽超过 1 年的 / 随机种子），右侧 `QTableWidget` 显示 `SampleRecommendation`
- 按钮："生成抽样" / "导出抽样 Excel"

---

### Task 15: UI - Excel 导出 + 复制

**Files:**
- Modify: `ui/aging_tool.py`
- Modify: `tests/test_aging_tool.py`

- [ ] **Step 1: 写 failing 测试（导出生成的多 sheet xlsx 内容正确）**

- [ ] **Step 2-6**: RED → 实现 → GREEN → 全套 → CHANGELOG

实现约定：
- "导出 Excel" 按钮 → 调 `core.utils.find_output_path(parent, "账龄分析_XXX.xlsx", "excel")`
- 导 4 个 sheet：明细 / 汇总 / 坏账测算 / 抽样推荐
- 顶部 copy 按钮 → `QTableWidget.to_clipboard()` 跨平台处理

---

### Task 16: PyInstaller 兼容性 + CHANGELOG

**Files:**
- Modify: `xindongtool.spec` / `xindongtool_onefile.spec`（按需）
- Modify: `CHANGELOG.md`（追加完成日志）

- [ ] **Step 1: 检查 PyInstaller 是否需要列出新增模块**

```bash
grep -E "hiddenimports|datas" xindongtool.spec | head
```
- 若已包含 pandas / openpyxl / rapidfuzz，无需改动
- 仅当新增非纯 Python（如 numpy 子模块）才需列

- [ ] **Step 2: 写最终 CHANGELOG 条目**

```markdown
## 2026-10-12 新增账龄分析工具

**改动内容**：
- `core/aging_types.py`：数据类 AgingConfig / AgingInterval / AgingResult / AgingMode / BadDebtRate
- `core/aging_engine.py`：列映射 + FIFO & earliest 双算法 + 区间分配 + 总入口 analyze()
- `core/bad_debt.py`：坏账准备测算引擎
- `core/aging_sampler.py`：发函抽样推荐引擎
- `core/utils.py`：新增对方单位 / 发生日期 / 发生额 / 业务摘要关键词索引
- `ui/aging_tool.py`：4 区界面 + 4 标签结果 + Excel 导出 + 拖放
- `ui/main_window.py`：_tools 注册项
- 新增 25+ 单元测试（涉及类型/引擎/坏账/抽样/UI 冒烟）
- `docs/账龄分析使用说明.md`：用户手册

**关键决策**（与用户对齐）：
1. 双算法支持：FIFO（默认）+ 最早借方
2. 仅 Excel 拖放，不做 MySQL 直连
3. 一站式：账龄 + 坏账测算 + 抽样推荐
4. 按挂账方向分档，单独"红冲/异常"列
5. 引擎 + UI 一起做（一次性交付）

**风险点处理**：
- 跨年红冲、双向 FIFO 由 fifo 算法 + 单测 Task 3 覆盖
- 对方单位名称归一化在 Task 5
- 截止日后凭证在 Task 3 过滤

**备份路径**：`backups/aging-tool-final`
**验证**：`make test` 全绿（≥260 用例 PASS）；`make lint` clean；`make typecheck` 无新增告警
```

- [ ] **Step 3: 最终一次 backup + 全套验证**

```bash
cd "/Users/island/Documents/AI 知识库/审计小工具mac版" \
  && bash scripts/backup.sh aging-tool-final \
  && make test && make lint && make typecheck
```

---

### Task 17: 用户手册 docs/账龄分析使用说明.md

**Files:**
- Create: `docs/账龄分析使用说明.md`

- [ ] **Step 1: 写文档**

结构：
1. 概述与适用场景
2. 数据准备（Excel 模板样例，列名指南）
3. 算法选择（FIFO vs 最早借方，何时用哪个）
4. 区间自定义与预设
5. 坏账测算：坏账率模板、手动覆盖
6. 抽样推荐：必抽 / 高优先级 / 中优先级 / 低优先级的判定
7. 导出与底稿归档
8. 常见问题（Q&A）
9. 局限性（不做 MySQL、不支持多币种、不支持合并抵消等）

- [ ] **Step 2: docs/README.md 索引里加一行指向本文件**

```markdown
- [账龄分析使用说明](./账龄分析使用说明.md) — 往来款账龄分析工具使用手册
```

- [ ] **Step 3: 更新 CHANGELOG，加一条"文档完成"**

---

## Self-Review

1. **Spec coverage**（用户决策点 vs 任务）
   - 双算法（FIFO + earliest）：✅ Task 3-4
   - 仅 Excel 拖放无 MySQL：✅ Task 9（不含任何 db_connector 引用）
   - 一站式含坏账 + 抽样：✅ Task 6-7、Task 13-14
   - 红冲/异常单独列：✅ Task 5 + Review Focus #2
   - 引擎 + UI 一起做：✅ Task 1-15 全程

2. **Step scan**: 每个 Step 让实施者写一个明确动作（"写测试 / 跑测试 / 实现 / 跑全套 / 改 CHANGELOG / backup"）。无空泛 TBD。

3. **Type consistency**: `AgingEngine.analyze() -> AgingResult` 在 Task 8 出现；前面 Task 1 列数据类，Task 8 再加 AgingResult 字段兼容（不重命名）。

4. **Review Focus**: 5 个边缘场景全部映射到具体 Task 测试（见上表）。

5. **Proportion**: 本计划 ≈ 280 行 / 17 Task；新增代码预计 ≈ 1500 行（core 800 + ui 700）。比例合理（plan 比代码短一档，符合 TDD 计划应有的颗粒度）。

---

## Execution Handoff

计划已完成并保存到 `docs/superpowers/plans/2026-10-12-aging-analysis.md`，请你审阅。

推荐执行方式：**Native（我在当前 session 直接顺序执行）**，原因：本计划的 17 个 Task 有强顺序依赖（Task 1 数据类 → Task 2-8 引擎 → Task 9-15 UI → Task 16-17 收尾），新设计决定会被多个下游 Task 沿用；subagent-driven 会让每个 fresh agent 重读上下文、浪费 token 且不易保持接口一致。Native 在用户已对齐 5 个决策的前提下执行效率最高。

如果同意，请回复"OK / 开始执行"，我便按 Task 0 → Task 17 顺序逐项推进，每完成一个 Task 做一次 `make test` + CHANGELOG 追加 + 备份，直到全部交付。
