# 更改日志（CHANGELOG）

> 本文件用中文记录每次代码/文档改动的日期、内容与备份路径，便于交接与回滚。
> 规则见 `AGENTS.md`「更改日志与备份」章节。**最新条目写在最上面**。

---

## 2026-12-15 项目改名：「心动tool」→「审计九部小工具」

**改动内容**：

### ① 用户可见的名称

| 位置 | 改前 | 改后 |
|---|---|---|
| 主窗口标题 | 心动tool | 审计九部小工具 |
| 侧边栏顶部品牌字 | 心动tool | 审计九部小工具 |
| QApplication 应用名 | 心动tool | 审计九部小工具 |
| macOS App 显示名（访达/程序坞） | 心动tool | 审计九部小工具 |
| macOS 安装包（DMG） | 心动tool-<版本>-macOS-arm64.dmg | 审计九部小工具-<版本>-macOS-arm64.dmg |
| macOS 分发包（zip） | 心动tool-<版本>-macOS-arm64.app.zip | 审计九部小工具-<版本>-macOS-arm64.app.zip |
| Windows 安装程序 | 心动tool | 审计九部小工具 |

### ② 错误日志目录

- `core/error_handler.py` 的日志路径从 `~/Library/Logs/心动tool/error.log`
  改为 `~/Library/Logs/审计九部小工具/error.log`。
- 改名后旧目录下的旧日志仍会保留（不会自动删），需要时手工清理。

### ③ 构建脚本与配置

- `scripts/build_mac.sh`：`APP_NAME` / `DMG_NAME` / `ZIP_NAME` / DMG 卷名全部改名
- `xindongtool.spec`、`xindongtool_onefile.spec`：`name` 与 `CFBundleDisplayName` 改名
- `installer.nsi`：`APP_NAME` 改名，**保持 UTF-8 带 BOM**（Windows 中文不乱码）
- `Makefile`、`start_mac.sh`：注释与提示文案改名

### ④ 文档

- `AGENTS.md`、`docs/交接文档.md`、`docs/账龄分析使用说明.md`、`docs/mac安装说明.md` 改名
- **保留旧名的文档**（历史记录，反映当时的项目状态，不篡改）：
  `docs/审计应对措施.md`、`docs/审计报告-全项目.md`、`docs/审计报告-逐条分析.md`、
  `docs/archive/项目开发历史.md`、`CHANGELOG.md` 旧条目

### ⑤ 新增防回归测试

- `tests/test_app_name.py`（7 个）：锁定各处名称一致性——
  应用名、窗口标题、侧边栏品牌字、日志目录、App 显示名、
  打包产物名，并检查源码与构建脚本里不残留旧名称

**备份路径**：`backups/改名审计九部小工具前`（20261215_050232）

**验证**：
- `pytest tests/ -q`：全量通过（新增 7 个名称一致性测试）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- `installer.nsi` 编码复核：文件头仍为 UTF-8 BOM（`EF BB BF`）
- 界面冒烟：主窗口标题与侧边栏品牌字均显示新名称
- 打包验证：`dist/审计九部小工具-1.0.1-macOS-arm64.dmg`（137M）+ `.app.zip`（99M），
  `Info.plist` 的 `CFBundleDisplayName` / `CFBundleName` 均为新名，
  codesign 校验通过，部署目标干净（11.0/14.0）

### 附：改名后的清理与迁移

- **清理 `dist/` 旧名残留**（共释放约 2GB，从 2249MB 降到 236MB）：
  删除 `XindongTool/`、`心动tool.app/`、`心动tool-1.0.0-*.dmg/.zip`、
  `心动tool-1.0.1-macOS-arm64-fixed.zip`、`心动tool-1.0.1-macOS-arm64.app 2.zip`、
  `心动tool-1.0.1-macOS-arm64.app 3.zip`、改名前生成的
  `心动tool-1.0.1-macOS-arm64.dmg/.zip`，只保留两个新名产物。
  （已逐个确认这些均为旧版，均不含本次新增的行数校验等逻辑。）
- **错误日志目录**：实际排查发现旧目录 `~/Library/Logs/心动tool/` **并不存在**
  （`error.log` 仅在程序崩溃时才生成，此前从未崩溃过，所以没有历史日志可迁移）。
  已创建新目录 `~/Library/Logs/审计九部小工具/` 并实测写入成功（含堆栈），
  验证后删除了测试日志，只留空目录。

---

## 2026-12-25 v1.2.3 阿里报表汇总：改名 + 期间用户输入 + 默认文件名

**需求**：
1. 工具名「阿里报表合并」→「**阿里报表汇总**」
2. 导出文件名默认 `{ou}_{期间}汇总报表.xlsx`，`{期间}` 由用户自行输入

**改动**：

- `ui/main_window.py`：工具名改为「阿里报表汇总」，简介改为「把各 OU 的财务报表汇总成一张总表」
- `ui/ali_report_merge_tool.py`：
  - 新增「③ 会计期间」输入框（`period_edit`），必填（为空时弹提示）
  - 「选择保存路径」默认文件名改为 `{ou}_{期间}汇总报表.xlsx`
    （`_default_filename()` → 调引擎 `default_output_filename`）
  - 界面文案「合并」统一改「汇总」
- `core/ali_report_merge.py`：
  - 新增 `default_output_filename(ou_name, period)` → `{ou}_{期间}汇总报表.xlsx`
  - `merge_reports(..., period="")` 新增可选参数：填了就用用户输入的期间
    （写入各表「本期：」/ TB「期间:」），不填仍自动从文件名取，向后兼容旧调用
- 文档与注释同步改名：`docs/交接文档.md`、`AGENTS.md`、docstring

**备份路径**：`backups/报表汇总改名与期间前`

**验证**：
- 新增 `TestDefaultOutputFilename`（3）+ `TestUserPeriod`（3）
  + `tests/test_ali_report_merge_ui.py`（4，含期间输入框/默认文件名/期间必填校验）
- `pytest tests/ -q`：**610 passed**（原 600 + 新增 10）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success（37 文件）

---


**需求**：BS-期末数、BS-年初数 需要增加表头，分别为：报表项目、合并数、OU 编号……

**改动**（`core/ali_report_merge.py`）：

- `BS-期末数` / `BS-年初数` 写文件时带表头行（原来 header=False 无表头）：
  第 1 行 = `报表项目` | `合并数` | 各 OU 编号（按字母序）；数据从第 2 行开始
- 合并数列名由「合计数」改为「**合并数**」（与用户手工样板命名一致）
- 顺带对齐样板：小节标题行（如「流动资产」）所有 OU 都无值时，
  合并数留空（以前写 0），与手工样板一致

**备份路径**：`backups/BS对比表加表头前`（20261225_090410）

**验证**：
- 新增 `TestBSCompareHeader`（3 个）：期末/年初表头行、数据从第 2 行开始且合并数 = 各 OU 之和
- 真实数据：表头 `报表项目 | 合并数 | CP9 | CQ1 | ...`（共 60 列）；
  「流动资产」行合并数留空；与手工样板比对 82 项差异 **0**
- `pytest tests/ -q`：**600 passed**（原 597 + 新增 3）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success（37 文件）

---


**用户反馈**：{ou}-管理费用 / 销售费用 / 研发费用 数据不对；
需保留合并过程（E 列起各 OU 数据）；并保证明细合计与费用汇总一致。

### ① 修复严重 bug：明细行合并数全为空

**根因**：`_total_for` 里用 `if v is not None` 判空，而 pandas 的缺失值是
`np.float64(nan)`——`nan is not None` 为 True，所以一个 OU 该行空白就会把
整行合计污染成 NaN（单元格变空白）。
真实数据里 CP9 等大量 OU 的管理费用明细为空，导致**整张表明细全空**
（只有汇总行有值）。

**修复**：`_value_maps` 统一把 NaN 归一成 None；`_total_for` 额外加
`pd.isna(v)` 防御。修复后明细均能正确合并（已用真实数据验证）。

### ② PL 与三张费用表保留合并过程：E 列起是各 OU 数据

列布局（PL、管理费用、销售费用、研发费用 四张表一致）：
- A = 报表项目/明细项目
- B = 上月数（留空并隐藏）
- C = 本月数（留空并隐藏）
- D = 本年累计数（**合并数**）
- **E 起 = 各 OU 的「本年累计数」（表头行 = OU 编号）**

### ③ 费用表汇总一致性校验

新增 `_check_fee_summary`：管理费用/销售费用表有「××费用汇总」行时，
校验**明细合计 == 汇总行**，不一致则记警告并写日志。
**研发费用表没有汇总数**（汇总行始终为空），自动跳过校验。

### ④ 顺带修一个千分位格式的 off-by-one

数值列千分位格式原来从 Excel 第 13 行才开始，漏了第 12 行（首条数据行）。
已改为从第 12 行开始。

**备份路径**：`backups/报表合并缺明细与OU列前`（20261224_175611）

**真实数据验证（天猫校园 TT2，58 个 OU）**：
- 管理费用：明细合计 48,591,127.86 = 汇总行 48,591,127.86 ✅
- 销售费用：明细合计 28,455,507.15 = 汇总行 28,455,507.15 ✅
- 研发费用：无汇总数，跳过校验 ✅
- 每行 D 列 = 各 OU 列之和：差异行 **0**
- 抽查 4 个 OU × 4 个项目与源文件逐格对比：16 项差异 **0**
- B/C 隐藏仍仅在 PL 与三张费用表生效；E 列（OU 数据）不隐藏
- `{ou}-BS`、`BS-期末数/年初数`、`{ou}-TB` 未受影响

**验证**：
- 新增 `TestOUMergeProcess`（6 个）：PL 含 OU 列且 E 起、明细不被 NaN 污染、
  明细并集、费用表含 OU 列、明细合计=汇总行、加 OU 列后 B/C 仍隐藏
- **变异检验**：还原 NaN 污染后 2 个测试立即失败，确认有鉴别力
- `pytest tests/ -q`：**597 passed**（原 591 + 新增 6）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success（37 文件）

---


**需求**：合并产出增加客户格式的 sheet，{ou} 由用户输入，用于 sheet 命名。

### 输出结构（合并后共 8 个 sheet）

| sheet | 状态 | 格式 |
|---|---|---|
| BS-期末数 / BS-年初数 | 保留 | OU 对比格式（便于逐家核对） |
| **{ou}-BS** | 新增 | 客户格式：第 9 行列标题「期末余额/年初余额」，两列都是合并数；数据从第 12 行开始 |
| **{ou}-PL** | 替换原对比表 | 客户格式：1-11 行表头，数据从 12 行开始；**合并数在 D 列，B/C（上月数/本月数）留空并隐藏** |
| **{ou}-销售费用 / {ou}-管理费用 / {ou}-研发费用** | 替换原对比表 | 同 PL 格式，明细项目取合并并集（含汇总行） |
| **{ou}-TB** | 替换原平铺表 | 客户格式：1-4 行表头（标题/公司与期间/两层列标题），数据从第 5 行开始；数据仍是各 OU 上下合并，「公司」列保留各自 OU |

客户格式表的表头区与客户报表一致：第 1-3 行标题/PRCGAAP(CNY)/本期，
第 6 行币种：CNY，第 7 行「公司={ou}（合并）」，期间自动取自源文件名
（不一致时取最多的并告警）。数值列套千分位格式。

### 实现

- `core/ali_report_merge.py`：新增 `extract_period`、客户格式构造函数
  （`build_client_bs` / `build_client_pl_fee` / `build_client_tb`）、
  TB 双层表头文字；写完後用 openpyxl 隐藏 B/C 列、套千分位
- `ui/ali_report_merge_tool.py`：新增「② 合并后 OU 编号（{ou}）」输入框（必填），
  界面步骤重编号为 ①→④
- 行并集对齐、小节标题行（如「流动资产」）所有 OU 都无值时留空（不写 0），与客户报表一致

### 真实数据验证（天猫校园 TT2，58 个 OU）

```
BS-期末数 / BS-年初数：82 行 × 60 列（保留）
TT2合并-BS：93 行 × 3 列（期末+年初并集）
TT2合并-PL：37 行 × 4 列
TT2合并-销售/管理/研发费用：22 / 32 / 32 行 × 4 列
TT2合并-TB：2331 行 × 16 列（表头 4 行 + 数据 2327 行）
```

- **{ou}-BS 数值 vs 对比表合并数**：164 项，差异 0
- **{ou}-PL D 列 vs 手工样板「合并数」**：26 项，差异 0
- PL/费用表 B/C 列全空 ✅；openpyxl 复核：B/C 隐藏仅在 PL 与三张费用表生效 ✅
- TB：表头 4 行文字逐项正确，数据从第 5 行开始，首行公司列为 CP9 ✅

**备份路径**：`backups/报表合并客户格式前`（20261224_172910）

**验证**：
- 更新 `tests/test_ali_report_merge.py` 既有用例适配新签名与新 sheet 名；
  新增 `TestClientFormat`（6 个）：客户 BS 结构与数值、PL D 列与 B/C 留空、
  B/C 隐藏仅在 PL/费用表、TB 结构（1-4 行表头/数据第 5 行/公司列保留）、
  期间行取自文件名、费用表命名带 {ou}
- **变异检验**：去掉 B/C 隐藏逻辑后测试立即失败，确认有鉴别力
- `pytest tests/ -q`：**591 passed**（原 584 + 新增 7）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success（37 文件）
- 界面冒烟：主窗口 10 工具正常，报表合并界面含 {ou} 输入框

---


**需求**：用户希望 git 生成的 Windows exe 文件名带版本号，方便下载后区分版本。

**改动**：`.github/workflows/build-windows.yml`

- 构建后新增一步重命名：`dist/XindongTool.exe` → `dist/AliTool-{版本}-windows.exe`
- 冒烟测试、artifact 上传路径、Release 附件路径同步改为新文件名
- artifact 名称也由 `XindongTool-{版本}-windows` 改为 `AliTool-{版本}-windows`

**为什么只重命名产物、不改 spec 的内部名**：
spec 里的 `name="XindongTool"` 还关联着安装目录（`XindongTool`）、
NSIS 的 `APP_EXE`、运行时临时目录（`XindongTool_Temp`）。
改那串会牵连多处配置，而用户要的只是**下载到的文件名**，
所以只在 CI 里重命名产物，内部名保持不变。

**不受影响的**：
- 本地 Windows 打包（`build.bat`）产物仍是 `dist\XindongTool.exe`
- NSIS 安装后的程序名仍是 `XindongTool.exe`

**文档**：`docs/交接文档.md` 补充「本地打包 vs CI 打包」两种产物的区别。

**备份路径**：`backups/Windows产物改名前`（20261224_170101）

**验证**：
- YAML 语法校验通过（9 个步骤，新增重命名步骤已插入正确位置）
- 用临时目录实测 `mv` + `test -s` 的重命名与冒烟逻辑，生成 `AliTool-1.1.0-windows.exe`
- `pytest tests/ -q`：584 passed（本次只改 CI 配置与文档，未动业务代码）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success

---


**需求来源**：用户需要把一个目录下各 OU（公司）的财务报表合并成一张总表。

### 功能说明

**入口**：侧边栏「阿里报表合并」（原「多表汇总合并」占位位）

**用法**：选源目录（放各 OU 的 `{OU编号}-{期间}.xlsx`）→ 选输出路径与文件名 → 开始合并。
**输出路径与命名由用户决定**。

### 各表合并方式

| 报表 | 取哪一列 | 合并方式 | 输出 sheet |
|---|---|---|---|
| BS 资产负债表 | 期末余额 | 横向合并 | BS-期末数 |
| BS 资产负债表 | 年初余额 | 横向合并 | BS-年初数 |
| PL 利润表 | 本年累计数 | 横向合并 | PL-本年累计数 |
| 销售费用 | 本年累计数 | 横向合并 | 销售费用-本年累计数 |
| 管理费用 | 本年累计数 | 横向合并 | 管理费用-本年累计数 |
| 研发费用 | 本年累计数 | 横向合并 | 研发费用-本年累计数 |
| TB 试算表 | — | **纵向合并**（上下拼接） | TB |

**横向合并的列结构**：`报表项目` → `合计数` → 各 OU（按编号字母序）。
合计数 = 各 OU 之和（含母公司本身）。
**行对齐按并集**：某 OU 独有的项目保留，其他 OU 留空（不填 0）。

### 实现

- 新增 `core/ali_report_merge.py`（引擎，零 UI 依赖）：
  金额解析（带千分位）、表头列动态定位（不写死列号）、
  行并集对齐、空 TB 跳过、列数不统一补齐
- 新增 `ui/ali_report_merge_tool.py`（界面）：
  源目录 + 输出路径选择、后台线程合并、进度条、日志区、支持拖入文件夹
- `ui/main_window.py`：注册工具（用原「多表汇总合并」占位位）
- PyInstaller spec 按目录打包，新模块自动包含，无需改配置

### 数据一致性验证（最关键）

与用户**手工制作的合并样板**逐格比对：

| 报表 | 比对项数 | 差异项数 |
|---|---|---|
| PL-本年累计数 | 1300 | **0** |
| BS-期末数 | 4130 | **0** |

合计数与各 OU 数值**全部一致**。
行数差异（我的 82 行 vs 样板 87 行）经查证是样板末尾手工加的
「按 OU 占比统计」区块（不在本次需求范围），报表项目本身完全一致。

### 真实数据实测

源目录 58 个 OU 文件（天猫校园 TT2 项目）：

```
BS-期末数: 82 行 × 60 列
BS-年初数: 82 行 × 60 列
PL-本年累计数: 26 行 × 60 列
销售费用-本年累计数: 11 行 × 60 列
管理费用-本年累计数: 21 行 × 60 列
研发费用-本年累计数: 21 行 × 60 列
TB: 2327 行 × 16 列
```

11 个 OU 的 TB 为空表（只有表头无数据），自动跳过并记警告，不影响合并。

**备份路径**：`backups/阿里报表合并功能前`（20261224_162508）

**验证**：
- 新增 `tests/test_ali_report_merge.py`（19 个）：
  金额解析（千分位/负数/中文逗号/空值/非数字）、OU 编号提取、
  表头列定位、源文件筛选（排除临时文件与已有合并报表）、
  横向合并与合计数、并集对齐、空 TB 跳过、空目录报错、
  输出含全部 sheet、同 OU 编号去重
- **变异检验**：把合计数改成不累加后，测试立即失败，确认有鉴别力
- `pytest tests/ -q`：**584 passed**（原 565 + 新增 19）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success（37 个文件）
- 界面冒烟：主窗口 10 个工具全部注册成功
- 与手工样板逐格比对：5430 个数值差异 0

---


**背景**：用户要求检查所有功能里是否还有「打标」字段，统一更替为「报表科目」。
上一轮已修合并汇总里的两处，这一轮**逐个功能点**核对并加防漏测试。

### 排查结果

| 功能 | 状态 | 说明 |
|---|---|---|
| ① 税务四费表 | ✅ 已兼容 | `filter_four_fees` / `build_tax_fee_report` 优先「报表科目」、回退「打标」 |
| ② 对方科目计算 | ✅ 已兼容 | `add_counterpart_account` 同样优先新列名 |
| ③ 按法人公司拆分/合并 | ✅ 已兼容 | 读入与改写都认新列名 |
| ④ 合并汇总引擎 | ✅ 已兼容 | 上一轮已加 `COLUMN_ALIASES` 统一列名 |
| ⑤ 凭证抽查自动映射 | ✅ 已兼容 | `core/utils.py` 关键字表里「一级科目」含「报表科目」「打标」 |
| ⑥ 分月分项损益表 | ✅ 已用新列名 | `tag_tbd` 行维度直接用「报表科目」 |

**结论：所有功能点都已跟上改名，未发现遗漏。**

排查过程中**用真实打标后数据**（8576 行，只有「报表科目」列）跑了全链路验证：

- 四费表：65 行（1233 行明细按 7 维度透视聚合，正常）
- 对方科目：列正常生成
- 拆分/合并：8576/8576 行，行数守恒
- 合并引擎：8576 行，含「报表科目」列
- 凭证抽查映射：一级科目 → 报表科目
- **金额守恒校验**：四项费用（销售/管理/研发/财务）原始明细与四费表小计
  **差异均为 0.00**

### 新增防漏测试 `tests/test_tag_column_consistency.py`（12 个）

把所有依赖这一列的功能点集中锁定，以后再漏改会立刻被发现：

- **四费表**：新旧列名都能生成、金额守恒（各费用小计 = 原始明细之和）
- **对方科目**：优先新列名、兼容旧列名
- **拆分/合并**：读懂新列名、按索引表改写、不残留旧列名
- **合并引擎**：旧列名归一化、新旧文件混合不报头警告
- **凭证抽查**：自动映射到「报表科目」（新）与「打标」（旧）
- **分月分项损益表**：行维度用新列名，且输出前必须统一改名

**一个测试用例的取舍**：最初曾断言 `tag_tbd` 里不能再出现「打标」，跑后发现
**引擎内部是有意保留「打标」作中间列的**（优先级：无据支出 > 研发费用 >
费用分类 > 报表科目），算完再 rename 成「报表科目」。所以测试改为锁定
「末尾必须 rename」，而不是禁止中间列。

**备份路径**：`backups/全功能打标列名排查前`（20261223_112541）

**验证**：
- `pytest tests/ -q`：**565 passed**（原 553 + 新增 12）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- 变异检验：去掉合并引擎的列名统一后，2 个测试立即失败，确认有鉴别力
- 真实数据端到端：8576 行全链路通过，金额守恒差异均为 0.00

---


**背景**：打标结果的「打标」列已改名为「报表科目」。排查发现合并汇总工具有两处没跟上改名，
会直接挡住用户：

### ① 四费表导出校验只认旧列名（会误报缺列）

`ui/tbd_merge_tool.py` 硬编码找「打标」列，而引擎 `build_tax_fee_report` 本身是兼容新旧列名的。
结果：用新版打标文件合并后点「导出税务四费表」，会弹窗说
「缺少必需列 ['打标']，无法生成税务四费表」——但数据完全没问题，引擎也能生成。

### ② 表头一致性检查把新旧列名当成不同列

旧文件（有「打标」）和新文件（有「报表科目」）一起合并，会误报「表头不一致」。

**改动内容**：

### ① 合并引擎：列名别名统一（`core/tbd_merge_engine.py`）

- 新增 `COLUMN_ALIASES = {"打标": "报表科目"}` 与 `normalize_columns()`
- 读入每个文件时统一列名（旧名改成新名），并在日志里说明改了什么
- 表头一致性检查用**规范化后**的列名比对，新旧版本文件混着合并不再误报
- 合并结果里统一用「报表科目」列，下游（四费表、对方科目）取值口径一致

### ② 四费表导出校验（`ui/tbd_merge_tool.py`）

- 校验改为优先认「报表科目」、兼容旧「打标」，两个都没有才报错
- 提示文案改得更准：「请确认 TBD 文件已完成打标，需含「报表科目」列」
- 界面文案同步：「已打标」→「已完成打标」；筛选提示里的「打标∈四费」→「报表科目∈四费」

### ③ 顺带修掉两个健壮性隐患（`core/tbd_tagger.py::build_tax_fee_report`）

排查过程中发现两个会直接抛英文异常的问题，一并修掉：

- **缺「专账段描述」列 → KeyError 崩溃**：合并汇总的数据来自用户自备的历次文件，
  不一定带这列。以前直接崩，现在缺列补空列
- **金额列是字符串 → pandas 3.x 透视报错**：合并引擎读 CSV 用 `dtype=str`，
  金额列会是字符串，与 `fill_value=0` 冲突。现在先转数值型再透视

**备份路径**：`backups/表头检查新旧列名替换前`（20261223_110050）

**验证**：
- 新增测试 `tests/test_tbd_merge.py::TestTagColumnCompatibility`（5 个）：
  新旧列名合并不报头警告、合并结果统一为新列名、取值不丢、
  全旧文件也归一化、真正的列差异仍要报出来
- 新增测试 `tests/test_tbd_merge_taxfee.py`（8 个）：
  界面校验认新旧两种列名、缺列要报、缺其他列要报、
  引擎与界面口径一致、缺「专账段描述」不崩、金额为字符串不崩
- **变异检验**：去掉引擎的列名统一后，4 个测试立即失败，确认有鉴别力
- `pytest tests/ -q`：**553 passed**（原 540 + 新增 13）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- 端到端验证：旧文件（打标列、CSV 字符串金额）+ 新文件（报表科目列）合并 →
  **无表头警告**、3 行数据、列名统一为「报表科目」、四费表正常生成 2 行

---


**背景**：用户要求「以后每次提交 git，版本号都要替换升级」。排查后发现项目里
版本号散在三处，其中**两处是手工硬编码的副本**，以前改版本要手工改三处，
漏一处就会出现「界面显示 1.0.2、安装包还是 1.0.1」或 Windows 与 macOS 版本不一致。

**改动内容**：

### ① 新增版本号升级脚本 `scripts/bump_version.py`

一次改齐三处，并保持 `installer.nsi` 的 UTF-8 BOM：

```bash
python3 scripts/bump_version.py            # 升修订号（1.0.1 → 1.0.2）
python3 scripts/bump_version.py --minor    # 升次版本号（1.0.1 → 1.1.0）
python3 scripts/bump_version.py --major    # 升主版本号（1.0.1 → 2.0.0）
python3 scripts/bump_version.py --dry-run  # 只预览不落盘
```

三处位置：
- `core/VERSION` —— **唯一真源**（界面显示、两个 spec 都从这里读）
- `core/version.py` 的 `FALLBACK_VERSION` —— 读不到 VERSION 文件时的回退值
- `installer.nsi` 的 `!define APP_VERSION` —— Windows 安装包版本

### ② Makefile 快捷命令

- `make bump`（升修订号，**提交前的标准动作**）、`make bump-minor`、`make bump-major`
- `make help` 里补充了说明

### ③ AGENTS.md 新增「版本号管理」章节

- 明确铁律：**每次提交 git 前必须先升级版本号**（与备份、CHANGELOG 并列）
- 写清升级级别怎么选：修 bug → 修订号；加功能 → 次版本号；大改/breaking → 主版本号
- 给出完整的提交顺序（备份 → 测试 → 升版本 → 写 CHANGELOG → 提交 + 打 tag + 推送）

### ④ 防漏测试 `tests/test_version_bump.py`（10 个）

- 版本号格式规范（三段式、单行）
- **三处版本号必须一致**（不一致就报错）
- 两个 spec 必须从 `core/VERSION` 读版本，不得硬编码
- 脚本行为：dry-run 不落盘、升修订/次/主版本都正确同步三处
- **变异检验**：故意把 NSIS 版本改歪后，测试立即失败，确认有鉴别力

### ⑤ 本次已升到 v1.0.2

`1.0.1` → `1.0.2`（修订号），三处已同步。

**备份路径**：`backups/版本号升级机制前`（20261215_111904）

**验证**：
- `pytest tests/ -q`：**540 passed**（原 530 + 新增 10）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- 实跑升级脚本：1.0.1 → 1.0.2，三处核对一致，`installer.nsi` BOM 保留完好
- 变异检验：故意把 NSIS 版本改成 1.0.0 后 `test_nsis_version_matches` 立即失败

---


**问题现象**：勾选「沿用上次」后，配比表输入框里显示的是
`/Users/xxx/.tbd_tagger/科目代码汇总表/xxx_20261215_075723.xlsx`——
既不是用户自己上传的原路径，文件名后面还多一串日期，看着像“文件被改到别处去了”。

**原因**：程序上传配比表时会把文件**复制一份**到 `~/.tbd_tagger/`（文件名带时间戳），
这是有意为之——留个快照，防止用户事后改了原文件导致程序静默用错数据。
但界面直接显示了这个副本路径，造成误解。

**改动内容**：

### ① 记忆记录补上原文件路径

- `core/tbd_config.py::remember_table()` 现在同时记两处路径：
  - `src_path`：用户上传的**原文件路径**（绝对路径），界面显示用
  - `saved_path`：记忆目录里的**副本路径**，程序实际读取用（保持原有设计不动）
- 界面上显示原路径，小字里仍说明沿用的是存档副本。

### ② 修复 `last_dir` 被冲掉的隐性 bug

- 老版本 `remember_table()` 直接 `cfg[kind] = rec`，把该类型的其他字段
  （特别是 `last_dir` 上次打开目录）整个覆盖掉了。
- 改成在原有字段基础上更新，`last_dir` 不再丢失。

### ③ 老配置自动迁移

- 2026-12-15 之前写的 `config.json` 没有 `src_path` 字段，
  现在启动时会自动用「原文件名 + 上次打开目录」反查原文件路径，
  找到就写回配置（下次不用再算），找不到就回退显示副本路径，不影响使用。

**备份路径**：`backups/配比表显示原路径前`（20261215_105308）

**验证**：
- 新增测试 `tests/test_tbd_config_source_path.py`（10 个）：
  记录原路径、存绝对路径、副本仍存记忆目录、config.json 持久化、
  老配置兼容读取、老配置自动迁移（找到/找不到/写回）、
  `last_dir` 不被冲掉、新上传同时记两处路径
- 新增测试 `tests/test_tbd_ratio_display.py`（6 个，Qt offscreen 跑真实界面）：
  沿用上次显示原路径、小字说明沿用、显示路径无时间戳后缀、
  **程序实际读取的仍是副本**（关键：只改显示不改读取）、
  老配置回退显示副本路径、取消勾选后仍显示原路径
- 变异检验：把界面改回旧行为（显示副本路径）后，3 个测试立即失败，确认测试有鉴别力
- `pytest tests/ -q`：**530 passed**（原 514 + 新增 16）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- 界面冒烟：上传后与勾选「沿用上次」后，输入框均显示原路径

---


**改动内容**：

### ① 清理过程文件（昨天界面改版任务遗留）

- 删除 `AI产出文件/temp/`（26 个文件，1.2M）：都是界面改版期间的验证脚本与截图
  （`spike_card*.py/png`、`verify_task*.py`、`verify_c1*.py`、`t4_fix_*.png` 等），
  一次性的过程产物，已无保留价值（规范定义 temp/ 为可随时清理的临时目录）
- 删除 `.superpowers/`（128K）：昨天 brainstorm 生成的临时 HTML 预览与服务器状态文件

### ② 文档归位到 `docs/`

原 `.context/` 目录不在 AGENTS.md 的项目结构里，里面的文件已分别归位：

| 原位置 | 新位置 | 说明 |
|---|---|---|
| `AI产出文件/docs/修复进度跟踪.md` | `docs/archive/P0P1P2修复进度跟踪-20261022.md` | 10 月那轮 P0/P1/P2 修复记录，当时 445 passed、现已 514 passed，已在文首标注归档说明 |
| `.context/mac打包方案.md` | `docs/archive/打包方案-旧版.md` | 旧打包方案，现行流程已改为 `scripts/build_mac.sh` |
| `.context/todo.md` | `docs/archive/凭证抽查恢复计划-202609.md` | 9 月恢复凭证抽查的计划，已执行完毕 |

- 删除空的 `AI产出文件/` 目录（其内容全部处理完毕）

### ③ `docs/README.md` 索引补全

原来漏索引、现在补齐：

- 补上遗漏的 `mac安装说明.md`（发给同事时要一起附的文档）
- 新增「设计与实现计划（superpowers/）」一节，索引 3 份设计/计划文档
- 归档区补上 3 份新归档文件及其过时原因

### ④ `AGENTS.md` 项目结构图与实际对齐

原结构图与代码现状有出入，已订正：

- `core/`：补上 `aging_engine.py` 系列、`error_handler.py`、`version.py`、`tbd_config.py`；
  更正 `tbd_app.py` → 实际已迁至 `ui/tbd_app_widget.py`
- `ui/`：补上 `aging_tool.py`、`_worker_base.py`
- `docs/`：补上 `superpowers/` 子目录、`mac安装说明.md`、`账龄分析使用说明.md`、`交接文档.md`
- `scripts/`：补上 `build_mac.sh`
- 补一句说明：侧边栏共 **10 个工具位**（其中「多表汇总合并」为占位未实现）

### ⑤ `docs/交接文档.md` 工具清单订正

- 工具数由「9 个」改为「**10 个**」
- 补上漏列的「⏳ 账龄分析」工具（`aging_tool → aging_engine`）
- 代码入口订正：`tbd_tool → tbd_app → tbd_tagger` → `tbd_tool → tbd_app_widget → tbd_tagger`

**备份路径**：`backups/整理项目文件夹前`（20261215_073548）

**验证**：
- `pytest tests/ -q`：514 passed
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success
- 本次只动文档与目录结构，未改任何业务代码

---


**改动内容**：
- 把 8 个工具文件里的全部 20 处裸 `QGroupBox(...)` 构造换成 Task 2 卡片工厂 `make_card(...)`，
  工具页从「灰色毛坯分组框」升级为「白底、圆角、带阴影的现代卡片」。
  具体分布：`journal_tool.py`（4）、`sample_tool.py`（3）、`tbd_app_widget.py`（4）、
  `tbd_merge_tool.py`（3）、`bankflow_tool.py`（2）、`rename_tool.py`（2）、
  `link_tool.py`（1）、`ali_journal_tool.py`（1）。
- 卡片标题里的编号前缀（`1️⃣` `①` 等）全部保留；仅去掉 `ali_journal_tool.py`
  的装饰性 emoji `📄`（与其余 7 个工具风格对齐）。
- 紧跟构造之后的原有代码（`QHBoxLayout(card)`、`setLayout(...)`、
  `setContentsMargins(12,10,12,10)` 等）**原封不动保留**：`make_card()` 不预装 layout，
  由调用方后续装上；显式边距会被 `CardGroupBox.showEvent` 清零（内边距统一由
  QSS 的 padding 控制，8 个工具视觉一致），留着的调用无害。
- 替换后 8 个文件里 `QGroupBox` 不再被使用，同步删掉了各自的 import，
  并在 `from core.theme import ...` 行追加 `make_card`
  （`journal_tool.py` / `tbd_app_widget.py` / `tbd_merge_tool.py` 原先没有顶层
  theme 导入，按字母序新增了一行）。
- 新增测试 `tests/test_theme.py::TestCardsAcrossTools`：
  ① 扫描 `ui/` 全目录确认无裸 `QGroupBox(` 构造（注释行豁免）；
  ② 实例化 `JournalTool`，断言全部分组框的 `objectName == "card"`。
  两条测试替换前验证过会变红（有鉴别力），替换后变绿。
- **不改**：`core/theme.py`、主按钮样式（Task 6）、灰色文字（Task 6）、
  `aging_tool.py`（tab 布局，不卡片化，Task 8）、`tbd_tool.py`（薄封装，本身无分组框）。
- **验证**：`pytest tests/ -q` 490 passed（基线 488 + 新增 2）；`ruff check .` 全绿；
  `mypy main.py core ui` 无问题；`grep -rn "QGroupBox(" ui/` 无残留。
  另用离屏渲染逐个切换 8 个工具页截图检查：每页卡片均为白底、有内容（非空白卡片），
  `journal_tool` 两个默认隐藏的列映射卡片显示后边距清零、子控件完整可见。

**备份路径**：`backups/任务5工具页卡片化/`（改动后快照，20261214_232429）

---

## 2026-12-14 界面改版 Task 4 审查修复：视口级联样式、主题退订泄漏、侧边栏底色

**改动内容**：
- **删除滚动区视口的内联样式**（`ui/main_window.py`）。原代码给视口设了
  `background: transparent`，但 Qt 的内联样式会**级联到全部后代**，把卡片、文件列表、
  表格的白底规则全部打掉——内容区与卡片同色，「浅灰底 + 白卡片浮起来」的改版核心视觉目标落空。
  实测删掉后 TBD 页卡片内列表恢复 `#ffffff`、内容区保持 `#f6f6f7`，两边都对。
- **修正主题回调退订写法**。原写法 `lambda cb=self._theme_changed_cb:` 在析构前把绑定方法
  捕获成默认参数，而 PySide6 绑定方法在宿主 C++ 对象析构后 `__eq__` 失效，
  `off_change` 的 `in list` 判 False，退订失败——每次创建/销毁 MainWindow 泄漏 2 个死回调
  （Task 3 刚修掉的同类泄漏）。改为与 `rename_tool.py` 一致的「调用时查属性」写法，
  实测构造 3 个 → 销毁 → 回调数回落到 0。
- **侧边栏外框改用调色板** `setAutoFillBackground(True)` + `setPalette(Window)`，
  去掉 `paintEvent` 自绘。自绘会完全跳过 QSS 绘制路径，以后想加边框/圆角都加不上。
  真正干扰调色板的是 `WA_StyledBackground` 属性（让框架走 QSS 绘制覆盖调色板），
  已去掉——不是原先注释说的「polish 冲掉」。
- 删除无消费者的死属性 `_theme_toolbar` 及其 `QToolBar` import（原注释说「删掉会连带改其他文件」，全仓 grep 无此引用）。
- `_apply_sidebar_style()` 去掉未使用的 `mode` 参数（次要色由 `get_subtle_color()` 自己查当前主题）。
- **修正侧边栏委托选中态的字宽计算**（I-4）：选中态的 QSS 画的是 `font-weight: 600` 的加粗字，
  加粗后字更宽；原来用普通字重的 `horizontalAdvance` 算「工具名占多宽」，
  算出来的名字右边界偏小，「（即将推出）」标注会画到名字上面（重叠）。
  改为选中态改用加粗字体的度量（`QFont.Weight.DemiBold`，与 QSS 的 600 对齐）。
- **测试重写**：原 `test_content_area_uses_root_background_rule` 断言「`#root` 规则生效」，
  但它的测法是**在整窗右下角采一个点**——那个点落在工具页的表格/斑马纹上，
  根本碰不到中央控件的底色，所以把 objectName 改成 `not_root` 也不会变红（无鉴别力）。
  改为：临时藏起中央控件的子控件，**直接量中央控件自己的底色**，
  并加一条自检测试断言「root 与 not_root 两种采样结果必须不同」。
  实测 `root` = `#f6f6f7`（确实是 `#root` 规则画的）、`not_root` = `#ff0000`（退回调色板）——
  证明 `#root` 规则**是生效的**，之前的结论（死规则）来自采样点选错。
  同时保留「视觉结果」测试（内容区浅灰底 + 卡片白底 + 视口无内联样式 +
  外框无 `WA_StyledBackground`），四个变异全部变红。
- **新增测试** `test_tool_registry_has_no_emoji`（I-1）：直接查 `_tools` 登记表的
  `name`/`icon` 字段——原测试只查渲染出来的文字，而 `icon` 字段根本没被引用，藏了 emoji 测不出来。
- **新增测试** `test_theme_callback_not_accumulated`（C-2 回归网）：
  反复构造 + 销毁主窗口，断言主题回调列表不增长。

**验证结果**：`pytest tests/ -q` **488 passed**（基线 482 + 新增 6）；
离屏 487 passed + 1 个 Task 1 已知遗留失败（`test_stylesheet_zebra_stripes_actually_visible`，
在 `f7fc0fb` 上同样失败，与本次改动无关）；ruff / mypy 干净。
变异验证 5/5 变红（not_root / 默认参数退订 / icon 塞 emoji / 视口内联 / WA_StyledBackground）；
回调泄漏复现脚本：构造 3 个 → 销毁 → 回调 0（修复前残留 3）。
视觉自查：TBD 页卡片内文件列表底色 `#ffffff`、内容区底色 `#f6f6f7`（暗色主题对应 `#1a1a1d` / `#0d0d0f`）。

**备份路径**：`backups/task4-审查修复前/`（已 `ls` 确认存在）

---

## 2026-12-14 界面改版 Task 4：主窗口改造（深色侧边栏 + 顶部标题区）

**改动内容**：这是界面改版里用户第一眼能看到的部分。原来顶部有一条大片空白
（工具栏只有右边一个主题下拉框），侧边栏是浅色的、内容区纯白，两块像两个产品拼在一起。
本轮把主窗口改成「石墨黑侧边栏 + 顶部标题区」：

- **`ui/main_window.py`**
  - `_ToolDef` 增加 `desc` 字段，10 条工具说明文案写在 `_tools` 列表里——
    这样**不用改任何工具界面文件**，保持「各工具只改一处」的原则。
  - 侧边栏：去掉 10 个 emoji 改纯文字；宽度 200 → 190；顶部加「心动tool」品牌字；
    「多表汇总合并」未推出，用次要色 + 「（即将推出）」小字标注。
  - 顶部新增标题区：左边是工具名（15pt 粗体）+ 一句话说明（9pt 次要色），
    右边是主题切换下拉框；原来的空 `QToolBar` 整个删掉（顶部那片空白就是这么来的）。
  - 切工具时标题区同步更新（`_on_tool_changed` 里加两行）。
  - `_apply_sidebar_style()` 改写：侧边栏底色不再用 `setStyleSheet()` 写死
    （那会盖掉 Task 1 写的 QSS 规则），现在只负责给未推出的工具重新上一次次要色
    （次要色随主题变化，切主题时要重刷；用空 QBrush 表示「交给 QSS 决定颜色」）。
  - 主题订阅加了 `destroyed` 自动退订，与工具页的写法保持一致。
- **`tests/test_theme.py`**：新增 `TestMainWindowLayout`、`TestMainWindowRootBackground`、
  `TestMainWindowSidebarStyle` 三个类共 10 条测试。

**三个实现上的坑（都是实测踩出来的，记下来免得以后重踩）**：

1. **QSS 的 `::item{color}` 优先级高于 `item.setForeground()`**。
   全局样式表里 `QListWidget#sidebar_list::item { color: ... }` 这条规则，
   会把逐项设的前景色盖掉——实测设了次要色的项照样渲染成侧边栏文字色，
   两项颜色完全一样（详见 `AI产出文件/scripts/probe_real_qss_foreground.py`）。
   所以「未推出的工具用次要色」**光靠 setForeground 是看不出来的**，
   本轮为此加了一个自定义委托 `_SidebarItemDelegate`：背景、选中底色、琥珀竖条
   仍然交给 QSS 画，文字自己用次要色画（位置按 QSS 的 padding 与焦点边距算，
   保证与普通项的文字起点完全对齐，实测都是 x=20.5）。

2. **中央控件必须设 `objectName="root"`**，Task 1 样式表里的
   `QWidget#root { background: {Window}; }` 才落空。这是审查员点名要确认的一条。
   但光设 objectName 还不够：滚动区的视口默认会刷自己的白色底，
   把 root 的浅灰底色挡住，内容区看上去还是一片白、白色卡片浮不起来。
   所以视口要设成透明（`scroll.viewport().setStyleSheet("background: transparent;")`），
   内容区底色才真的由 #root 规则画出来。

3. **侧边栏外框的底色不能用调色板设**。全局样式表只写了 `#sidebar_list` 的底色，
   品牌字所在的 `QFrame#sidebar` 没有规则，若不管它会继承应用底色（亮色是浅灰），
   而品牌字是白字——白字压浅灰等于看不见。试过用 `setPalette()` 设石墨黑，
   但窗口 `show()` 时 Qt 会重新 polish 控件把手动的调色板冲掉（实测又变回浅灰）。
   最后改成自己 `paintEvent` 画底色，不受 polish 影响，亮暗主题都稳。

**测试有效性验证**（临时改坏 → 变红 → 还原，7 个用例全部实测通过，
脚本见 `AI产出文件/scripts/verify_test_effectiveness.sh`）：
侧边栏加回 emoji → 变红；删掉某条工具的 desc → 变红；删掉标题更新代码 → 变红；
中央控件不设 root → 变红；给工作区写死内联白底 → 变红；
主题下拉框搬回工具栏 → 变红；侧边栏列表写内联底色 → 变红。

**验证结果**：`pytest tests/ -q` 482 passed（472 基线 + 新增 10）；
ruff 无告警；mypy 无告警（35 个文件）。
视觉自查脚本 `AI产出文件/scripts/verify_main_window_look.py` 全绿：
亮色内容区 #f6f6f7 / 侧边栏 #18181b / 未推出项文字 #71717a，
暗色内容区 #0d0d0f / 侧边栏 #121214。

**备份路径**：`backups/task4-主窗口侧边栏与标题区前/`

---

## 2026-12-14 界面改版 Task 3：主题回调退订修复（内存泄漏）

**改动内容**：上一轮给 RenameTool 加了主题订阅（`theme_manager.on_change`），
但 ThemeManager 只有订阅没有退订——工具页销毁后回调仍留在列表里，
审计人员反复打开/关闭工具页时回调无限累积（实测构造 5 次后回调数 0→5），
每次切主题都要遍历一堆死对象。本轮修复：
- **`core/theme.py`**：新增 `off_change()` 方法，按回调身份从订阅列表移除。
- **`ui/rename_tool.py`**：`__init__` 里用 `destroyed` 信号在控件销毁时自动退订
  （`destroyed` 对 `deleteLater()` 和父控件销毁都生效；回调里只做退订，
  不碰控件成员——destroyed 触发时控件已部分销毁）。
- **`tests/test_rename_tool.py`**：新增回归测试 `test_theme_callback_not_accumulated`，
  反复构造+销毁 3 次，断言回调数不增长；已验证鉴别力（去掉退订后测试变红）。
- `theme.py` 里 `_apply_effective()` 的 try/except 兜底保留：它负责
  「单个回调出错不打断主题切换」，退订负责「列表不无限增长」，两件事互补。

**验证**：`pytest tests/ -q` 472 passed；离屏 `QT_QPA_PLATFORM=offscreen` 下
471 passed + 1 个 Task 1 遗留失败（基线不变）；ruff / mypy 无新增告警。

**备份路径**：`backups/20261214_200841_Task3回调退订修复前/`

---

**改动内容**：代码审查发现 3 个 Important + 4 个 Minor，本轮修复：
- **`ui/rename_tool.py`（Important）**：上一轮把冲突行语义红换成主题色，但颜色是在渲染时
  求值一次写进单元格的，而这个工具不订阅主题变化——切到暗色后残留亮色的深红
  （#b42318 在暗底上对比度只有约 2.64:1，比原来的纯红 4.34:1 更差）。
  现在在 `__init__` 里订阅 `theme_manager.on_change`，新增 `_on_theme_changed()` 回调，
  切主题后把冲突行整行 3 列重新上色；顺手把 `get_state_colors()` 从循环里挪到循环外
  （原来每行冲突都重新读一次色板，Minor）。
- **`tests/test_link_tool.py`（新建，Important）**：`_populate_link_table()` 此前零测试覆盖，
  把写死前景色的那行加回去 pytest 仍全绿，而 Task 6 会大改 link_tool，风险高。
  新增测试断言链接单元格前景色为 NoBrush（继承态），谁写回 setForeground 谁就弄红它。
- **`tests/test_theme_populate.py`**：
  - （Important）像素断言从「精确等于 #fef3c7」改为逐通道 ±6 容差 + 命中数 > 100：
    离屏渲染（offscreen，CI/无显示器环境）会做颜色插值，实际渲出的是 #fef2c8 等
    近似色，精确匹配在离屏平台必红；改完后离屏下也绿，且 QSS 加 item 背景规则
    时仍会变红（鉴别力没丢）。
  - （Minor）删掉 `test_warn_bg_survives_stylesheet`：与 `tests/test_theme.py` 的正则版
    重复且更弱（只查一个色板、只查字面量）。
  - （Minor）新增 autouse fixture：每个测试后复原主题模式与全局样式表，
    不再让 DARK/样式表泄漏给后续测试。
  - 新增 `test_conflict_fg_refreshed_on_theme_switch`：亮色下填出冲突行 → 切暗色 →
    断言前景色变成暗色的 #f87171。
- **`CHANGELOG.md`（Minor）**：上一轮条目的备份路径写成
  `backups/Task3-修表格前景色写死/20261214_194850/`，实际目录里没有时间戳这层，已改正。

**测试有效性验证**（临时改坏 → 变红 → 还原，四条全部实测通过）：
去掉 on_change 订阅 → 语义红刷新测试红；加回 setForeground → link_tool 测试红；
像素断言改回精确匹配 @ 离屏 → 红；QSS 加 item 背景规则 → 像素测试红。

**验证结果**：`pytest tests/ -q` 471 passed（470 基线 + 新增 2 − 删除 1）；
`QT_QPA_PLATFORM=offscreen` 下 470 passed + 1 failed（仅已知的 Task 1 斑马纹遗留）；
ruff / mypy 均无告警。

**备份路径**：`backups/task3-审查修复前快照/`（改动前）、`backups/auto_20261214_200621/`（提交时自动）

---

## 2026-12-14 界面改版 Task 3：修复表格文字色写死的硬伤

**改动内容**：
- **`core/theme.py`**：删掉 `populate_table()` 里写死单元格前景色的那一行
  `item.setForeground(QColor(0, 0, 0) if not dark else QColor("#f0f0f0"))`，
  以及因此不再需要的 `dark` 变量赋值。改坏前的问题：亮色主题下加载完数据后切到暗色主题，
  表格里的字还是黑色，深色底上黑字完全看不见（审计人员会漏看数据）。
  现在文字色由 QSS 的 `QTableWidget { color: ... }` 统一接管，主题切换自动跟随。
- **`ui/link_tool.py`**：删掉外部链接表格里写死文字色的 `item.setForeground(get_text_color())`，
  同步从 import 中去掉不再使用的 `get_text_color`（保留 `PRIMARY_BUTTON_STYLE`，Task 6 才改）。
- **`ui/rename_tool.py`**：批量重命名预览表「冲突行」的语义红保留，但改用主题状态色
  `get_state_colors()["danger"][1]`（亮色 #b42318 / 暗色 #f87171），不再写死纯红 (255,0,0)。
- **`tests/test_theme_populate.py`**：新增 4 个测试——前景色不写死（2 个）、
  QSS 不得含 item 背景规则（1 个）、像素级验证 setBackground 的琥珀底真实可见（1 个）。
  三种改坏场景均实测变红（写死浅灰/黑色前景、QSS 加 item 背景规则）。

**验证结果**：`pytest tests/ -q` 470 passed（基线 466 + 新增 4）；ruff / mypy 均无告警。

**备份路径**：`backups/Task3-修表格前景色写死/`

## 2026-12-14 阿里TBD打标：拆分文件名去掉项目负责人前缀

**改动内容**：
- `core/tbd_splitter.py` 的文件名规则改为**不带项目负责人**：
  - 有索引表：`{法人公司代码}_{法人公司名称}_{期间}`，例：`AY3_浙江酷动优选网络科技有限公司_202611.csv`
  - 无索引表：`{公司代码}_{法人公司名称}_{期间}`（与有索引表时形式一致）
- **负责人仍然单独建文件夹存放**（`按公司拆分_CSV/李子慧/...`），只是不再写进文件名。
- 原因：负责人已经在文件夹一层体现，再塞进文件名属于重复；且负责人换岗改名时
  文件名会跟着变，改名前后两份底稿文件名不同，容易混淆。法人公司代码本身
  已能唯一标识一份底稿。

**备份路径**：`backups/文件名去掉负责人前缀`（20261214_165621）

**验证**：
- 更新测试 `tests/test_tbd_splitter.py::TestMergeByLegalEntity::test_filename_contains_manager_and_legal_entity`：
  断言文件名等于 `F001_甲方总公司_202513-4.csv` 且不含负责人（先失败再通过）
- `pytest tests/ -q`：**462 passed**
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success, no issues found in 35 source files
- 真实数据端到端验证（AY3/YB8/YC1 三家 8576 行）：
  产出 `按公司拆分_CSV/李子慧/AY3_浙江酷动优选网络科技有限公司_202611.csv`，
  **8576 行一行不差**（AY3 4348 + YB8 2134 + YC1 2094），
  日志「行数校验通过：产出合计 8576 行，与源数据一致」

---

## 2026-12-14 阿里TBD打标：拆分改为「按法人公司合并」，并加防丢数据两道保险

**改动内容**：

### ① 核心：支持按法人公司合并

之前「按法人公司拆分」是按**公司代码**分组的，AY3/YB8/YC1 三家被拆成三个文件，
无法直接交付给客户（客户要的是同一法人公司一份底稿）。现在改为：

- **传了索引表** → 按「**法人公司代码**」分组。同一法人公司代码下的各分公司
  （公司代码不同、法人代码相同）**合并进同一个文件**。
- **没传索引表** → 仍按「公司代码」分组，每家公司一个文件，**不合并**。

> 为什么不传索引表时不按「法人公司名称」合并：打标时「法人公司名称」是从
> 「公司描述」正则截取到"××有限公司"为止的，分公司会被截成母公司名
> （如"杭州XX有限公司上海分公司"和"杭州XX有限公司北京分公司"都截成"杭州XX有限公司"），
> 按它合并会把**两家不同法人公司错并到一起**。审计底稿宁可分开，也不能错并。

### ② 文件名规则

| 情况 | 文件名 |
|---|---|
| 传索引表 | `{法人公司代码}_{法人公司名称}_{期间}`<br>例：`AY3_浙江酷动优选网络科技有限公司_202611.csv` |
| 无索引表 | `{公司代码}_{法人公司名称}_{期间}`<br>例：`AY3_浙江酷动优选网络科技有限公司_202611.csv` |

（文件名不带项目负责人：负责人已单独建文件夹体现；传索引表时「法人公司名称」取
**母公司自己那一行**（公司代码 = 法人公司代码）的名称，不带"北京分公司"这类后缀）

### ③ 「法人公司名称」列按索引表改写（方案 B）

合并后数据里的「法人公司名称」列，**每行改成该行公司代码对应的索引表名称**。
例：AY3 行写"浙江酷动优选网络科技有限公司"，YB8 行写"…北京分公司"（若索引表如此填）。
原始「公司代码」列仍保留，可看出每行来自哪家。

### ④ 目录结构

```
输出目录/
├── 按公司拆分_CSV/{负责人}/{文件名}.csv
└── 按公司拆分_XLSX/{负责人}/{文件名}.xlsx
```

无索引表时不建负责人文件夹（无从得知负责人）。数据里**不插负责人列**。

### ⑤ 新增两道防丢数据保险（审计事故级隐患）

- **文件名重名检测**：拆分前先算出所有目标文件名，发现重名就**报错中止**，
  不再静默覆盖。早期版本同名直接覆盖，曾把 AY3/YB8/YC1 三家 8576 行
  的底稿压成 2094 行而不报错。
- **行数守恒校验**：拆分完后**重新读一遍产出文件数行**，与参与拆分的行数比对，
  不一致就报错中止。（校验基于实际落盘的行数，不是恒等式摆设。）

### ⑥ 界面

- 复选框文案改为：「按法人公司拆分/合并文件（上传索引表可把分公司合并到法人公司；不传则按公司代码拆）」
- **法人公司名称索引表改为可选**：勾选拆分后不再强制要求上传，没传就按公司代码拆

**备份路径**：`backups/按法人公司合并拆分`（20261214_163225）

**验证**：
- 新增测试 `tests/test_tbd_splitter.py::TestMergeByLegalEntity`（11 个）+ 2 个保险测试：
  同法人合并、不同法人分开、文件名含负责人、文件名用母公司名、
  法人公司名称列按索引表改写、保留公司代码列、行数守恒、
  无索引表按公司代码拆/文件名不带负责人/不建负责人文件夹、
  重名报错中止且不留半成品、丢数据时报行数校验失败
- `pytest tests/ -q`：**462 passed**（原 450 + 新增 12）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success, no issues found in 35 source files
- 真实数据端到端验证（AY3/YB8/YC1 三家 8576 行）：
  - 传索引表 → **1 个文件 8576 行**（三家齐全），日志「行数校验通过：产出合计 8576 行」
  - 无索引表 → 3 个文件 4348/2134/2094 行

---


**改动内容**：
- `core/tbd_splitter.py`（按法人公司拆分引擎）调整产出方式：
  - **不再往拆分后的数据里插入「项目负责人」列**。以前会把这一列塞到第一列，
    交付给对方时还得手动删；现在拆分文件的列与原始 TBD 完全一致。
  - **改为按项目负责人单独建文件夹存放**：同一负责人的多家公司文件放在同一个文件夹里，
    不同负责人分开。
- 目录结构变化（`{负责人}` 为索引表里的项目负责人）：

  ```
  输出目录/
  ├── 按公司拆分_CSV/{负责人}/{法人公司代码}_{法人公司名称}_{期间}.csv
  └── 按公司拆分_XLSX/{负责人}/{法人公司代码}_{法人公司名称}_{期间}.xlsx
  ```

  例：`按公司拆分_CSV/李子慧/AY3_浙江酷动优选网络科技有限公司_202611.csv`
- **文件名保持不变**（仍为「法人公司代码_法人公司名称_期间」）：
  负责人信息已经在文件夹一层体现，再塞进文件名属于重复；且负责人换岗改名时，
  文件名不变、只变文件夹，不会出现新旧文件名并存混淆的情况。
- **负责人文件夹名同样做消毒**（复用 `core/utils.py::safe_name`）：
  负责人姓名里若含 `/ : * ? " < > |` 或空格会被替换成 `_`，
  防止路径穿越把文件写到输出目录之外；负责人为空时用「未分配负责人」。
- 索引表的 4 个必需列不变（公司代码、法人公司代码、法人公司名称、项目负责人），
  **「项目负责人」列仍是必需的**——它现在用来决定文件放进哪个文件夹。

**备份路径**：`backups/拆分按负责人分文件夹`（20261214_153042）

**验证**：
- 新增测试 `tests/test_tbd_splitter.py::TestManagerFolder`（5 个）：
  文件落在负责人文件夹、同一负责人共用一个文件夹、不同负责人分开、
  文件夹名消毒、不再出现负责人列且首列恢复为原始 TBD 首列
- 同步更新既有测试（文件查找改为 `rglob` 递归查找，因为文件多了一层文件夹）
- `pytest tests/ -q`：**450 passed**（原 445 + 新增 5）
- `ruff check .`：All checks passed；`mypy main.py core ui`：Success, no issues found in 35 source files
- 真实数据端到端验证（`测试文件/` 下 AY3/YB8/YC1 三家公司 8576 行）：
  产出 `按公司拆分_CSV/李子慧/` 下 3 个 CSV 共 **8576 行，一行不差**，
  首列为原始的「公司代码」，无「项目负责人」列

---

## 2026-12-08 macOS 重新打包（共享 Python 环境 + 修复 macOS 14 兼容性）

**改动内容**：
- 打包环境从 `/usr/bin/python3`（3.9）改为 **Homebrew 系统 Python 3.15.2**（本机全机共享方案），
  运行依赖（PySide6 / pandas / numpy / openpyxl / pymysql / sqlalchemy / rapidfuzz）均已就位
- **修复关键兼容性问题**：Homebrew 编译 Python 时用的是当前 macOS SDK（本机 27.0），
  导致打包产物里 59 个 Python 标准库模块和 4 个 dylib 被标记为 `minos 26.0/27.0`。
  macOS 动态链接器会检查这个标记，在旧系统上加载直接报 “cannot be loaded”，应用根本起不来。
  在 `scripts/build_mac.sh` 新增「步骤 2.5 降低部署目标」：用 `vtool` 把产物内所有高于
  **macOS 14.0** 的部署目标统一降到 14.0（PySide6 6.12.1 官方轮子的下限），再重新签名。
  本次实际降级 112 个文件，降级后分布为 14.0×125 + 11.0×112，已无残留高版本标记
- **修复 bash 变量名解析 bug**：`$DMG_STAGE（` 和 `$ARCH，` 中变量名后紧跟全角标点，
  bash 会把全角字符当作变量名的一部分，导致脚本末尾报
  `DMG_STAGE：unbound variable`。改用 `${DMG_STAGE}` 明确界定变量名边界
- 同步更新 `Makefile`（删除 `make venv` 目标、改用系统 Python）、`start_mac.sh`
  （去掉已损坏的 `.venv-build` 分支）、`AGENTS.md`（写入共享环境约定）

**备份路径**：`backups/打包适配macOS14`（20261208_094018）

**验证**：
- PyInstaller 构建成功（PyInstaller 6.22.3 + Python 3.15.2）
- 签名校验通过（`codesign --verify --deep --strict`，ad-hoc 签名，arm64 单架构）
- 部署目标复核：产物内 Mach-O 全部为 14.0 / 11.0，无 26.0/27.0 残留
- 冒烟测试：真实窗口启动存活 12 秒，无崩溃报告
- DMG 全流程：挂载 DMG → 从内直接启动 → 存活 8 秒 → 正常卸载
- DMG 校验 VALID，zip 完整性无错误
- 产物内容核对：`core/` 下 16 个模块（aging_engine、bad_debt、db_connector、error_handler、
  journal_engine、link_engine、rename_engine、sample_engine、sheet_selector、tbd_* 系列、theme 等）
  与 `ui/` 下 11 个模块全部齐全；版本号 1.0.1（与 `core/VERSION` 一致）
- 项目测试：445 passed（系统 Python 3.15 环境下）
- 产物：`dist/心动tool-1.0.1-macOS-arm64.dmg`（135.4M）、`dist/心动tool-1.0.1-macOS-arm64.app.zip`（98.8M）
- **最低系统要求由 macOS 13 提升为 macOS 14 Sonoma**（因 PySide6 6.12.1 官方轮子要求 macOS 14+）

---


**改动内容**：
- 用 `/usr/bin/python3`（3.9，依赖齐全）跑 PyInstaller 重打 `dist/心动tool.app`
- 修复打包产物的签名问题：`.framework` 目录带 `com.apple.FinderInfo` 扩展属性导致
  codesign 报 "resource fork ... not allowed"，用 `xattr -cr` 递归清除后重签成功
- 产物验证：版本 1.0.1；含 unique_sheet_name（P0-4）、aging_engine、_worker_base、
  error_handler、core/version.py 等全部修复模块；冒烟测试启动存活 6 秒
- 打新分发包 `dist/心动tool-1.0.1-macOS-arm64-fixed.zip`（无扩展属性/.DS_Store，zip 完整性校验通过）

**注意**：`make build-mac` 用的 `.venv-build/bin/python` 软链仍指向已卸载的 Python 3.12，
本次是直接用 `/usr/bin/python3 -m PyInstaller xindongtool.spec` 打包，未走 make。
后续若要用 make，需先修 .venv-build 或改 Makefile 的 PYTHON 探测。

**备份路径**：无需（仅打包，未改源码；上一提交 `4cd154b` 已含全部代码）

**验证**：PyInstaller 构建成功；codesign 签名通过；.app 冒烟启动正常；
打包产物内确认含全部审计修复模块；分发 zip 无杂质、完整性 OK

---

## 2026-12-04 全项目审计修复：P0×6 + P1×11 + P2×12 共 29 条（数据灭失/静默错误/性能/安全）

**改动内容**（按优先级，每条均配测试）：

**P0 严重（数据灭失/静默错误）**
- P0-4 `core/utils.py` 新增 `unique_sheet_name()`：sheet 名截断 31 字后去重加序号；`ui/sample_tool.py` 凭证抽查分 sheet 保存改用它。原 bug：两个一级科目前 31 字相同→openpyxl 静默覆盖→抽样数据丢失
- P0-3 `core/tbd_app.py` 报表口径 `standard` 移到主线程预读，worker 不再跨线程读 `standard_combo` 控件（原可能打标口径静默取错）
- P0-5 新增 `tests/test_bankflow_matching_layers.py`：银行流水 L2（摘要精准）/L7b（N:M 汇总）/L8反向 三层补 9 个测试，经变异检验确认有效
- P0-6 `core/bankflow_engine.py` 把最大余数法 `allocate` 提取为模块级纯函数 `largest_remainder_allocate()`，新增 `tests/test_allocate.py` 10 个非整除/极小值/大额/高精度参数化护栏
- P0-7 `core/bankflow_engine.py` 修 16 处 B023 闭包捕获循环变量（默认参数绑定）；实测跨月配对不受影响
- P0-8 新增 `tests/test_tbd_splitter.py`：`split_by_company` 7 个行为测试（防串户、行数守恒、未匹配告警、文件名消毒、缺列报错、负责人列）

**P1 高（卡死/崩溃/性能）**
- P1-1 新增 `ui/_worker_base.py` 通用后台线程基类；link/rename/bankflow/ali_journal 四工具耗时操作移出主线程
- P1-2 `ui/journal_tool.py` 批量填充下拉框加 `blockSignals` + 300ms 防抖，消除 N+1 次全量重算
- P1-3 **性能根因** `core/utils.py` 表头识别加 `nrows`：`smart_header_row` 5.41s→0.09s、`find_best_sheet`(8 sheet) 53.42s→0.29s
- P1-4 `ui/link_tool.py` 删除业务逻辑里的 `processEvents()`（防事件重入触发破坏性写入）
- P1-5 `ui/tbd_merge_tool.py` `_MergeBridge` 删除持有控件的 `_log`、bridge 加 parent、传文件快照
- P1-6 `ui/aging_tool.py` 事件过滤器配对移除、AgingWorker 不设 parent 防双重删除
- P1-7 `core/utils.py` 新增 `write_dataframe_atomic()`/`write_sheets_atomic()`（临时文件+os.replace）；`core/tbd_splitter.py` 输出改原子写；`WorkerSignals` 加 parent
- P1-8 `core/db_connector.py` 加 `read_timeout=60`；`ui/sample_tool.py` SQL 只选已映射列、DB_LOAD_LIMIT 降至 2 万、查询入后台线程
- P1-9 `tests/test_db_connector.py` 补 query/list_tables/密码转义/表名防注入 18 个测试
- P1-10 `core/journal_engine.py` 新增唯一凭证号撞号检测 `get_voucher_collisions()`（只提示不改写，交用户判断）
- P1-11 新增 `tests/test_theme_populate.py`：`populate_table` 金额列空串/千分位/None/非数值 8 个测试

**P2 中（安全/配置/架构/文档）**
- P2-1 `core/tbd_tagger.py` 输出路径用 `safe_name` 消毒，修板块名含 `/` 逃出输出目录
- P2-2 `ui/sample_tool.py` 勾选「保存密码」弹明文存储确认框
- P2-3 `core/tbd_config.py` 配比表记忆目录只留最近 5 份，防敏感数据无限堆积
- P2-4 新增 `core/error_handler.py` 全局异常兜底+日志，接入 `main.py`
- P2-5 xlsx 导出统一走原子写+公式注入防护（journal/ali_journal 单表、sample/bankflow 多表）
- P2-6 版本号统一：spec 读 `core/VERSION`，NSIS 默认 1.0.1（保持 UTF-8 BOM）
- P2-7 新增 `requirements.lock` 固定依赖版本
- P2-8 `pyproject.toml` 配覆盖率门槛（fail_under=60，不强制加 addopts 避免无 pytest-cov 时报错）
- P2-9 新增 `tests/conftest.py` 统一 qapp fixture，删除 12 个文件重复定义
- P2-10 新增 `core/version.py`；`core/tbd_app.py`（界面）迁至 `ui/tbd_app_widget.py`，core/ 引擎层不再含业务 UI
- P2-11 文档测试数字改为「以实测为准」（AGENTS.md/交接文档）
- P2-12 `core/bankflow_engine.py` 全局警告抑制改 IO 边界局部抑制

**另**：修复子代理引入的 18 个 mypy 类型告警 + bankflow 4 个历史告警（mypy 现 0 错误）

**为什么要做**：全面审计发现数据灭失级缺陷（丢宏/备份覆盖/串户）与静默错误（口径错/sheet 覆盖）直接威胁审计底稿可靠性，且性能根因使大文件不可用

**备份路径**：`backups/P0修复前_20261022`

**验证**：全套测试 **445 passed**（修复前 306，新增 139 个）；ruff **0 错误**（修复前 19）；mypy **0 错误**（修复前 4+子代理 18）。性能实测：表头识别 5.41s→0.09s、多 sheet 选表 53.42s→0.29s。关键测试均经变异检验确认能捕获回归

---

## 2026-10-21 修复 pandas 3.x 下控制字符漏清洗；构建环境固定 Python 3.12；macOS 打包（含账龄分析新功能）

**改动内容**：
- `core/utils.py`：`strip_illegal_excel_chars` 改用 `pd.api.types.is_string_dtype` 判断字符串列（原 `dtype == object` 写法在 pandas 3.x 下漏判——新版 `read_csv` 默认返回 StringDtype），修复含控制字符的 CSV 导出 xlsx 时 openpyxl 报错「xx cannot be used in worksheets」；与同文件 `sanitize_csv_cells` 写法对齐，旧版 pandas 行为不变
- `Makefile`：`PYTHON` 变量固定优先用 `/opt/homebrew/bin/python3.12`——Python 3.14 + PySide6 6.12 存在原生崩溃（UI 测试一跑 QApplication 即 Abort trap 6），3.12 下 306 个测试全部通过
- `start_mac.sh`：启动优先级改为 `.venv-build`（依赖最全）→ Python 3.12 → 系统 3.9 → 兜底 python3，避免误用会崩溃的 3.14 环境
- `scripts/backup.sh`：排除规则补充 `.venv`/`.venv-*`/`.mypy_cache`/`.ruff_cache`/`*.app`/`.DS_Store`——此前备份曾因复制 1.5G 虚拟环境而超时中断（生成不完整备份），且 `.实验_icloud` 里的旧打包 .app 被带进备份导致目录臃肿
- macOS 重新打包：`dist/心动tool.app` 含账龄分析等全部最新功能

**为什么要做**：账龄分析新功能开发后需要重新打包交付；打包前跑测试发现 2 个环境问题（备份脚本中断、3.14 崩溃）和 1 个真实兼容性 bug，一并处理

**备份路径**：`backups/修复控制字符清洗兼容pandas3`

**验证**：Python 3.12 环境全套测试 306 个 PASS（修复后含 `test_csv_control_chars_stripped`，修复前该用例在 pandas 3.x 下必失败）；改动文件 ruff 0 告警；mypy 仅 bankflow 4 条历史告警未新增；备份脚本重跑成功（86 文件 / 1.0M）

---

## 2026-10-19 新增账龄分析工具（Excel拖放、应收应付一站式）

**改动内容**：
- `core/aging_types.py`：数据类与三套无缺口区间预设（通用/短账龄/长账龄）
- `core/aging_engine.py`：列识别、严格输入校验、严格FIFO与最早发生日双算法，按公司×科目×往来单位×币种分组，反向余额以负数分档并标注，勾稽表核对期初+净发生、分档合计与账面期末
- `core/bad_debt.py`：仅正常借方应收类测算；0%与未设置区分，未知账龄与未设置率列示“待评估金额”，应付/预付/反向列示“不适用自动计提”
- `core/aging_sampler.py`：规则函证选样，应收应付均适用；规则叠加保留全部理由；覆盖率按公司×币种绝对余额计算；跨公司同名单位按完整组键独立处理
- `core/aging_export.py`：8 sheet底稿导出（明细/汇总/未结明细/勾稽/坏账测算/函证选样/选样覆盖/参数），全部单元格文本化防公式注入，临时文件+原子替换
- `ui/aging_tool.py`：4页签配置（数据与列映射、计算参数、区间与坏账率、函证选样规则），表头行可调，切换工作表即重读；7个结果预览表（预览1000行）；后台线程计算且任务中禁止加载/关闭；导出走文件对话框防覆盖原文件；区间和坏账率预设保存/载入（QStandardPaths）
- `ui/main_window.py`：侧边栏新增「⏳ 账龄分析」入口
- `tests/`：新增47个TDD用例（引擎22 + 审计规则10 + UI 15）
- `docs/superpowers/plans/2026-10-12-aging-analysis.md`、`docs/账龄分析使用说明.md`

**关键决策**（与用户对齐）：
1. 双算法：严格FIFO（默认，逐笔冲销）+ 最早发生日（简化估算）
2. 仅Excel；应收应付均支持，函证选样也覆盖应付
3. 一站式：账龄 + 坏账测算 + 函证选样 + 覆盖率
4. 反向余额保留在账龄分档并以负数表示，红冲/异常列标注；期初未提供原始日期时归入“账龄未知”
5. 引擎+UI一体交付

**算法说明**：账龄规则为独立审计实务实现，未与鼎信诺系统对照验证；导出含勾稽表和未结明细，可逐笔追溯。

**备份路径**：`backups/aging-source-before-20261019`

**验证**：全套测试 306 个 PASS（含账龄新增47个）；新增模块 ruff 0 告警、mypy 0 告警（bankflow 4条历史告警未新增）；端到端期初+发生场景：勾稽差额0，未结明细追溯到来源行；UI拖放→计算→导出→回读xlsx金额守恒。

---


## 2026-10-12 凭证抽查：xlsx 按工作表名关键词（序时账/TBD）自动选 sheet

**改动内容**：
- `core/utils.py`：`find_best_sheet` 新增可选参数 `name_keywords`——非空时优先按 sheet 名匹配（① 精确等于关键词，去首尾空格、大小写不敏感；② sheet 名包含关键词），无命中回退到原有表头关键词打分；未传时行为与旧版完全一致（银行流水/序时帐/重命名等共用工具不受影响）；新增内部函数 `_match_sheet_by_name`
- `ui/sample_tool.py`：`_on_load_file` 选择 xlsx/xls/xlsm 时传入 `name_keywords=["序时账", "TBD"]`，自动选中首个命中的工作表并加载（用户仍可手动切换下拉框）
- `tests/test_sheet_selector.py` 新增 `TestFindBestSheetByNameKeywords` 6 个用例（精确命中、包含命中 T2H-TBD、大小写不敏感、精确优先于包含、无命中回退打分、不传关键词行为不变）

**为什么要做**：常青树账套 xlsx 第一个 sheet 是「资产负债表」，旧逻辑按表头打分虽能选对但依赖数据格式；按工作表名关键词（序时账/TBD）优先更直接、更稳定

**备份路径**：`backups/manual_20261012_135316`

**验证**：全量测试 225 个用例通过（含新增 6 个）；常青树真实文件 UI 冒烟：自动选中「序时账」并加载 43,482 行

## 2026-10-12 两端抽样：新增排序口径「正负分开取」（正数最大N笔 + 负数最小N笔）

**改动内容**：
- `core/sample_engine.py` `ExtremeRule` 新增 `value_mode` 参数：
  - `abs`（默认，现状）：按净额绝对值取两端
  - `signed`（正负分开取）：最大端=净额为正的行中最大前N笔；最小端=净额为负的行中最小（最负）前N笔；**某方向不足N笔时全取该方向，不混入另一方向**（净额为0的行已在预处理剔除）
- `build_sample_rule` 透传 `value_mode`；顺带修复两端数量之和超总行数时 top/bottom 重叠可能产生重复行的问题（按原始行索引去重）
- `ui/sample_tool.py` 两端抽样面板新增「排序口径」二选一：按净额绝对值（默认）/正负分开取（正数最大N笔 + 负数最小N笔，不足全取）
- `tests/test_sample_engine.py` 新增 `TestExtremeSignedMode` 7 个用例（最小端选最负、abs 默认不变、红冲行稳定进最小端、负数不足不拿正数凑数、无负数时最小端为空、重叠去重、build 透传）

**为什么要做**：用户以常青树账套实测发现差异——贷方余额类科目（专项储备等）红冲行净额为负，绝对值口径下落在中间段两端都抽不到。用户明确需求为「正数最大的N笔 + 负数最小的N笔」，两方向各自独立取数。用常青树真实数据（专项储备_安全费用，98 行，其中负数仅 10 行）实测：负数端=全部 10 笔（6 笔计提 + 4 笔红冲，含此前绝对值口径漏掉的 0413/0238/0214 三笔红冲），正数端=最大 20 笔正数，无小正数混入

**备份路径**：`backups/manual_20261012_132154`（初版带符号口径）、`backups/manual_20261012_133439`（改为正负分开取前）

**验证**：全量测试 219 个用例通过（含新增 7 个）；常青树真实数据实测通过

## 2026-09-23 统一对方科目口径（打标 / 对方科目工具 / 凭证抽查）并恢复被覆盖的统一逻辑

**改动内容**：
- 发现中午会话将统一对方科目逻辑覆盖（打标不再产出对方科目、引擎丢失金额子组等），从 `backups/凭证抽查对方科目一级科目/` 恢复：
  - `core/journal_engine.py`：金额子组→摘要子组→整张凭证三级规则、组 key 不含日期、精确度优先 auto_map_columns、StringDtype 消毒兼容；
  - `core/tbd_tagger.py`：`add_counterpart_account` 共用函数（公司代码分组、报表科目优先、末列输出）、CSV 打标、EXCEL_MAX_ROWS 超行数降级、输出列改名"报表科目"；
  - `core/tbd_app.py` / `core/tbd_splitter.py` / `ui/ali_journal_tool.py`：CSV 支持、统一口径接入。
- `core/sample_engine.py`：凭证抽查对方科目接入统一口径——原始"对方科目"列存在时直接带出；否则走 `add_counterpart_account`（与打标/对方科目工具完全一致），计算仍在过滤/抽样前的完整数据上进行。
- `ui/sample_tool.py`：恢复 `DB_LOAD_LIMIT`（数据库预览 10 万行上限），保留 WHERE 过滤能力，二者兼容。
- `core/VERSION` → 1.0.1；保留中午会话的分层抽样与 WHERE 能力。

**验证**：`python3 -m pytest tests/ -q`，212 个用例通过；ruff 无新增问题；端到端验证三条路径（打标 / 独立工具 / 凭证抽查）对同一份数据输出逐行一致（含两公司同号凭证互不污染）；重新打包 `dist/心动tool.app`。

---

## 2026-09-23 恢复 9 月 15 日凭证抽查基线并调整对方科目

**改动内容**：
- 从 `backups/manual_20260915_144056/` 恢复 `core/sample_engine.py`、`ui/sample_tool.py` 与 `tests/test_sample_engine.py` 的 9 月 15 日凭证抽查基线。
- `core/utils.py` 最小补回该基线依赖的统一自动映射器：按字段优先级与关键字精确度认领列，同一列不重复映射。
- `core/sample_engine.py` 对方科目改为：原始“对方科目”列直接带出；否则按用户映射且存在的“一级科目列”计算；未映射时回退按科目名称计算。
- `core/theme.py` 补回恢复后界面依赖的只读表格复制支持，避免导入凭证抽查界面失败。

**验证**：`python3 -m pytest tests/test_sample_engine.py tests/test_utils.py -q`，66 个用例通过；offscreen 凭证抽查 UI 与统一映射冒烟测试通过。

**备份路径**：`backups/恢复9月15日凭证抽查基线`

---

## 2026-09-23 恢复凭证抽查分层抽样

**改动内容**：
- `core/sample_engine.py`：从已验证备份恢复 `StratifiedRule`、宽容金额解析、按层预览和 `stratified` 规则工厂注册；支持最多五层区间、层外排除、重叠不重复、随机或每层大额优先，以及一级科目分组。
- `ui/sample_tool.py`：恢复“分层抽样”规则选项、五层金额参数、两种抽取方式、300ms 防抖预览和执行参数接线。
- `tests/test_sample_engine.py`：恢复分层规则的区间、边界、重叠、分组、预览和工厂回归覆盖。
- 保留原始对方科目优先级逻辑，未用备份覆盖当前对方科目改动。

**验证**：`python3 -m pytest tests/test_sample_engine.py -q`，45 个用例通过；offscreen UI 冒烟测试通过。

**备份路径**：`backups/恢复凭证抽查分层抽样`

---

## 2026-09-23 凭证抽查：原始对方科目优先

**改动内容**：
- `core/sample_engine.py`：原始数据包含“对方科目”列时，抽查底稿直接带出该列；未包含时，优先按用户映射且存在的“一级科目列”计算，未映射一级科目时兼容按科目名称计算。
- `tests/test_sample_engine.py`：新增原始对方科目优先、无原始列时按一级科目计算的回归测试。

**验证**：`python3 -m pytest tests/test_sample_engine.py -q`，40 个用例通过。

**备份路径**：`backups/凭证抽查原始对方科目优先`

---

## 2026-08-31 新增交接文档

**改动内容**：
- 新建 `docs/交接文档.md`：面向下一任接手人的完整交接（项目概述、快速上手、当前状态快照、阿里TBD打标改造后行为、本阶段 8 个 commit 变更史、环境注意事项、待办事项、关键文件索引）
- 更新 `docs/README.md` 文档索引，加入交接文档条目
- 备份路径：`backups/交接文档`（20260831_085142）

**验证**：纯文档新增，不影响代码；最后一次代码验证 165 测试全绿（commit 25d9d87）

---

## 2026-08-19 项目文件整理与归档

**改动内容**：
- 审阅 `docs/` 全部文档，判断有效性：
  - `docs/2025-08-04-audit-toolbox-design.md`（早期设计）已过时 → 归档
  - `docs/2025-08-04-audit-toolbox-plan.md`（Phase 1 实现计划）已过时 → 归档
  - `项目开发历史.md`（英文 git 历史导出，与 `git log` 冗余且非中文）→ 归档
  - `docs/审计应对措施.md`（代码审计应对）仍有效 → 保留在 `docs/` 根目录
- 新建 `docs/archive/`，将上述 3 个过时文档移入
- 删除空目录 `XindongTool_Temp/`
- 新建 `docs/README.md`：文档索引，标明哪些有效、哪些已归档
- 新建 `CHANGELOG.md`：本文件，开启中文更改日志机制
- 更新 `AGENTS.md`：新增「更改日志与备份」章节，更新项目结构与文档引用

**备份路径**：`backups/20260817_整理docs/`
**验证**：`make test` 未执行（本次仅移动文档与新增说明文件，无代码逻辑变更）

---

<!-- 历史条目（归档前）请查阅 backups/ 或 git log，英文提交历史见 docs/archive/项目开发历史.md -->
