# 更改日志（CHANGELOG）

> 本文件用中文记录每次代码/文档改动的日期、内容与备份路径，便于交接与回滚。
> 规则见 `AGENTS.md`「更改日志与备份」章节。**最新条目写在最上面**。

---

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
