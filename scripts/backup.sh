#!/bin/bash
# 备份脚本 — 复制当前工作目录到 backups/时间戳/
# 用法: bash scripts/backup.sh [版本名]

set -e

# 项目根目录（脚本的上一级）
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_ROOT="$PROJECT_ROOT/backups"
TIMESTAMP=$(date "+%Y%m%d_%H%M%S")
NAME="${1:-$TIMESTAMP}"
DEST="$BACKUP_ROOT/$NAME"

# 排除 .git 和 backups 自身，git 状态单独保存
mkdir -p "$DEST"
cd "$PROJECT_ROOT"

# 复制除 .git 和 backups 外的所有文件；排除虚拟环境、缓存目录等与回滚无关的内容，
# 否则备份又慢又大（曾因 .venv-build 上万小文件导致备份超时中断）
rsync -a --exclude='.git' --exclude='backups' --exclude='__pycache__' \
  --exclude='.pytest_cache' --exclude='.mypy_cache' --exclude='.ruff_cache' \
  --exclude='dist' --exclude='build' \
  --exclude='.venv' --exclude='.venv-*' --exclude='*.egg-info' \
  --exclude='.DS_Store' \
  --exclude='*.app' \
  ./ "$DEST/"

# 保存 git 状态快照
if [ -d .git ]; then
  git log -1 --format="%H %s" > "$DEST/.git-snapshot" 2>/dev/null || echo "(no git)" > "$DEST/.git-snapshot"
fi

# 大小 + 文件数
SIZE=$(du -sh "$DEST" 2>/dev/null | cut -f1)
COUNT=$(find "$DEST" -type f 2>/dev/null | wc -l | tr -d ' ')

echo "✅ 备份完成：$DEST"
echo "   文件数: $COUNT, 大小: $SIZE"
echo "   时间戳: $TIMESTAMP"
echo ""
echo "恢复:  cp -r $DEST/* $PROJECT_ROOT/"
