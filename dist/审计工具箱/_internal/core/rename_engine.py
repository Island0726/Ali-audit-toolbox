"""批量重命名引擎 — 纯逻辑，零 UI 依赖"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field


ILLEGAL_CHARS_PATTERN = re.compile(r'[/:*?"<>|]')


@dataclass
class FileInfo:
    """文件信息"""
    full_path: str
    filename: str
    is_dir: bool = False


@dataclass
class RenamePreviewItem:
    """重命名预览项"""
    status: str          # "ok" | "unmatched" | "conflict" | "unchanged"
    old_name: str
    new_name: str
    old_path: str
    new_path: str


@dataclass
class RenameResult:
    """重命名执行结果"""
    total: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


class RenameEngine:
    """批量重命名引擎"""

    def scan_folder(self, path: str, include_subfolders: bool = False) -> list[FileInfo]:
        """扫描文件夹，返回文件列表（不包含目录）"""
        if not os.path.exists(path):
            raise FileNotFoundError(f"路径不存在: {path}")
        if not os.path.isdir(path):
            raise NotADirectoryError(f"不是目录: {path}")

        files: list[FileInfo] = []

        if include_subfolders:
            for root, dirs, filenames in os.walk(path):
                for fname in filenames:
                    full = os.path.join(root, fname)
                    files.append(FileInfo(full_path=full, filename=fname, is_dir=False))
        else:
            for entry in os.scandir(path):
                if entry.is_file():
                    files.append(FileInfo(
                        full_path=entry.path,
                        filename=entry.name,
                        is_dir=False,
                    ))

        return files

    def preview_keyword_replace(
        self,
        files: list[FileInfo],
        find: str,
        replace: str,
        first_only: bool = False,
    ) -> list[RenamePreviewItem]:
        """关键字替换模式预览"""
        if not find:
            return [
                RenamePreviewItem("unchanged", f.filename, f.filename, f.full_path, f.full_path)
                for f in files
            ]

        results: list[RenamePreviewItem] = []
        for f in files:
            if find in f.filename:
                if first_only:
                    new_name = f.filename.replace(find, replace, 1)
                else:
                    new_name = f.filename.replace(find, replace)

                if new_name == f.filename:
                    status = "unchanged"
                else:
                    status = "ok"

                new_path = os.path.join(os.path.dirname(f.full_path), new_name)
                results.append(RenamePreviewItem(status, f.filename, new_name, f.full_path, new_path))
            else:
                results.append(RenamePreviewItem(
                    "unchanged", f.filename, f.filename, f.full_path, f.full_path
                ))

        return results

    def preview_table_replace(
        self,
        files: list[FileInfo],
        mapping: dict[str, str],
    ) -> list[RenamePreviewItem]:
        """对照表模式预览"""
        results: list[RenamePreviewItem] = []
        existing_names = {f.filename for f in files}

        for f in files:
            if f.filename in mapping:
                new_name = mapping[f.filename]
                new_path = os.path.join(os.path.dirname(f.full_path), new_name)

                # 检查冲突：新文件名是否已存在（且不是自己）
                if new_name in existing_names and new_name != f.filename:
                    status = "conflict"
                else:
                    status = "ok"

                results.append(RenamePreviewItem(status, f.filename, new_name, f.full_path, new_path))
            else:
                results.append(RenamePreviewItem(
                    "unmatched", f.filename, f.filename, f.full_path, f.full_path
                ))

        return results

    def execute(
        self,
        items: list[RenamePreviewItem],
        on_conflict: str = "skip",
    ) -> RenameResult:
        """执行重命名。
        
        Args:
            items: 预览项列表
            on_conflict: 冲突处理策略 — "skip" | "overwrite" | "suffix"
        """
        result = RenameResult(total=len(items))

        for item in items:
            if item.status == "unchanged":
                result.skipped += 1
                continue

            if item.old_path == item.new_path:
                result.skipped += 1
                continue

            # 检查非法字符
            basename = os.path.basename(item.new_path)
            if ILLEGAL_CHARS_PATTERN.search(basename):
                result.failed += 1
                result.errors.append(f"非法文件名: {basename}")
                continue

            # 冲突处理
            if os.path.exists(item.new_path) and item.new_path != item.old_path:
                if on_conflict == "skip":
                    result.skipped += 1
                    continue
                elif on_conflict == "suffix":
                    item.new_path = self._add_suffix(item.new_path)
                # "overwrite" 直接覆盖

            try:
                # 确保目标目录存在
                target_dir = os.path.dirname(item.new_path)
                if target_dir:
                    os.makedirs(target_dir, exist_ok=True)
                os.rename(item.old_path, item.new_path)
                result.success += 1
            except OSError as e:
                result.failed += 1
                result.errors.append(f"{item.old_name}: {e}")

        return result

    def _add_suffix(self, path: str) -> str:
        """为文件名添加数字后缀避免冲突，如 file.txt → file_1.txt"""
        if not os.path.exists(path):
            return path

        dirname = os.path.dirname(path)
        basename = os.path.basename(path)
        name, ext = os.path.splitext(basename)

        counter = 1
        while True:
            new_name = f"{name}_{counter}{ext}"
            new_path = os.path.join(dirname, new_name) if dirname else new_name
            if not os.path.exists(new_path):
                return new_path
            counter += 1
