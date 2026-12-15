#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""版本号升级脚本：把项目里的三处版本号同步改掉。

背景：项目版本号的唯一真源是 `core/VERSION`，但还有两处**手工硬编码**的副本：
  - `core/version.py` 的 `FALLBACK_VERSION`（读不到 VERSION 文件时的回退值）
  - `installer.nsi` 的 `!define APP_VERSION`（Windows 安装包用的版本）

以前改版本号要手工改这三个地方，漏一个就会出现「界面显示 1.0.2、
安装包还是 1.0.1」或者 Windows 和 macOS 版本不一致。这个脚本一次改齐。

用法：
    python3 scripts/bump_version.py            # 升修订号（1.0.1 → 1.0.2）
    python3 scripts/bump_version.py --minor    # 升次版本号（1.0.1 → 1.1.0）
    python3 scripts/bump_version.py --major    # 升主版本号（1.0.1 → 2.0.0）
    python3 scripts/bump_version.py --dry-run  # 只看会改成什么，不落盘

约定（按语义化版本）：
    - 修订号（patch）：修 bug、小改动 —— 日常提交用这个
    - 次版本号（minor）：加了新功能
    - 主版本号（major）：大改，格式或行为有 breaking change
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 项目根目录（scripts/ 的上一级）
ROOT = Path(__file__).resolve().parent.parent

VERSION_FILE = ROOT / "core" / "VERSION"
VERSION_PY = ROOT / "core" / "version.py"
NSI_FILE = ROOT / "installer.nsi"


def read_current() -> str:
    """读当前版本号"""
    return VERSION_FILE.read_text(encoding="utf-8").strip()


def parse(v: str) -> tuple[int, int, int]:
    """把版本号拆成三元组；格式不对就报错"""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", v.strip())
    if not m:
        raise SystemExit(f"❌ 版本号格式不对: {v!r}（应为 x.y.z，如 1.0.1）")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def next_version(level: str) -> str:
    """按升级级别算出新版本号"""
    major, minor, patch = parse(read_current())
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def update_version_py(new: str) -> bool:
    """改 core/version.py 的回退版本，返回是否真的改了"""
    text = VERSION_PY.read_text(encoding="utf-8")
    new_text, n = re.subn(
        r'(FALLBACK_VERSION\s*=\s*)"[^"]+"',
        rf'\g<1>"{new}"',
        text,
    )
    if n and new_text != text:
        VERSION_PY.write_text(new_text, encoding="utf-8")
        return True
    return False


def update_nsi(new: str) -> bool:
    """改 installer.nsi 的版本号。

    这个文件必须保持 UTF-8 带 BOM，否则 Windows 上中文会乱码，
    所以这里按字节读写，BOM 原样保留。
    """
    raw = NSI_FILE.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    new_text, n = re.subn(
        r'(!define\s+APP_VERSION\s+)"[^"]+"',
        rf'\g<1>"{new}"',
        text,
    )
    if n and new_text != text:
        out = new_text.encode("utf-8")
        if has_bom:
            out = b"\xef\xbb\xbf" + out
        NSI_FILE.write_bytes(out)
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="升级项目版本号（三处同步）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--major", action="store_true", help="升主版本号（x.y.z → x+1.0.0）")
    group.add_argument("--minor", action="store_true", help="升次版本号（x.y.z → x.y+1.0）")
    group.add_argument("--patch", action="store_true", help="升修订号（默认，x.y.z → x.y.z+1）")
    group.add_argument("--dry-run", action="store_true", help="只预览要改成什么，不实际改文件")
    args = parser.parse_args()

    level = "major" if args.major else "minor" if args.minor else "patch"
    old = read_current()
    new = next_version(level)

    print(f"版本号：{old} → {new}（{'主版本' if level == 'major' else '次版本' if level == 'minor' else '修订号'}）")
    print()
    print("将要同步修改：")
    print(f"  1. core/VERSION            → {new}")
    print(f"  2. core/version.py         → FALLBACK_VERSION = \"{new}\"")
    print(f"  3. installer.nsi           → !define APP_VERSION \"{new}\"")

    if args.dry_run:
        print()
        print("ℹ️ --dry-run：只预览，未实际修改任何文件")
        return 0

    # 真正改：先改 VERSION（真源），再改两处副本
    VERSION_FILE.write_text(new + "\n", encoding="utf-8")
    update_version_py(new)
    update_nsi(new)

    print()
    print("✅ 三处版本号已同步")
    print()
    print("下一步：")
    print(f"  1. 在 CHANGELOG.md 顶部记录本次改动（含新版本号 {new}）")
    print(f"  2. 提交 git（建议用 tag：git tag -a v{new} -m \"...\"）")
    print("  3. 重新打包：bash scripts/build_mac.sh")
    return 0


if __name__ == "__main__":
    sys.exit(main())
