"""外部链接提取替换引擎 — 纯逻辑，零 UI 依赖"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from collections import defaultdict

import openpyxl
from zipfile import ZipFile


# 公式中的外部引用：'path'! 或 [file] 格式
# 匹配: '/Users/path/file.xlsx'! 或 '/path/[file.xlsx]Sheet'! 或 [file.xlsx]
_EXTERNAL_REF_RE = re.compile(
    r"""'([^']+)'!           # '/any/path/possibly[with]brackets'!
       |
       \[([^\]]+)\]        # [file.xlsx] (bare, no path)
    """,
    re.VERBOSE,
)

EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xltx", ".xltm"}


@dataclass
class LinkOccurrence:
    """链接出现位置"""
    file_path: str
    sheet_name: str
    cell_ref: str            # e.g. "A1"
    link_type: str           # "formula" | "hyperlink"
    full_formula: str = ""   # 仅公式


@dataclass
class LinkInfo:
    """去重后的外部链接"""
    link: str
    occurrences: list[LinkOccurrence] = field(default_factory=list)
    formula_count: int = 0
    hyperlink_count: int = 0


@dataclass
class ExecuteResult:
    """执行结果"""
    replaced: int = 0
    broken: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


class LinkEngine:
    """外部链接提取替换引擎"""

    # ── 扫描 ──

    def scan_folder(self, path: str, include_subfolders: bool = False) -> list[str]:
        """扫描文件夹中的所有 Excel 文件"""
        if not os.path.exists(path):
            raise FileNotFoundError(f"路径不存在: {path}")
        if not os.path.isdir(path):
            raise NotADirectoryError(f"不是目录: {path}")

        files: list[str] = []
        if include_subfolders:
            for root, _dirs, filenames in os.walk(path):
                for fname in filenames:
                    if self._is_excel(fname):
                        files.append(os.path.join(root, fname))
        else:
            for entry in os.scandir(path):
                if entry.is_file() and self._is_excel(entry.name):
                    files.append(entry.path)
        return files

    def _is_excel(self, filename: str) -> bool:
        ext = os.path.splitext(filename)[1].lower()
        return ext in EXCEL_EXTENSIONS and not filename.startswith("~$")

    # ── 提取链接 ──

    def extract_links(self, files: list[str]) -> dict[str, LinkInfo]:
        """提取所有外部链接，按链接去重"""
        links: dict[str, LinkInfo] = {}

        for fp in files:
            try:
                self._extract_from_file(fp, links)
            except Exception:
                continue

        return links

    def _extract_from_file(
        self, file_path: str, links: dict[str, LinkInfo]
    ) -> None:
        wb = openpyxl.load_workbook(file_path, data_only=False)
        try:
            # 1. 单元格公式
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            for ref in self._parse_refs(cell.value):
                                self._add_link(links, ref, file_path, sheet_name,
                                               cell.coordinate, "formula", cell.value)

                        if cell.hyperlink and cell.hyperlink.target:
                            target = cell.hyperlink.target.strip()
                            if target and not target.startswith("#"):
                                self._add_link(links, target, file_path, sheet_name,
                                               cell.coordinate, "hyperlink")

            # 2. 定义名称中的外部引用
            for dn in wb.defined_names.definedName:
                if hasattr(dn, 'attr_text') and dn.attr_text:
                    for ref in self._parse_refs(str(dn.attr_text)):
                        self._add_link(links, ref, file_path, "", "", "defined_name",
                                       str(dn.attr_text))

            # 4. 直接从 ZIP 读取外部链接关系文件
            self._extract_from_zip_rels(file_path, links)
        finally:
            wb.close()

    def _add_link(
        self, links: dict, ref: str, file_path: str,
        sheet_name: str, cell_ref: str, link_type: str,
        full_formula: str = ""
    ) -> None:
        if ref not in links:
            links[ref] = LinkInfo(link=ref)
        links[ref].occurrences.append(LinkOccurrence(
            file_path=file_path,
            sheet_name=sheet_name,
            cell_ref=cell_ref,
            link_type=link_type,
            full_formula=full_formula,
        ))
        if link_type == "hyperlink":
            links[ref].hyperlink_count += 1
        else:
            links[ref].formula_count += 1

    def _resolve_relation_target(self, wb, rel_id: str) -> str | None:
        """从工作簿关系中解析外部链接的目标路径"""
        if not rel_id:
            return None
        try:
            for rel in wb.rels:
                if rel.id == rel_id:
                    return rel.target
        except Exception:
            pass
        return None

    def _parse_refs(self, formula: str) -> list[str]:
        """从公式文本提取外部引用（仅文件路径部分，不含工作表名）"""
        refs: list[str] = []
        for m in _EXTERNAL_REF_RE.finditer(formula):
            quoted = m.group(1)  # '/path/to/file.xlsx' or '/path/[file.xlsx]Sheet'
            bracketed = m.group(2)  # 'file.xlsx' from [file.xlsx]

            if quoted:
                # 只保留外部引用（含路径分隔符或方括号），过滤内部工作表名
                if '/' in quoted or '\\' in quoted or '[' in quoted:
                    # 去掉末尾的工作表名部分（如果有的话）
                    # 格式: '/path/[file.xlsx]Sheet' → 保留 '/path/[file.xlsx]'
                    # 格式: '/path/file.xlsx' → 保留 '/path/file.xlsx'
                    ref = self._strip_sheet_name(quoted)
                else:
                    continue
            elif bracketed:
                # [file.xlsx] 格式，无路径
                ref = f"[{bracketed}]"
            else:
                continue

            if ref and ref not in refs:
                refs.append(ref)
        return refs

    @staticmethod
    def _strip_sheet_name(ref: str) -> str:
        """去掉引用末尾的工作表名，只保留到文件名
        '/path/[file.xlsx]Sheet' → '/path/[file.xlsx]'
        '/path/file.xlsx' → '/path/file.xlsx'  (没有方括号则整体就是路径)
        """
        # 找到最后一个 ] 的位置，如果后面还有非/\的内容则是工作表名
        last_bracket = ref.rfind(']')
        if last_bracket >= 0:
            # 截断到 ] 为止
            return ref[:last_bracket + 1]
        return ref

    # ── 执行替换 ──

    def _extract_from_zip_rels(
        self, file_path: str, links: dict[str, LinkInfo]
    ) -> None:
        """直接从 xlsx ZIP 中读取外部链接目标路径"""
        try:
            with ZipFile(file_path, 'r') as zf:
                # 读取 workbook.xml.rels 查找 externalLink 关系
                rels_path = 'xl/_rels/workbook.xml.rels'
                if rels_path in zf.namelist():
                    import xml.etree.ElementTree as ET
                    tree = ET.parse(zf.open(rels_path))
                    ns = {'r': 'http://schemas.openxmlformats.org/package/2006/relationships'}
                    for rel_elem in tree.findall('.//r:Relationship', ns):
                        rel_type = rel_elem.get('Type', '')
                        target = rel_elem.get('Target', '')
                        # externalLink 类型的关系
                        if 'externalLink' in rel_type and target:
                            # 解析相对路径得到绝对路径
                            abs_target = self._resolve_target(file_path, target)
                            self._add_link(links, abs_target, file_path, "", "",
                                           "external_link")
        except Exception:
            pass  # 非 xlsx 格式则跳过

    @staticmethod
    def _resolve_target(file_path: str, target: str) -> str:
        """将相对路径的目标解析为绝对路径"""
        if os.path.isabs(target):
            return target
        base_dir = os.path.dirname(file_path)
        resolved = os.path.normpath(os.path.join(base_dir, target))
        return resolved

    def execute(
        self,
        files: list[str],
        replacements: dict[str, str],   # {原链接: 新链接}
        breaks: set[str],               # 要断开的链接
    ) -> ExecuteResult:
        """批量替换和断开外部链接，直接写回文件"""
        result = ExecuteResult()

        for fp in files:
            try:
                changed, r, b = self._process_file(fp, replacements, breaks)
                result.replaced += r
                result.broken += b
                if not changed:
                    continue
                # 需要重新打开才能写入（之前只是读了公式/超链接）
                self._apply_and_save(fp, replacements, breaks, r, b)
            except Exception as e:
                result.failed += 1
                result.errors.append(f"{os.path.basename(fp)}: {e}")

        return result

    def _process_file(
        self, fp: str, replacements: dict[str, str], breaks: set[str]
    ) -> tuple[bool, int, int]:
        """判断文件是否需要修改，统计影响数量"""
        has_change = False
        r_count = 0
        b_count = 0

        wb = openpyxl.load_workbook(fp, data_only=False)
        try:
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows():
                    for cell in row:
                        changed = False
                        # 公式
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            for old, new in replacements.items():
                                if old in cell.value:
                                    r_count += 1
                                    changed = True
                            for bl in breaks:
                                if bl in cell.value:
                                    b_count += 1
                                    changed = True
                        # 超链接
                        if cell.hyperlink and cell.hyperlink.target:
                            t = cell.hyperlink.target.strip()
                            if t in replacements or t in breaks:
                                if t in replacements:
                                    r_count += 1
                                else:
                                    b_count += 1
                                changed = True
                        if changed:
                            has_change = True
        finally:
            wb.close()

        return has_change, r_count, b_count

    def _apply_and_save(
        self, fp: str, replacements: dict[str, str], breaks: set[str],
        r_count: int, b_count: int,
    ) -> None:
        """实际执行修改并保存"""
        # 如果有断开链接，先读取缓存值
        cached: dict[str, dict[str, object]] = {}  # {sheet: {coord: value}}
        if breaks:
            wb_data = openpyxl.load_workbook(fp, data_only=True)
            try:
                for sn in wb_data.sheetnames:
                    ws = wb_data[sn]
                    cached[sn] = {}
                    for row in ws.iter_rows():
                        for cell in row:
                            cached[sn][cell.coordinate] = cell.value
            finally:
                wb_data.close()

        wb = openpyxl.load_workbook(fp)
        try:
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows():
                    for cell in row:
                        # 替换公式
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            new_formula = cell.value
                            for old, new in replacements.items():
                                new_formula = new_formula.replace(old, new)
                            if new_formula != cell.value:
                                cell.value = new_formula
                            for bl in breaks:
                                if bl in cell.value:
                                    cv = cached.get(sheet_name, {}).get(cell.coordinate)
                                    cell.value = cv if cv is not None else ""
                                    break  # 断开后不再继续匹配

                        # 替换超链接
                        if cell.hyperlink and cell.hyperlink.target:
                            t = cell.hyperlink.target.strip()
                            if t in replacements:
                                cell.hyperlink.target = replacements[t]
                            elif t in breaks:
                                cell.hyperlink = None

            wb.save(fp)
        finally:
            wb.close()
