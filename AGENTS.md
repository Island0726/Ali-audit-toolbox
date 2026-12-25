# 审计九部小工具 — 项目协作规范

> 面向 AI 助手与开发者的项目级工作规范。开始任何工作前，请先通读本文件。

---

## 铁律（违反即返工，无例外）

### 铁律一：所有回复必须使用中文

无论用户使用什么语言提问，**所有面向用户的回复、说明、总结一律使用简体中文**。
包括但不限于：任务汇报、代码解释、问题答复、PR/提交说明、文档撰写。

### 铁律二：所有代码必须使用中文注释，且注释简单易懂

- 项目内**所有代码**（`core/`、`ui/`、`tests/`、`scripts/`、构建脚本等）的注释一律使用中文。
- 注释必须**简单、直白、口语化**，让不懂业务细节的交接人一眼看懂「这段代码在做什么、为什么这么做」。
- 推荐注释示例：
  - `# 表头行识别：得分最高的行作为表头`（解释意图）
  - `# 过滤掉自己账户，避免出现「明细科目 == 对方科目」`（解释原因）
  - `# CSV 用 gbk 编码读取失败时，依次尝试其他编码`（解释兜底逻辑）
- 禁止只写变量名式注释（如 `# 循环`、`# 赋值`）；文档字符串（docstring）也要用中文说明函数用途、参数与返回值。
- 新写代码必须带中文注释；修改他人代码时，涉及逻辑变更的地方要同步补充/更新中文注释。

---

## 项目简介

**审计九部小工具** 是一套面向**审计工作场景**的桌面工具集，主要功能是对**被审计单位的序时帐（会计日记账）**进行提取、处理、核对、抽查等加工，同时包含银行流水核对、凭证抽查、文件批量重命名等常用审计小工具。

- 最初只做 macOS 版本，后因全部门使用需求，增加了 **Windows 打包**（单文件 EXE + NSIS 安装包）。
- 界面为中文，所有工具名称、按钮、提示均使用中文。
- 变更记录见 `CHANGELOG.md`（中文），完整提交历史用 `git log` 查看；早期设计与实现计划已归档至 `docs/archive/`（详见 `docs/README.md`）。
## 技术栈

| 项 | 内容 |
|---|---|
| 语言 | Python ≥ 3.9 |
| GUI | PySide6 (Qt 6) |
| 数据处理 | pandas、numpy、openpyxl（读写 Excel）、rapidfuzz（模糊匹配） |
| 数据库 | MySQL（pymysql + SQLAlchemy），用于直接从数据库读取序时帐 |
| 测试 | pytest（数量以 `pytest tests/ -q` 实测为准，不写死） |
| 质量 | ruff（lint）、mypy（类型检查） |
| 打包 | PyInstaller（macOS `.app` / Windows 单 EXE）+ NSIS（Windows 安装包）+ GitHub Actions |

## 项目结构

```
├── main.py                  # 程序入口：创建 QApplication、加载主窗口
├── core/                    # 纯逻辑层：所有引擎，零 UI 依赖（可独立测试）
│   ├── journal_engine.py    # 序时帐处理引擎（列识别、科目层级、对方科目匹配）
│   ├── bankflow_engine.py   # 银行流水核对引擎（多级递进匹配）
│   ├── link_engine.py       # 外部链接提取与替换引擎（ZIP+XML 层处理）
│   ├── rename_engine.py     # 批量重命名引擎（关键字替换 / 对照表）
│   ├── sample_engine.py     # 凭证抽查引擎（科目过滤 + 多种抽样规则）
│   ├── aging_engine.py / aging_sampler.py / aging_export.py
│   │                        # 账龄分析（往来款分档、坏账测算、抽样推荐）
│   ├── ali_report_merge.py  # 阿里报表汇总（各 OU 报表横向/纵向汇总）
│   ├── tbd_app_widget 对应的引擎：
│   │   tbd_tagger.py        # 阿里TBD 打标（报表科目口径、对方科目、四费表）
│   │   tbd_splitter.py      # 阿里TBD 按法人公司拆分/合并（含行数守恒校验）
│   │   tbd_merge_engine.py  # 阿里TBD 合并汇总
│   │   tbd_config.py        # 配比表记忆（「沿用上次」）
│   ├── db_connector.py      # MySQL 连接器（SQLAlchemy）
│   ├── theme.py             # 亮色/暗色/跟随系统 主题管理 + make_card 卡片工厂
│   ├── utils.py             # 公共函数：表头识别、sheet 选择、CSV 编码兜底
│   ├── error_handler.py     # 全局异常兜底 + 日志（~/Library/Logs/审计九部小工具/）
│   ├── version.py           # 版本号统一（读 core/VERSION）
│   └── sheet_selector.py    # 工作表选择小部件（也可视为 UI 层组件）
├── ui/                      # 界面层：每个工具一个文件，只做界面与交互
│   ├── main_window.py       # 主窗口：侧边栏导航 + 工作区 + 主题切换 + 拖放分发
│   ├── rename_tool.py       # 批量修改文件名
│   ├── journal_tool.py      # 序时帐处理
│   ├── aging_tool.py        # 账龄分析
│   ├── ali_report_merge_tool.py  # 阿里报表汇总
│   ├── tbd_tool.py / tbd_app_widget.py
│   │                        # 阿里TBD打标（薄封装 + 实现界面）
│   ├── ali_journal_tool.py  # 阿里TBD对方科目
│   ├── tbd_merge_tool.py    # 阿里TBD合并汇总
│   ├── sample_tool.py       # 凭证抽查
│   ├── bankflow_tool.py     # 银行流水核对
│   ├── link_tool.py         # 外部链接提取替换
│   └── _worker_base.py      # 后台线程工作基类（各工具共用）
├── tests/                   # pytest 测试，按引擎/工具分文件
├── scripts/backup.sh        # 备份脚本（改动前运行，生成 backups/ 快照）
├── scripts/bump_version.py  # 版本号升级脚本（三处同步，提交前必须跑）
├── scripts/build_mac.sh     # macOS 一键打包（含 macOS 14 部署目标降级 + 签名）
├── docs/                    # 文档目录，索引见 docs/README.md
│   ├── README.md            # 文档索引：哪些有效、哪些已归档
│   ├── 交接文档.md          # 接手人必读：现状、快速上手、待办
│   ├── mac安装说明.md       # macOS 安装/使用/卸载说明
│   ├── 账龄分析使用说明.md  # 账龄分析工具使用说明
│   ├── 审计应对措施.md      # 代码审计 22 条发现及应对（持续更新）
│   ├── superpowers/         # AI 辅助开发的设计文档与实施计划（specs/ + plans/）
│   └── archive/             # 历史归档（早期设计/计划/旧打包方案，勿删勿引用）
├── resources/icons/         # 图标资源
├── backups/                 # 自动备份目录（勿手工修改）
├── CHANGELOG.md             # 中文更改日志（每次改动必须更新）
├── Makefile                 # macOS 侧构建命令
├── build.bat                # Windows 一键打包脚本（ASCII，避免编码问题）
├── installer.nsi            # Windows NSIS 安装包脚本（UTF-8 带 BOM）
├── xindongtool.spec         # macOS PyInstaller 配置（onedir）
├── xindongtool_onefile.spec # Windows PyInstaller 配置（单文件 EXE）
└── start_mac.sh             # macOS 启动脚本（自动选择已装依赖的 Python）
```

> **主窗口侧边栏共 10 个工具**，全部已实现。

## 架构约定（重要）

1. **分层原则**：业务逻辑一律放 `core/`（引擎层），**禁止在 UI 文件里写复杂业务逻辑**。UI 只负责：收集输入 → 调引擎 → 展示结果。引擎保持"零 UI 依赖"，方便 pytest 直接测试。
2. **新增工具步骤**：
   - 在 `core/` 写引擎（纯函数/类，不 import PySide6）；
   - 在 `ui/` 写工具界面类，提供 `status_message = Signal(str)` 信号；如支持拖放加载文件，实现 `handle_dropped_file(path)`；
   - 在 `ui/main_window.py` 的 `MainWindow._tools` 列表注册（名称、图标、widget 类）；
   - 在 `tests/` 补充引擎测试与必要的界面测试；
   - 如涉及打包，检查 PyInstaller spec 的隐藏导入/数据文件。
3. **文件读取统一走 `core/utils.py`**：Excel/CSV 编码兜底、智能表头识别、sheet 自动选择，避免各工具重复实现。
4. **表头识别**：序时帐/银行流水/TBD 表格常有多行标题，用 `smart_header_row` / `detect_tbd_header_row` 自动定位表头行，不要写死 `header=0`。
5. **列名映射**：序时帐列名各企业不统一，用关键词表（如"日期/凭证/借/贷/科目"）自动匹配，不要写死列名。
6. **主题适配**：界面颜色要适配亮色/暗色主题（`core/theme.py`），表格文字颜色不要硬编码，用 `theme_manager.current_effective()` 判断后取值。
7. **密码处理**：数据库密码输入框为安全字段（不可复制、不可明文查看），保存密码需用户显式勾选。

## 常用命令

> **环境约定（本机全局）**：所有项目共用 Homebrew 的系统 Python `/opt/homebrew/bin/python3`（3.15.2），
> **不要在本项目里新建虚拟环境**。依赖已全部装在系统 Python 里（PySide6、pandas、numpy、openpyxl、
> rapidfuzz、SQLAlchemy、PyMySQL、pytest、ruff、mypy、PyInstaller 等），
> 直接 `python3 main.py` 即可运行。缺包就执行
> `/opt/homebrew/bin/python3 -m pip install 包名`，装完全机立即可用。
> 完整规则见全局说明文件的「共享 Python 环境规范」一节。

```bash
# 安装依赖（装到系统 Python，不要新建 venv）
/opt/homebrew/bin/python3 -m pip install -r requirements.txt          # 运行依赖
/opt/homebrew/bin/python3 -m pip install -r requirements-dev.txt      # 开发依赖（含 -r requirements.txt）

# 运行程序（macOS）
./start_mac.sh
/opt/homebrew/bin/python3 main.py

# 测试 / 检查
make test          # pytest tests/ -v（等价: python3 -m pytest tests/ -v）
make lint          # ruff check .
make typecheck     # mypy main.py core ui

# macOS 打包（PyInstaller → .app）
make build-mac

# Windows 打包（在 Windows 机器上）
# 双击 build.bat，或手动执行:
#   python -m PyInstaller xindongtool_onefile.spec --noconfirm
#   makensis /DAPP_VERSION=1.0.0 installer.nsi   （生成 NSIS 安装包）
```

## 更改日志与备份（每次改动必须执行）

1. **改动前先备份**：任何代码/文档改动前，先运行 `bash scripts/backup.sh [版本名]`，
   在 `backups/YYYYMMDD_HHMMSS/` 生成当前代码快照（脚本自动排除 .git、backups 等）。
2. **改动后记日志**：在 `CHANGELOG.md` **最顶部**追加一条中文记录，必须包含三要素：
   - 日期（YYYY-MM-DD）
   - 改动内容（做了什么、为什么，简单易懂）
   - 备份路径（本次改动对应的备份目录，如 `backups/20260817_整理docs/`）
3. **备份用于回滚**：出问题时用 `cp -r backups/<目录>/* ./` 恢复；备份目录已在
   `.gitignore` 中不入库，位置由 CHANGELOG.md 记录，便于交接人找到。
4. **测试验证**：改动涉及代码逻辑时，提交前运行 `make test`，并在 CHANGELOG 条目中注明验证结果。

## 开发与提交规范

1. **提交信息**：用中文，遵循 `type(scope): 说明` 格式，如 `feat(journal): 支持对方科目按摘要分组匹配`、`fix: 修复暗色主题下表格文字不可见`。
2. **测试**：引擎改动必须同步更新/新增测试，提交前运行 `make test` 确保全绿。
3. **质量检查**：提交前运行 `make lint` 与 `make typecheck`，消除新增告警（不强制整改历史遗留告警）。
4. **备份与日志**：每次改动**必须**先备份再记入 `CHANGELOG.md`（不再是可选步骤），见上方「更改日志与备份」章节。
5. **版本号升级**：**每次提交 git 前必须先升级版本号**（见下方「版本号管理」章节）。
6. **不要提交**：`.venv*`、`build/`、`dist/`、`__pycache__/`、缓存目录等（已配置 `.gitignore`）。
7. **Windows 兼容**：
   - 打包脚本（`.bat`、`.nsi`、`.spec` 中路径）保持 **ASCII**，避免 Windows 控制台/批处理中文乱码；界面中文正常保留在 Python 代码中。
   - `installer.nsi` 必须保持 **UTF-8 带 BOM**，否则中文乱码。
   - 文件路径/目录名不要依赖大小写敏感（Windows 不区分）。
8. **跨平台路径**：使用 `os.path` / `pathlib` 处理路径，不要硬编码 `/` 或 `\` 分隔符。

## 版本号管理

### 铁律：每次提交 git 前必须先升级版本号

版本号升级是**提交的前置步骤**，与备份、CHANGELOG 并列。

### 版本号唯一真源：`core/VERSION`

但项目里还有两处**手工硬编码**的副本，改版本时必须一起改：
`core/version.py` 的 `FALLBACK_VERSION`、`installer.nsi` 的 `!define APP_VERSION`。

**不要手工改这三个地方**，用脚本一次改齐（脚本会同步改这三处，并保持 NSIS 的 UTF-8 BOM）：

```bash
# 升修订号（日常提交用这个）：1.0.1 → 1.0.2
python3 scripts/bump_version.py

# 升次版本号（加了新功能）：1.0.1 → 1.1.0
python3 scripts/bump_version.py --minor

# 升主版本号（大改，有 breaking change）：1.0.1 → 2.0.0
python3 scripts/bump_version.py --major

# 先预览会改成什么（不落盘）
python3 scripts/bump_version.py --dry-run
```

### 升级级别怎么选

| 级别 | 什么时候用 | 例子 |
|---|---|---|
| 修订号（patch，默认） | 修 bug、改界面文案、小调整 | 修一个显示 bug → 1.0.2 |
| 次版本号（minor） | 加了新功能、新工具 | 新增「账龄分析」→ 1.1.0 |
| 主版本号（major） | 大改，输出格式/用法有 breaking change | 拆分产出格式整体重做 → 2.0.0 |

### 提交时的完整顺序

```bash
# 1. 备份
bash scripts/backup.sh [版本名]

# 2. 改代码、跑测试
make test && make lint && make typecheck

# 3. 升级版本号
python3 scripts/bump_version.py

# 4. 写 CHANGELOG（顶部追加，注明新版本号）

# 5. 提交 + 打标签
git add -A && git commit -m "feat(xxx): 说明（v1.0.2）"
git tag -a v1.0.2 -m "v1.0.2 说明"
git push origin main --follow-tags
```

### 防漏机制

`tests/test_version_bump.py` 会检查三处版本号是否一致、格式是否规范、脚本能否正确升级。
**提交前跑 `make test`，如果版本号没改，这个测试会失败并提醒你。**


## 数据与安全注意事项

- 本工具处理的是**被审计单位财务数据**，涉及敏感信息（凭证、金额、数据库账号密码）。
- 代码中**不得硬编码任何真实数据库账号密码**；测试数据一律用内存构造或 `tests/` 内的虚构数据。
- 数据库配置通过 `QSettings` 持久化时，密码字段需用户显式勾选"保存密码"才写入。
