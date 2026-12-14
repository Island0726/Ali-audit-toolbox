#!/bin/bash
# =============================================================================
# 审计九部小工具 — macOS 一键打包脚本
#
# 用法:
#   bash scripts/build_mac.sh
#
# 产出:
#   dist/审计九部小工具-<版本号>-macOS-arm64.app.zip    ← 裸 .app 分发包（zip 单文件）
#   dist/审计九部小工具-<版本号>-macOS-arm64.dmg       ← 拖拽安装版（DMG）
#
# 流程: PyInstaller 构建 .app → ad-hoc 签名 → 校验 → 封装 DMG + zip → 拷回项目
# =============================================================================
#
# 【为什么构建目录要放到 ~/Library/Caches，而不是直接用项目里的 dist/？】
#
#   本项目在 ~/Documents 下，被 iCloud「桌面与文稿」同步接管了。iCloud 的
#   FileProvider 会给目录打上 com.apple.FinderInfo 扩展属性，而 codesign 明确
#   拒绝签带这个属性的目录，报错：
#       resource fork, Finder information, or similar detritus not allowed
#   更麻烦的是：用 xattr -cr 清掉之后，iCloud 会立刻重新打回来，
#   导致签完名的 .app 校验必然失败（Disallowed xattr com.apple.FinderInfo）。
#
#   所以在 iCloud 管不到的地方构建和签名，最后只把成品 DMG（单个文件）拷回项目。
#   顺带还有两个好处：
#     1. 避免 164MB / 上千个小文件被 iCloud 反复同步，拖慢构建
#     2. 避免 iCloud「优化储存空间」把 .app 里的文件变成云端占位符，导致包损坏
#
#   如需改构建位置，设环境变量: XINDONG_BUILD_ROOT=/your/path bash scripts/build_mac.sh
# =============================================================================

set -euo pipefail

# ── 路径定义 ──────────────────────────────────────────────────────────────
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# 构建暂存区（iCloud 同步范围外，扩展属性干净）
STAGE_ROOT="${XINDONG_BUILD_ROOT:-$HOME/Library/Caches/xindongtool-build}"
WORK_PATH="$STAGE_ROOT/work"      # PyInstaller 中间产物
DIST_PATH="$STAGE_ROOT/dist"      # PyInstaller 输出的 .app
# 组装 DMG 内容用的临时目录（下面用 mktemp 现建，每轮独立、互不干扰）
DMG_STAGE=""

APP_NAME="审计九部小工具.app"
APP_PATH="$DIST_PATH/$APP_NAME"

PYTHON="${PYTHON:-python3}"

# ── 版本号：统一从 core/VERSION 读，保证和界面显示的一致 ──────────────────
if [ ! -f "$PROJECT_ROOT/core/VERSION" ]; then
  echo "❌ 找不到 core/VERSION，无法确定版本号"
  exit 1
fi
VERSION="$(tr -d '[:space:]' < "$PROJECT_ROOT/core/VERSION")"
if [ -z "$VERSION" ]; then
  echo "❌ core/VERSION 是空的"
  exit 1
fi

DMG_NAME="审计九部小工具-${VERSION}-macOS-arm64.dmg"
ZIP_NAME="审计九部小工具-${VERSION}-macOS-arm64.app.zip"

echo "═══════════════════════════════════════════════════════════"
echo "  审计九部小工具 macOS 打包"
echo "  版本: $VERSION"
echo "  项目: $PROJECT_ROOT"
echo "  构建区: $STAGE_ROOT  (iCloud 同步范围外)"
echo "═══════════════════════════════════════════════════════════"
echo

# ── 步骤 0: 环境自检 ──────────────────────────────────────────────────────
echo "▶ [0/7] 环境自检"

# 必须是 Apple Silicon：numpy / pandas / rapidfuzz 装的都是 arm64 单架构轮子，
# 在 Intel 机器上跑不出可用产物
ARCH="$(uname -m)"
if [ "$ARCH" != "arm64" ]; then
  echo "  ⚠️  当前芯片架构是 ${ARCH}，不是 arm64。"
  echo "     本项目依赖只有 arm64 轮子，继续构建的产物在 Intel Mac 上无法运行。"
fi

# PyInstaller 必须已装
if ! "$PYTHON" -m PyInstaller --version >/dev/null 2>&1; then
  echo "  ❌ 未安装 PyInstaller，请先执行:"
  echo "     $PYTHON -m pip install --user \"pyinstaller>=6.5\""
  exit 1
fi
echo "  PyInstaller: $("$PYTHON" -m PyInstaller --version)"

# 运行依赖是否齐全（缺了打出来的包会在运行时崩）
MISSING=""
for mod in PySide6 pandas numpy openpyxl pymysql sqlalchemy rapidfuzz; do
  if ! "$PYTHON" -c "import $mod" >/dev/null 2>&1; then
    MISSING="$MISSING $mod"
  fi
done
if [ -n "$MISSING" ]; then
  echo "  ❌ 当前 Python 环境缺少依赖:$MISSING"
  echo "     请先执行: $PYTHON -m pip install --user -r requirements.txt"
  exit 1
fi
echo "  运行依赖: 齐全 ✅"

# 提示：项目是否在 iCloud 同步目录内（不影响构建，只是让用户知道为什么这么绕）
if xattr "$PROJECT_ROOT" 2>/dev/null | grep -q "file-provider-domain-id"; then
  echo "  ℹ️  项目目录在 iCloud 同步范围内 → 已自动改到 $STAGE_ROOT 构建"
fi
echo

# ── 步骤 1: PyInstaller 构建 ──────────────────────────────────────────────
echo "▶ [1/7] PyInstaller 构建 .app"
mkdir -p "$WORK_PATH" "$DIST_PATH"

# --noconfirm  覆盖上次产物，不再交互询问
# --clean      清掉 PyInstaller 自己的缓存，避免用到过期的分析结果
# workpath/distpath 指到 iCloud 范围外，原因见文件头注释
"$PYTHON" -m PyInstaller "$PROJECT_ROOT/xindongtool.spec" \
  --noconfirm --clean \
  --workpath "$WORK_PATH" \
  --distpath "$DIST_PATH"

if [ ! -d "$APP_PATH" ]; then
  echo "  ❌ 构建结束但没找到 $APP_PATH"
  exit 1
fi
echo "  ✅ 产出: $APP_PATH"
echo

# ── 步骤 2: 降低部署目标 + 清扩展属性 + ad-hoc 签名 ─────────────────────────
echo "▶ [2/7] 修正部署目标 + 代码签名 (ad-hoc)"

# 【为什么要降低部署目标？】
#
# Homebrew 编译 Python 时用的是当前机器的 macOS SDK（本机是 27.0），
# 所以打包出来的 Python 标准库模块全部被标记为 minos 26.0 / 27.0。
# macOS 的动态链接器会检查这个标记：在旧系统上加载时直接报
# "cannot be loaded (libraries ... not allowed)"，应用根本起不来。
#
# 同理，PySide6 6.12.1 官方轮子要求 macOS 14.0 以上。
# 所以这里把产物里所有高于 14.0 的部署目标统一降到 14.0，
# 让包能在 macOS 14 Sonoma 及以后的机器上正常启动。
#
# 注意：只改打包产物（构建区里的副本），不会动 Homebrew 的 Python 本体。
# 降级后必须重新签名，因为改了二进制内容原签名就失效了。

# 要降到的目标版本：取 PySide6 与 Python 的共同下限
TARGET_MACOS="14.0"

echo "  把高于 $TARGET_MACOS 的部署目标统一降到 $TARGET_MACOS ..."
DOWNGRADED=0
# 遍历 .app 内所有 Mach-O 可执行文件、动态库、framework
while IFS= read -r binfile; do
  # 读出当前标记的最低系统版本
  MINOS="$(otool -l "$binfile" 2>/dev/null | grep -A4 LC_BUILD_VERSION | grep minos | head -1 | awk '{print $2}')"
  [ -z "$MINOS" ] && continue

  # 用 sort -V 做版本号大小比较：高于目标才降
  if [ "$(printf '%s\n%s\n' "$TARGET_MACOS" "$MINOS" | sort -V | tail -1)" = "$MINOS" ] && [ "$MINOS" != "$TARGET_MACOS" ]; then
    if vtool -set-build-version macos "$TARGET_MACOS" "$TARGET_MACOS" -replace \
         -output "$binfile.tmp" "$binfile" 2>/dev/null; then
      mv "$binfile.tmp" "$binfile"
      DOWNGRADED=$((DOWNGRADED + 1))
    else
      rm -f "$binfile.tmp"
      echo "  ⚠️  降级失败: $binfile"
    fi
  fi
done < <(find "$APP_PATH" -type f \( -perm +111 -o -name '*.so' -o -name '*.dylib' \) 2>/dev/null \
         | while read -r f; do file "$f" 2>/dev/null | grep -q 'Mach-O' && echo "$f"; done)
echo "  ✅ 已降级 $DOWNGRADED 个文件"

# 降级后复查一遍，确认没有残留的高版本标记
REMAIN=$(find "$APP_PATH" -type f \( -perm +111 -o -name '*.so' -o -name '*.dylib' \) 2>/dev/null \
  | while read -r f; do file "$f" 2>/dev/null | grep -q 'Mach-O' && otool -l "$f" 2>/dev/null \
    | grep -A4 LC_BUILD_VERSION | grep minos | head -1; done \
  | awk '{print $2}' | awk -v t="$TARGET_MACOS" '($1 != "" && $1 != t)' | sort -u)
if [ -n "$REMAIN" ]; then
  echo "  ℹ️  剩余其他部署目标版本（属正常，非 PySide6/Python 部分）: $(echo $REMAIN | tr '\n' ' ')"
fi

# Apple Silicon 上所有可执行文件都必须至少有 ad-hoc 签名才能运行。
# PyInstaller 通常会自动签，但它用的 codesign 参数带了 --timestamp，
# 在没有正式证书时会失败，所以这里自己重签一遍。
#
# 注意：不加 --options runtime（强化运行时）。那是「公证」才需要的，
# 我们没有 Apple 开发者证书、不做公证，加了反而可能限制 Qt 加载插件。
xattr -cr "$APP_PATH" 2>/dev/null || true
codesign --force --deep --sign - "$APP_PATH"
echo "  ✅ 已签名"
echo

# ── 步骤 3: 校验签名 ──────────────────────────────────────────────────────
echo "▶ [3/7] 校验签名"

# 严格校验：任何一处签名/xattr 不对都会报错并退出
if ! codesign --verify --deep --strict --verbose=2 "$APP_PATH" 2>&1 | sed 's/^/  /'; then
  echo "  ❌ 签名校验失败"
  echo "     常见原因：构建目录被 iCloud/Dropbox 等云盘接管，目录被重新打上 xattr。"
  echo "     解决：换一个不在云同步范围内的构建目录，例如"
  echo "           XINDONG_BUILD_ROOT=/tmp/xindong-build bash scripts/build_mac.sh"
  exit 1
fi

# 打印签名信息，确认是 arm64 + adhoc
codesign -dv "$APP_PATH" 2>&1 | grep -E "Format|Signature|Identifier|TeamIdentifier" | sed 's/^/  /'

# Gatekeeper 评估：没有公证的话这里必然不通过，属于预期结果，只作提示不报错
echo "  --- Gatekeeper 评估 ---"
spctl -a -vvv -t exec "$APP_PATH" 2>&1 | sed 's/^/  /' || \
  echo "  ℹ️  未通过 Gatekeeper（预期行为）：本包未做 Apple 公证，"
  echo "     用户首次打开需到「系统设置 → 隐私与安全性 → 仍要打开」放行。"
echo

# ── 步骤 4: 组装 DMG 内容 ─────────────────────────────────────────────────
echo "▶ [4/7] 组装 DMG"

# 用 mktemp 现建一个独立的组装目录，而不是反复清同一个目录——
# 这样全程不需要任何递归删除操作，也彻底避开上次构建的残留文件。
# 临时目录建在 STAGE_ROOT 下（iCloud 同步范围外），由 macOS 自行回收 Caches。
DMG_STAGE="$(mktemp -d "$STAGE_ROOT/dmg.XXXXXX")"
trap 'echo "  ℹ️  DMG 组装临时目录: ${DMG_STAGE}（已用完，可由系统自行回收）"' EXIT

# 用 ditto 而不是 cp -R 拷贝 .app：
# ditto 是 Apple 官方推荐方式，能完整保留符号链接、framework 结构和权限，
# cp -R 在某些情况下会破坏 bundle 里的 framework 软链接。
ditto "$APP_PATH" "$DMG_STAGE/$APP_NAME"

# 放一个指向 /Applications 的软链接 → 用户打开 DMG 后可以直接把 App 拖进去安装
ln -sfn /Applications "$DMG_STAGE/Applications"
echo "  ✅ DMG 内容就绪（$APP_NAME + Applications 快捷方式）"
echo

# ── 步骤 5: 生成 DMG ──────────────────────────────────────────────────────
echo "▶ [5/7] 生成 DMG"

DMG_OUT="$DIST_PATH/$DMG_NAME"

# -format UDZO  zlib 压缩，体积最小、兼容性最好（只读分发用这个就够）
# -ov           覆盖同名旧文件
hdiutil create \
  -volname "审计九部小工具" \
  -srcfolder "$DMG_STAGE" \
  -format UDZO \
  -ov \
  "$DMG_OUT" >/dev/null

if [ ! -f "$DMG_OUT" ]; then
  echo "  ❌ DMG 生成失败"
  exit 1
fi
echo "  ✅ $DMG_OUT"
echo

# ── 步骤 6: 生成 .app 的 zip 分发包 ────────────────────────────────────────
echo "▶ [6/7] 生成 .app zip 分发包"

ZIP_OUT="$DIST_PATH/$ZIP_NAME"

# 必须用 ditto 而不是 zip 命令打这个包：
# ditto 会完整保留 bundle 里的符号链接（Qt 框架的软链接结构），
# 普通 zip 会把符号链接解引用成实体文件，导致 .app 结构被破坏、无法运行。
# --keepParent 把 .app 目录本身作为一个顶层条目，解压后目录结构正确。
ditto -c -k --sequesterRsrc --keepParent "$APP_PATH" "$ZIP_OUT"

if [ ! -f "$ZIP_OUT" ]; then
  echo "  ❌ zip 生成失败"
  exit 1
fi
echo "  ✅ $ZIP_OUT"
echo

# ── 步骤 7: 拷回项目 dist/ ────────────────────────────────────────────────
echo "▶ [7/7] 拷回项目"

mkdir -p "$PROJECT_ROOT/dist"
# 只把单个 DMG 和单个 zip 拷回项目。.app（上千个小文件）留在构建区，
# 免得被 iCloud 同步拖累、甚至被「优化储存空间」变成云端占位符弄坏。
ditto "$DMG_OUT" "$PROJECT_ROOT/dist/$DMG_NAME"
ditto "$ZIP_OUT" "$PROJECT_ROOT/dist/$ZIP_NAME"

DMG_SIZE="$(du -h "$PROJECT_ROOT/dist/$DMG_NAME" | cut -f1)"
ZIP_SIZE="$(du -h "$PROJECT_ROOT/dist/$ZIP_NAME" | cut -f1)"
APP_SIZE="$(du -sh "$APP_PATH" | cut -f1)"

echo
echo "═══════════════════════════════════════════════════════════"
echo "  ✅ 打包完成"
echo "═══════════════════════════════════════════════════════════"
echo "  安装包: $PROJECT_ROOT/dist/$DMG_NAME"
echo "         $PROJECT_ROOT/dist/$ZIP_NAME"
echo "  大小:   DMG $DMG_SIZE  /  zip $ZIP_SIZE  /  .app 未压缩 $APP_SIZE"
echo "  架构:   arm64 (Apple Silicon，M1/M2/M3/M4)"
echo "  最低系统: macOS 14 Sonoma"
echo "  签名:   ad-hoc（未公证）"
echo
echo "  ⚠️  发给同事时请一并附上 docs/mac安装说明.md"
echo "     未公证的包首次打开会被 Gatekeeper 拦，需要手动放行。"
echo "  ⚠️  如果用 .app zip 分发：收件人解压后请把 App 拖到 /Applications，"
echo "     不要解压到桌面/文稿等 iCloud 同步目录 —— 那会让签名失效"
echo "     （实测：.app 在 iCloud 同步目录里待过，codesign 校验必失败）。"
echo "═══════════════════════════════════════════════════════════"
