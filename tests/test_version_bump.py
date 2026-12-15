"""版本号升级机制：每次提交前必须同步升级版本号。

背景：项目版本号统一放在 `core/VERSION`（唯一真源），但历史上还有两处
**手工硬编码**的副本：
  - `core/version.py` 的 `FALLBACK_VERSION`（读不到 VERSION 时的回退值）
  - `installer.nsi` 的 `!define APP_VERSION`（Windows 安装包版本）

改版本时漏掉任何一处，就会出现「界面显示 1.0.2、安装包还是 1.0.1」，
或者 Windows 装的版本和 macOS 不一致的情况。

本测试锁定：
1. 版本号格式与递增规则正确；
2. 三处版本号始终一致；
3. 升级脚本能正确改这三处；
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "core" / "VERSION"
VERSION_PY = ROOT / "core" / "version.py"
NSI_FILE = ROOT / "installer.nsi"
BUMP_SCRIPT = ROOT / "scripts" / "bump_version.py"

# 版本号格式：主版本.次版本.修订号（都是非负整数）
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def read_version() -> str:
    """读当前版本号"""
    return VERSION_FILE.read_text(encoding="utf-8").strip()


def parse_version(v: str) -> tuple[int, int, int]:
    """把版本号拆成三元组"""
    parts = v.split(".")
    assert len(parts) == 3, f"版本号应是三段式: {v}"
    return int(parts[0]), int(parts[1]), int(parts[2])


class TestVersionFormat:
    """版本号格式规范"""

    def test_version_file_format(self):
        """core/VERSION 应是三段式数字"""
        v = read_version()
        assert VERSION_RE.match(v), f"版本号格式不对: {v}（应为 x.y.z）"

    def test_version_file_has_no_extra_content(self):
        """VERSION 文件里不应有多余内容（允许结尾一个换行）"""
        raw = VERSION_FILE.read_text(encoding="utf-8")
        assert raw.strip() == read_version(), "VERSION 文件不应有多余字符"
        # 最多一个结尾换行，不能有多行
        assert len(raw.strip().splitlines()) == 1, "VERSION 文件只能有一行"


class TestVersionsInSync:
    """三处版本号必须一致"""

    def test_fallback_version_matches(self):
        """core/version.py 的回退版本应与 core/VERSION 一致"""
        text = VERSION_PY.read_text(encoding="utf-8")
        m = re.search(r'FALLBACK_VERSION\s*=\s*"([^"]+)"', text)
        assert m, "core/version.py 里应能找到 FALLBACK_VERSION"
        assert m.group(1) == read_version(), (
            f"回退版本 {m.group(1)} 与 core/VERSION {read_version()} 不一致"
        )

    def test_nsis_version_matches(self):
        """installer.nsi 的 APP_VERSION 应与 core/VERSION 一致"""
        raw = NSI_FILE.read_bytes()
        # NSIS 必须是 UTF-8 带 BOM，否则中文乱码
        assert raw.startswith(b"\xef\xbb\xbf"), "installer.nsi 必须保持 UTF-8 带 BOM"
        text = raw.decode("utf-8-sig")
        m = re.search(r'!define\s+APP_VERSION\s+"([^"]+)"', text)
        assert m, "installer.nsi 里应能找到 !define APP_VERSION"
        assert m.group(1) == read_version(), (
            f"NSIS 版本 {m.group(1)} 与 core/VERSION {read_version()} 不一致"
        )

    def test_spec_files_read_version_automatically(self):
        """两个 spec 应从 core/VERSION 读版本，不能硬编码"""
        for spec in ("xindongtool.spec", "xindongtool_onefile.spec"):
            text = (ROOT / spec).read_text(encoding="utf-8")
            assert "core/VERSION" in text, f"{spec} 应从 core/VERSION 读版本号"
            # 不能出现硬编码的版本号
            assert not re.search(r'CFBundleShortVersionString"\s*:\s*"[\d.]+"', text), (
                f"{spec} 的 CFBundleShortVersionString 不应硬编码"
            )


class TestBumpScript:
    """升级脚本"""

    def test_script_exists(self):
        """升级脚本应存在"""
        assert BUMP_SCRIPT.exists(), f"缺少版本号升级脚本 {BUMP_SCRIPT}"

    def test_dry_run_does_not_change_files(self, tmp_path):
        """--dry-run 只预览不落盘"""
        before = VERSION_FILE.read_text(encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(BUMP_SCRIPT), "--dry-run"],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        assert result.returncode == 0, f"dry-run 失败: {result.stderr}"
        assert VERSION_FILE.read_text(encoding="utf-8") == before, (
            "dry-run 不应改动版本号"
        )
        # 应明确预览出新版本号
        major, minor, patch = parse_version(read_version())
        expected = f"{major}.{minor}.{patch + 1}"
        assert expected in result.stdout, (
            f"dry-run 应预览出下一个版本 {expected}，实际输出: {result.stdout}"
        )
        assert "未实际修改" in result.stdout, "dry-run 应说明没有实际修改文件"

    def test_bump_patch_updates_all_three_places(self, tmp_path):
        """升级修订号时，三处都要同步改"""
        original = read_version()
        major, minor, patch = parse_version(original)
        expected = f"{major}.{minor}.{patch + 1}"

        result = subprocess.run(
            [sys.executable, str(BUMP_SCRIPT)],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        assert result.returncode == 0, f"升级失败: {result.stderr}"

        try:
            # ① core/VERSION
            assert read_version() == expected, (
                f"core/VERSION 应为 {expected}，实际 {read_version()}"
            )
            # ② core/version.py 回退值
            text = VERSION_PY.read_text(encoding="utf-8")
            m = re.search(r'FALLBACK_VERSION\s*=\s*"([^"]+)"', text)
            assert m and m.group(1) == expected, "回退版本应同步"
            # ③ installer.nsi
            raw = NSI_FILE.read_bytes()
            assert raw.startswith(b"\xef\xbb\xbf"), "NSIS 的 BOM 不能丢"
            text = raw.decode("utf-8-sig")
            m = re.search(r'!define\s+APP_VERSION\s+"([^"]+)"', text)
            assert m and m.group(1) == expected, "NSIS 版本应同步"
        finally:
            # 测试完还原，避免污染仓库
            VERSION_FILE.write_text(original + "\n", encoding="utf-8")
            _restore_fallback(original)
            _restore_nsi(original)

    def test_bump_minor(self, tmp_path):
        """--minor 升次版本号，修订号归零"""
        original = read_version()
        major, minor, patch = parse_version(original)
        expected = f"{major}.{minor + 1}.0"

        result = subprocess.run(
            [sys.executable, str(BUMP_SCRIPT), "--minor"],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        assert result.returncode == 0, f"升级失败: {result.stderr}"
        try:
            assert read_version() == expected, (
                f"core/VERSION 应为 {expected}，实际 {read_version()}"
            )
        finally:
            VERSION_FILE.write_text(original + "\n", encoding="utf-8")
            _restore_fallback(original)
            _restore_nsi(original)

    def test_bump_major(self, tmp_path):
        """--major 升主版本号，次版本与修订号归零"""
        original = read_version()
        major, minor, patch = parse_version(original)
        expected = f"{major + 1}.0.0"

        result = subprocess.run(
            [sys.executable, str(BUMP_SCRIPT), "--major"],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        assert result.returncode == 0, f"升级失败: {result.stderr}"
        try:
            assert read_version() == expected, (
                f"core/VERSION 应为 {expected}，实际 {read_version()}"
            )
        finally:
            VERSION_FILE.write_text(original + "\n", encoding="utf-8")
            _restore_fallback(original)
            _restore_nsi(original)


def _restore_fallback(version: str) -> None:
    """还原 core/version.py 的回退版本"""
    text = VERSION_PY.read_text(encoding="utf-8")
    text = re.sub(
        r'(FALLBACK_VERSION\s*=\s*)"[^"]+"',
        rf'\1"{version}"',
        text,
    )
    VERSION_PY.write_text(text, encoding="utf-8")


def _restore_nsi(version: str) -> None:
    """还原 installer.nsi 的版本号（BOM 保持不变）"""
    raw = NSI_FILE.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    text = re.sub(
        r'(!define\s+APP_VERSION\s+)"[^"]+"',
        rf'\1"{version}"',
        text,
    )
    out = text.encode("utf-8")
    if has_bom:
        out = b"\xef\xbb\xbf" + out
    NSI_FILE.write_bytes(out)
