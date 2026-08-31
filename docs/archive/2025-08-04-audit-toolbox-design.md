# 审计工具箱 (Audit Toolbox) — 设计文档

> 版本: 1.0.0 · 日期: 2025-08-04 · 状态: 设计中

---

## 1. 概述

一套面向审计工作场景的 macOS 桌面工具集，基于 Python + PySide6 构建，提供统一的图形化入口，整合 6 个审计常用工具。

### 1.1 工具清单

| # | 工具名称 | 说明 | 状态 |
|---|---------|------|------|
| 1 | 批量修改文件名 | 关键字替换 / 对照表导入批量重命名 | Phase 1 — 首发 |
| 2 | 序时帐处理 | TBD（后续设计） | 规划中 |
| 3 | 多表汇总合并 | 同一工作簿内多表合并，整合自 excel-merger | 规划中 |
| 4 | 多簿汇总合并 | 多个工作簿合并，整合自 excel-merger | 规划中 |
| 5 | 银行流水核对 | TBD（后续设计） | 规划中 |
| 6 | 外部链接提取替换 | 提取并替换文件夹中 xlsx 文件的外部链接 | 规划中 |

### 1.2 技术栈

- **语言**: Python 3.10+
- **GUI 框架**: PySide6 (Qt 6 for Python)
- **Excel 处理**: openpyxl, pandas（复用 excel-merger 已有能力）
- **打包分发**: py2app 或 PyInstaller → .app bundle

---

## 2. 系统架构

### 2.1 整体结构

```
audit-toolbox/
├── main.py                      # 应用入口
├── requirements.txt             # 依赖
├── ui/
│   ├── __init__.py
│   ├── main_window.py           # 主窗口（侧边栏导航 + QStackedWidget）
│   ├── rename_tool.py           # 工具1: 批量修改文件名
│   ├── journal_tool.py          # 工具2: 序时帐处理（占位）
│   ├── sheet_merge_tool.py      # 工具3: 多表合并
│   ├── book_merge_tool.py       # 工具4: 多簿合并
│   ├── bank_recon_tool.py       # 工具5: 银行流水核对（占位）
│   └── link_tool.py             # 工具6: 外部链接提取替换（占位）
├── core/
│   ├── __init__.py
│   ├── file_utils.py            # 通用文件操作
│   ├── rename_engine.py         # 批量重命名核心引擎
│   └── logger.py                # 结构化日志
├── excel-merger/                # 已有项目，被工具3/4引用
│   └── core/...
├── resources/
│   └── icons/                   # 工具图标
├── tests/
│   └── ...
└── docs/
    └── ...
```

### 2.2 主窗口布局

```
┌────────────┬──────────────────────────────────────┐
│            │                                      │
│  侧边栏     │           工作区                      │
│  (200px)   │    (QStackedWidget，根据选中工具切换)    │
│            │                                      │
│  ├ 批量改名 │                                      │
│  ├ 序时帐   │                                      │
│  ├ 多表合并 │                                      │
│  ├ 多簿合并 │                                      │
│  ├ 流水核对 │                                      │
│  └ 链接替换 │                                      │
│            │                                      │
└────────────┴──────────────────────────────────────┘
```

- **侧边栏**: QListWidget，每个工具有图标+名称，选中高亮
- **工作区**: QStackedWidget，切换时保留各工具的状态
- **底部状态栏**: 显示当前工具名称、操作状态

---

## 3. 工具 1：批量修改文件名 — 详细设计

### 3.1 功能概述

提供两种模式批量修改文件名：
- **模式 A — 关键字替换**: 查找文件名中的指定文字并替换
- **模式 B — 对照表导入**: 导入 Excel/CSV 对照表，按映射关系批量改名

### 3.2 界面布局

```
┌──────────────────────────────────────────────────┐
│  📁 [文件夹路径___________________] [选择文件夹]     │
│  📊 文件数: 128  子文件夹: 5  ☐ 包含子文件夹        │
├──────────────────────────────────────────────────┤
│  [关键字替换]  [对照表导入]                          │ ← QTabWidget
│                                                    │
│  模式A:                                             │
│  查找: [_____________]  替换为: [______________]     │
│  ☐ 仅替换首次出现    匹配到 12 个文件                 │
│                                                    │
│  模式B:                                             │
│  📎 [拖拽或选择对照表文件 .xlsx/.csv]                 │
│  原文件名列: [下拉选择列]  新文件名列: [下拉选择列]    │
│  共 50 条记录，匹配 42 个文件，8 条未匹配              │
├──────────────────────────────────────────────────┤
│  预览:                                              │
│  ┌──────────────────────────────────────────────┐  │
│  │ 状态 │ 原文件名              │ 新文件名        │  │
│  │ ✅   │ 001_审计2023.pdf      │ 001_审计2024.pdf│  │
│  │ ⚠️   │ 002_report.pdf       │ (未匹配)       │  │
│  │ ❌   │ 003_file.pdf         │ 已存在.pdf(冲突) │  │
│  └──────────────────────────────────────────────┘  │
│                                                    │
│  [🔄 预览]  [▶ 执行重命名]  进度: ████████░░ 80%    │
└──────────────────────────────────────────────────┘
```

### 3.3 核心逻辑 — RenameEngine

```python
class RenameEngine:
    """批量重命名引擎，纯逻辑，不依赖 UI"""

    def scan_folder(self, path: str, include_subfolders: bool) -> list[FileInfo]:
        """扫描文件夹，返回文件列表"""

    def preview_keyword_replace(
        self, files: list[FileInfo], find: str, replace: str, first_only: bool
    ) -> list[RenamePreviewItem]:
        """关键字替换模式预览"""

    def preview_table_replace(
        self, files: list[FileInfo], mapping: dict[str, str]
    ) -> list[RenamePreviewItem]:
        """对照表模式预览"""

    def execute(self, items: list[RenamePreviewItem]) -> RenameResult:
        """执行重命名，返回结果（成功/失败/跳过）"""
```

#### 数据结构

```python
@dataclass
class FileInfo:
    full_path: str       # 完整路径
    filename: str        # 文件名（含扩展名）
    is_dir: bool         # 是否目录

@dataclass
class RenamePreviewItem:
    status: str          # "ok" | "unmatched" | "conflict" | "unchanged"
    old_name: str
    new_name: str
    old_path: str
    new_path: str

@dataclass
class RenameResult:
    total: int
    success: int
    failed: int
    skipped: int
    errors: list[str]
```

### 3.4 冲突处理策略

当目标文件名已存在时：
- 默认标记为 ❌ 冲突，在预览中展示
- 提供选项：「覆盖」「跳过」「自动添加序号后缀(_1, _2...)」

### 3.5 对照表导入逻辑

1. 用户选择 .xlsx 或 .csv 文件
2. 自动读取，解析列头
3. 用户通过下拉框指定「原文件名列」和「新文件名列」
4. 引擎构建映射字典 `{old_name: new_name}`
5. 匹配文件列表，生成预览
6. 未匹配的记录列出明细，用户可选择忽略或导出为 CSV

### 3.6 错误处理

| 场景 | 处理方式 |
|------|---------|
| 无权限读取文件夹 | 弹出错误提示 |
| 目标文件名包含非法字符 (/ : * ? " < > \|) | 预览中标记 ❌，提示原因 |
| 文件正在被其他程序占用 | 执行时跳过，记录到错误列表 |
| 对照表文件格式无法解析 | 弹出错误提示，说明支持格式 |
| 对照表原文件名列有空值 | 预览时跳过空值行，给出警告计数 |

### 3.7 状态标识

| 图标 | 含义 |
|------|------|
| ✅ | 可正常重命名 |
| ⚠️ | 对照表中未匹配到该文件 |
| ❌ | 冲突（目标已存在）或文件名非法 |
| ➖ | 未发生变化（查找文字未匹配到） |

---

## 4. 与 excel-merger 的整合策略

- 将 excel-merger 项目整体移至 `audit-toolbox/excel-merger/` 目录下
- 工具 3、4 的 UI 层重新实现（适配审计工具箱的侧边栏模式），但直接引用 `excel-merger/core/` 的业务逻辑
- excel-merger 的独立入口保留，也可以独立运行

---

## 5. 开发阶段

| Phase | 内容 | 预估 |
|-------|------|------|
| Phase 1 | 主窗口框架 + 工具1（批量修改文件名） | 首发 |
| Phase 2 | 工具3（多表合并）+ 工具4（多簿合并） | 整合 excel-merger |
| Phase 3 | 工具2（序时帐处理） | 待设计 |
| Phase 4 | 工具5（银行流水核对） | 待设计 |
| Phase 5 | 工具6（外部链接提取替换） | 待设计 |
| Phase 6 | 打包 .app、测试、文档 | 收尾 |

---

## 6. 非功能性需求

- 支持 macOS 深色/浅色主题自动切换
- 窗口最小尺寸 900×600，可自由缩放
- 操作日志可导出为 .txt
- 所有文件操作均为「预览 → 确认 → 执行」三段式，避免误操作
