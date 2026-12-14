"""应用改名后「名称一致性」的防回归测试。

背景：项目名称从「心动tool」改为「审计九部小工具」。改名涉及多个地方：
界面标题、侧边栏品牌字、macOS 应用显示名、错误日志目录、打包产物名。
如果只改界面不改日志目录/打包脚本，就会出现「界面写着新名字、日志落在旧目录」
的割裂状况。这个测试把各处名称集中锁定，防止以后再改漏。

这里只锁定「用户可见的名称」与「日志目录」，不校验打包脚本里的变量
（那属于构建期，另有打包流程验证）。
"""
from __future__ import annotations

from pathlib import Path

# 项目根目录（tests/ 的上一级）
ROOT = Path(__file__).resolve().parent.parent

# 新名称
APP_NAME = "审计九部小工具"
# 旧名称，改名后不应再出现在代码与配置里（历史文档、CHANGELOG 除外）
OLD_NAME = "心动tool"


class TestAppName:
    """应用名统一为「审计九部小工具」"""

    def test_main_py_application_name(self):
        """main.py 里 QApplication 的应用名应为新名称"""
        text = (ROOT / "main.py").read_text(encoding="utf-8")
        assert f'setApplicationName("{APP_NAME}")' in text, \
            f"main.py 的 setApplicationName 应为 {APP_NAME}"

    def test_main_window_title(self):
        """主窗口标题应为新名称"""
        text = (ROOT / "ui" / "main_window.py").read_text(encoding="utf-8")
        assert f'setWindowTitle("{APP_NAME}")' in text, \
            f"主窗口标题应为 {APP_NAME}"

    def test_sidebar_brand_label(self):
        """侧边栏品牌字应为新名称"""
        text = (ROOT / "ui" / "main_window.py").read_text(encoding="utf-8")
        assert f'QLabel("{APP_NAME}")' in text, \
            f"侧边栏品牌字应为 {APP_NAME}"

    def test_error_log_directory_uses_new_name(self):
        """错误日志目录应改为新名称（否则旧日志目录会一直留空、新目录找不到）"""
        text = (ROOT / "core" / "error_handler.py").read_text(encoding="utf-8")
        assert f'"Logs", "{APP_NAME}"' in text or f'"{APP_NAME}"' in text, \
            f"错误日志目录应为 {APP_NAME}"

    def test_no_old_name_in_source_files(self):
        """代码与构建脚本里不应再出现旧名称（历史文档不在此列）"""
        # 只检查会被打包/运行的文件：源码、构建脚本、配置
        targets = [
            ROOT / "main.py",
            ROOT / "core" / "error_handler.py",
            ROOT / "ui" / "main_window.py",
            ROOT / "scripts" / "build_mac.sh",
            ROOT / "xindongtool.spec",
            ROOT / "xindongtool_onefile.spec",
            ROOT / "installer.nsi",
            ROOT / "Makefile",
            ROOT / "start_mac.sh",
        ]
        offenders = []
        for path in targets:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if OLD_NAME in text:
                offenders.append(path.name)
        assert not offenders, f"这些文件里还残留旧名称「{OLD_NAME}」: {offenders}"

    def test_bundle_display_name(self):
        """macOS App 的显示名应为新名称（安装后访达里显示的就是它）"""
        for spec_name in ("xindongtool.spec", "xindongtool_onefile.spec"):
            text = (ROOT / spec_name).read_text(encoding="utf-8")
            assert f'"CFBundleDisplayName": "{APP_NAME}"' in text, \
                f"{spec_name} 的 CFBundleDisplayName 应为 {APP_NAME}"

    def test_build_script_output_names(self):
        """打包脚本产出的 .app / .dmg / .zip 应带新名称"""
        text = (ROOT / "scripts" / "build_mac.sh").read_text(encoding="utf-8")
        assert f'APP_NAME="{APP_NAME}.app"' in text, \
            "打包脚本的 APP_NAME 应为新名称"
        assert f'DMG_NAME="{APP_NAME}-' in text, \
            "打包脚本的 DMG 名应为新名称"
        assert f'ZIP_NAME="{APP_NAME}-' in text, \
            "打包脚本的 ZIP 名应为新名称"
