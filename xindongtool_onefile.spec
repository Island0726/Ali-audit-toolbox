# -*- mode: python ; coding: utf-8 -*-
"""审计九部小工具 PyInstaller 构建配置。

用法:
  Windows:  pyinstaller xindongtool.spec --noconfirm   (生成 dist/XindongTool/ onedir 目录)
  macOS:    pyinstaller xindongtool.spec --noconfirm   (生成 dist/审计九部小工具.app/)

之后用 installer.nsi (Windows) 或 create-dmg (macOS) 封装为单文件安装包。

注意: exe/目录名使用 ASCII（XindongTool），避免 Windows 命令行/批处理的中文编码问题；
      macOS .app 名与界面显示名仍为中文（审计九部小工具）。
"""
import sys
from pathlib import Path

# 版本号统一读 core/VERSION，避免 spec / NSIS / 代码三处不一致
APP_VERSION = Path('core/VERSION').read_text(encoding='utf-8').strip()

block_cipher = None

# 剔除本项目用不到的 Qt 模块，可显著减小包体（预计减少 30-40MB）
EXCLUDES = [
    "tkinter",
    # QML / Quick 全家桶（本项目只用 QtWidgets）
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQmlModels",
    "PySide6.QtQmlWorkerScript",
    "PySide6.QtVirtualKeyboard",
    # Web / PDF / 3D / 图表 / 多媒体（均未使用）
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtDataVisualization",
    "PySide6.QtSql",
    "PySide6.QtTest",
]

# 数据库驱动（PyMySQL 显式导入，SQLAlchemy 方言由 hooks-contrib 自动收集）
HIDDEN_IMPORTS = [
    "pymysql",
]

# 自定义图标（可选）:
#   Windows: 准备 resources/icons/app.ico
#   macOS:   准备 resources/icons/app.icns
# 放入后取消下面两行注释并填写路径
ICON = None  # "resources/icons/app.ico"
ICON_MAC = None  # "resources/icons/app.icns"

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    # 必须打包源代码文件，否则打包后找不到 core/ 和 ui/ 目录
    datas=[
        ("core", "core"),
        ("ui", "ui"),
    ],
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="XindongTool",          # 单 exe 文件
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,              # 窗口模式，无黑框
    icon=ICON,
    onefile=True,               # **单文件模式**
    runtime_tmpdir="XindongTool_Temp",
)

if sys.platform == "darwin":
    # macOS 单文件模式：生成 .app bundle
    app = BUNDLE(
        exe,
        name="审计九部小工具.app",
        icon=ICON_MAC,
        bundle_identifier="com.island.xindong-tool",
        info_plist={
            "CFBundleDisplayName": "审计九部小工具",
            "CFBundleShortVersionString": APP_VERSION,
            "NSHighResolutionCapable": True,
        },
    )
