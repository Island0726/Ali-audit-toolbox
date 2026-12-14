# 更改日志（CHANGELOG）

> 本文件用中文记录每次代码/文档改动的日期、内容与备份路径，便于交接与回滚。
> 规则见 `AGENTS.md`「更改日志与备份」章节。**最新条目写在最上面**。

---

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
