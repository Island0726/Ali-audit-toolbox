"""外部链接提取替换引擎 — 纯逻辑，零 UI 依赖

性能优化：扫描阶段只用 ZIP + XML 解析（比 openpyxl 快 10×+）
只在执行替换时才打开 openpyxl。
"""
from __future__ import annotations

import os
import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html import unescape
from zipfile import ZipFile

import openpyxl

_EXTERNAL_REF_RE = re.compile(
    r"""'([^']+)'!
       |
       \[([0-9]+)\][^!\s,]*!
       |
       \[([^\]]+)\][^!\s,]*!
       |
       \[([^\]]+)\]
    """,
    re.VERBOSE,
)

# 共享字符串命名空间
SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


@dataclass
class LinkOccurrence:
    file_path: str
    sheet_name: str
    cell_ref: str
    link_type: str
    full_formula: str = ""


@dataclass
class LinkInfo:
    link: str
    occurrences: list[LinkOccurrence] = field(default_factory=list)
    formula_count: int = 0
    hyperlink_count: int = 0


@dataclass
class ExecuteResult:
    replaced: int = 0
    broken: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


EXCEL_EXTENSIONS = {".xlsx", ".xlsm", ".xltx", ".xltm"}


class LinkEngine:
    """外部链接提取替换引擎"""

    # ── 扫描 ──

    def scan_folder(self, path: str, include_subfolders: bool = False) -> list[str]:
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

    @staticmethod
    def _is_excel(filename: str) -> bool:
        ext = os.path.splitext(filename)[1].lower()
        return ext in EXCEL_EXTENSIONS and not filename.startswith("~$")

    # ── 提取（快速路径：纯 ZIP + XML 解析） ──

    def extract_links(self, files: list[str]) -> dict[str, LinkInfo]:
        """提取外部链接：ZIP 读路径映射 + XML 解析公式"""
        links: dict[str, LinkInfo] = {}
        for fp in files:
            try:
                self._extract_via_zip(fp, links)
            except Exception:
                try:
                    # 兜底：openpyxl 正常模式
                    self._extract_via_openpyxl(fp, links)
                except Exception:
                    continue
        return links

    def _extract_via_zip(self, file_path: str, links: dict[str, LinkInfo]) -> None:
        """通过直接读取 ZIP + XML 提取外部链接"""
        with ZipFile(file_path, 'r') as zf:
            names = set(zf.namelist())

            # 1. 读取 [N] → 实际路径映射
            link_id_map = self._read_external_link_paths_zip(zf, names)

            # 2. 把所有 externalLink*.rels 的实际路径加入链接表
            for path in link_id_map.values():
                self._add_link(links, path, file_path, "", "", "external_link")

            # 3. 读取 sharedStrings.xml（公式中可能有共享字符串拼接）
            shared_strings = self._read_shared_strings(zf, names)

            # 4. 读取 workbook.xml 拿到 sheet 名列表
            sheet_names = self._read_sheet_names(zf, names)

            # 5. 遍历每个 sheet，解析公式中的外部引用
            for sheet_idx, sheet_name in sheet_names.items():
                sheet_xml = f"xl/worksheets/sheet{sheet_idx}.xml"
                if sheet_xml not in names:
                    continue
                self._extract_from_sheet_xml(
                    zf, names, sheet_xml, sheet_name, file_path,
                    link_id_map, shared_strings, links,
                )

    @staticmethod
    def _read_external_link_paths_zip(zf: ZipFile, names: set[str]) -> dict[str, str]:
        """从 ZIP 内的 externalLink*.xml.rels 读取 {ID: 实际路径}"""
        id_map: dict[str, str] = {}
        rels_files = [n for n in names
                      if n.startswith('xl/externalLinks/_rels/externalLink')
                      and n.endswith('.xml.rels')]
        for rels_path in rels_files:
            # externalLink1.xml.rels → 1
            num_part = os.path.basename(rels_path)
            num_part = num_part.replace('externalLink', '').replace('.xml.rels', '')

            try:
                tree = ET.parse(zf.open(rels_path))
                for rel in tree.findall('.//{%s}Relationship' % REL_NS):
                    rel_type = rel.get('Type', '')
                    target = rel.get('Target', '')
                    if 'externalLinkPath' in rel_type and target:
                        if target.startswith('/') or num_part not in id_map:
                            id_map[num_part] = target
            except Exception:
                continue
        return id_map

    @staticmethod
    def _read_shared_strings(zf: ZipFile, names: set[str]) -> list[str]:
        """读取共享字符串表"""
        if 'xl/sharedStrings.xml' not in names:
            return []
        try:
            tree = ET.parse(zf.open('xl/sharedStrings.xml'))
            return [si.findtext(f'{{{SHEET_NS}}}t', default='', namespaces={'n': SHEET_NS})
                    for si in tree.findall(f'{{{SHEET_NS}}}si')]
        except Exception:
            return []

    @staticmethod
    def _read_sheet_names(zf: ZipFile, names: set[str]) -> dict[str, str]:
        """从 workbook.xml + workbook.xml.rels 读取 {sheet文件号: 工作表名}"""
        result: dict[str, str] = {}
        if 'xl/workbook.xml' not in names:
            return result
        try:
            # 先读 workbook.xml.rels: rId → target 映射
            rid_to_target = {}
            wb_rels_path = 'xl/_rels/workbook.xml.rels'
            if wb_rels_path in names:
                tree = ET.parse(zf.open(wb_rels_path))
                for rel in tree.findall(f'{{{REL_NS}}}Relationship'):
                    rid = rel.get('Id')
                    target = rel.get('Target')
                    if rid and target:
                        rid_to_target[rid] = target

            # 再读 workbook.xml: sheet name + r:id
            tree = ET.parse(zf.open('xl/workbook.xml'))
            for sheet in tree.findall(f'.//{{{SHEET_NS}}}sheets/{{{SHEET_NS}}}sheet'):
                name = sheet.get('name', '')
                rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                if rid and rid in rid_to_target:
                    # target 形如 "worksheets/sheet1.xml"
                    target = rid_to_target[rid]
                    fname = os.path.basename(target)  # sheet1.xml
                    num = fname.replace('sheet', '').replace('.xml', '')
                    result[num] = name
                else:
                    # 兜底：按顺序编号
                    result[str(len(result) + 1)] = name
        except Exception:
            pass
        return result

    @staticmethod
    def _resolve_target(file_path: str, target: str) -> str:
        """相对路径转绝对路径"""
        if os.path.isabs(target):
            return target
        return os.path.normpath(os.path.join(os.path.dirname(file_path), target))

    def _extract_from_sheet_xml(
        self, zf, names, sheet_xml_path, sheet_name, file_path,
        link_id_map, shared_strings, links,
    ) -> None:
        """从一个 sheet XML 文件提取所有外部引用"""
        raw_xml = zf.read(sheet_xml_path).decode('utf-8', errors='ignore')

        # 1. 公式
        for cell_ref, formula_text in self._iter_formulas(raw_xml):
            refs = self._parse_refs(formula_text, link_id_map)
            for ref in refs:
                self._add_link(links, ref, file_path, sheet_name,
                               cell_ref, "formula", formula_text)

        # 2. 超链接（从 sheet .rels 解析 r:id → URL）
        # sheet_xml_path = "xl/worksheets/sheet1.xml" → sheet1.xml.rels
        base = os.path.basename(sheet_xml_path).replace('.xml', '')
        rels_path = f"xl/worksheets/_rels/{base}.xml.rels"
        hl_targets: dict[str, str] = {}
        if rels_path in names:
            try:
                tree = ET.parse(zf.open(rels_path))
                for rel in tree.findall(f'{{{REL_NS}}}Relationship'):
                    rid = rel.get('Id')
                    target = rel.get('Target')
                    target_mode = rel.get('TargetMode')
                    if rid and target and target_mode == 'External':
                        hl_targets[rid] = target
            except Exception:
                pass

        for cell_ref, hl_id in self._iter_hyperlinks(raw_xml):
            if hl_id in hl_targets:
                url = hl_targets[hl_id]
                if url and not url.startswith("#"):
                    self._add_link(links, url, file_path, sheet_name,
                                   cell_ref, "hyperlink")

    @staticmethod
    def _iter_formulas(raw_xml: str):
        """用正则提取所有 (cell_ref, formula_text)"""
        # 匹配 <c r="A1" ...><f...>formula</f>...</c>
        # 也兼容自闭合 <f.../>（空公式）和 <f t="shared" si="N">
        f_re = re.compile(r'<f(?:\s+[^>]*)?>([^<]*)</f>')

        # 简单做法：按 <c ...>...</c> 块提取
        cell_block_re = re.compile(r'<c\s[^>]*r="([^"]+)"[^>]*>(.*?)</c>', re.DOTALL)

        for m in cell_block_re.finditer(raw_xml):
            cell_ref = m.group(1)
            inner = m.group(2)
            for f in f_re.finditer(inner):
                yield cell_ref, unescape(f.group(1))

    @staticmethod
    def _iter_hyperlinks(raw_xml: str):
        """提取超链接 (cell_ref, r:id)。超链接在 <hyperlinks> 块中。"""
        # 匹配 <hyperlink ref="B1" r:id="rId1"/>
        hl_re = re.compile(
            r'<hyperlink[^>]*ref="([^"]+)"[^>]*r:id="([^"]+)"',
        )
        for m in hl_re.finditer(raw_xml):
            yield m.group(1), m.group(2)

    # ── 兜底：用 openpyxl 提取（兼容性路径） ──

    def _extract_via_openpyxl(self, file_path: str, links: dict[str, LinkInfo]) -> None:
        link_id_map = self._read_external_link_paths_via_zip(file_path)
        wb = openpyxl.load_workbook(file_path, data_only=False)
        try:
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            for ref in self._parse_refs(cell.value, link_id_map):
                                self._add_link(links, ref, file_path, sheet_name,
                                               cell.coordinate, "formula", cell.value)
                        if cell.hyperlink and cell.hyperlink.target:
                            t = cell.hyperlink.target.strip()
                            if t and not t.startswith("#"):
                                self._add_link(links, t, file_path, sheet_name,
                                               cell.coordinate, "hyperlink")
            for path in link_id_map.values():
                if path not in links:
                    self._add_link(links, path, file_path, "", "", "external_link")
        finally:
            wb.close()

    @staticmethod
    def _read_external_link_paths_via_zip(file_path: str) -> dict[str, str]:
        try:
            with ZipFile(file_path, 'r') as zf:
                names = set(zf.namelist())
                return LinkEngine._read_external_link_paths_zip(zf, names)
        except Exception:
            return {}

    # ── 解析公式 ──

    @staticmethod
    def _parse_refs(formula: str, link_id_map: dict[str, str] | None = None) -> list[str]:
        refs: list[str] = []
        link_id_map = link_id_map or {}

        for m in _EXTERNAL_REF_RE.finditer(formula):
            quoted = m.group(1)
            id_ref = m.group(2)
            bracketed_sheet = m.group(3)
            bracketed_only = m.group(4)

            if quoted:
                if '/' in quoted or '\\' in quoted or '[' in quoted:
                    ref = LinkEngine._strip_sheet_name(quoted)
                else:
                    continue
            elif id_ref:
                ref = link_id_map.get(id_ref) or f"[{id_ref}]"
            elif bracketed_sheet:
                ref = f"[{bracketed_sheet}]"
            elif bracketed_only:
                ref = f"[{bracketed_only}]"
            else:
                continue

            if ref and ref not in refs:
                refs.append(ref)
        return refs

    @staticmethod
    def _strip_sheet_name(ref: str) -> str:
        last_bracket = ref.rfind(']')
        if last_bracket >= 0:
            return ref[:last_bracket + 1]
        return ref

    # ── 添加链接 ──

    @staticmethod
    def _add_link(links: dict, ref: str, file_path: str,
                  sheet_name: str, cell_ref: str, link_type: str,
                  full_formula: str = "") -> None:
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

    # ── 执行替换 ──

    def execute(
        self,
        files: list[str],
        replacements: dict[str, str],
        breaks: set[str],
    ) -> ExecuteResult:
        """执行替换：
        1. 修改公式中的外部引用路径
        2. 修改超链接目标
        3. 修改 xl/externalLinks/_rels/externalLink*.xml.rels 中的 Target

        执行前自动为每个文件创建备份（统一备份目录），崩溃可恢复。
        """
        import datetime as _dt
        result = ExecuteResult()
        # 统一备份目录：<首个文件所在目录>/link_backup_时间戳/
        if files:
            base = os.path.dirname(files[0])
            stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_dir = os.path.join(base, f"link_backup_{stamp}")
            os.makedirs(backup_dir, exist_ok=True)
        else:
            backup_dir = None

        for fp in files:
            try:
                # 0. 首次改动前备份（rels 和公式是两步，中间崩溃可恢复）
                if backup_dir:
                    shutil.copy2(fp, os.path.join(backup_dir, os.path.basename(fp)))

                # 1. 处理 externalLink*.xml.rels 中的路径（最关键）
                r_rels, b_rels = self._process_external_link_rels(fp, replacements, breaks)
                result.replaced += r_rels
                result.broken += b_rels

                # 2. 处理公式和超链接
                has_change, r_fb, b_fb = self._process_file(fp, replacements, breaks)
                result.replaced += r_fb
                result.broken += b_fb
                if has_change:
                    self._apply_and_save(fp, replacements, breaks)
            except Exception as e:
                result.failed += 1
                result.errors.append(f"{os.path.basename(fp)}: {e}")

        if backup_dir:
            result.backup_dir = backup_dir
        return result

    def _process_external_link_rels(
        self, fp: str, replacements: dict[str, str], breaks: set[str]
    ) -> tuple[int, int]:
        """修改 xlsx ZIP 中的 externalLink*.xml.rels 中的 Target 路径。
        返回 (replaced_count, broken_count)。
        """
        import shutil as _shutil

        r_count = 0
        b_count = 0
        modified = False

        # 用临时文件覆盖 ZIP
        tmp_path = fp + ".tmp"
        try:
            with ZipFile(fp, 'r') as zin:
                compress_type = zin.filelist[0].compress_type if zin.filelist else 0
                with ZipFile(tmp_path, 'w', compress_type) as zout:
                    for item in zin.infolist():
                        data = zin.read(item.filename)
                        # 检查是否是 externalLink*.xml.rels
                        if (item.filename.startswith('xl/externalLinks/_rels/')
                                and item.filename.endswith('.xml.rels')):
                            tree = ET.fromstring(data)
                            for rel in tree.findall(f'{{{REL_NS}}}Relationship'):
                                target = rel.get('Target', '')
                                if not target:
                                    continue
                                if 'externalLinkPath' in rel.get('Type', ''):
                                    if target in replacements:
                                        rel.set('Target', replacements[target])
                                        r_count += 1
                                        modified = True
                                    elif target in breaks:
                                        # 断开链接：将 Target 置空（使其无效）
                                        rel.set('Target', '')
                                        b_count += 1
                                        modified = True
                            if modified:
                                import xml.etree.ElementTree as _ET
                                data = _ET.tostring(
                                    tree, encoding='UTF-8', xml_declaration=True
                                )
                        zout.writestr(item, data)
            if modified:
                _shutil.move(tmp_path, fp)
            else:
                os.remove(tmp_path)
        except Exception:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
        return r_count, b_count

    def _process_file(self, fp, replacements, breaks):
        has_change = False
        r_count = 0
        b_count = 0
        wb = openpyxl.load_workbook(fp, data_only=False)
        try:
            for sn in wb.sheetnames:
                ws = wb[sn]
                for row in ws.iter_rows():
                    for cell in row:
                        changed = False
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            for _old, _new in replacements.items():
                                if _old in cell.value:
                                    r_count += 1
                                    changed = True
                            for bl in breaks:
                                if bl in cell.value:
                                    b_count += 1
                                    changed = True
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

    def _apply_and_save(self, fp, replacements, breaks):
        cached: dict = {}
        if breaks:
            wb_data = openpyxl.load_workbook(fp, data_only=True)
            try:
                for sn in wb_data.sheetnames:
                    ws = wb_data[sn]
                    cached[sn] = {cell.coordinate: cell.value
                                  for row in ws.iter_rows() for cell in row}
            finally:
                wb_data.close()

        wb = openpyxl.load_workbook(fp)
        try:
            for sn in wb.sheetnames:
                ws = wb[sn]
                for row in ws.iter_rows():
                    for cell in row:
                        if isinstance(cell.value, str) and cell.value.startswith("="):
                            new_f = cell.value
                            for old, new in replacements.items():
                                new_f = new_f.replace(old, new)
                            if new_f != cell.value:
                                cell.value = new_f
                            for bl in breaks:
                                if bl in cell.value:
                                    cv = cached.get(sn, {}).get(cell.coordinate)
                                    # 有缓存用缓存；无缓存置空（用户已确认断开）
                                    cell.value = cv if cv is not None else ""
                                    break

                        if cell.hyperlink and cell.hyperlink.target:
                            t = cell.hyperlink.target.strip()
                            if t in replacements:
                                cell.hyperlink.target = replacements[t]
                            elif t in breaks:
                                cell.hyperlink = None
            # 原子写入：先存临时文件再替换，崩溃不损坏原文件
            tmp = fp + ".tmp"
            wb.save(tmp)
            os.replace(tmp, fp)
        finally:
            wb.close()
