"""只在工作副本中操作 OPC 包。无修改时复制源包，修改时逐项流式转存。"""

from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
from copy import copy

from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
VAL = W + "val"
MAIN = "word/document.xml"
STYLES = "word/styles.xml"
CHUNK = 1024 * 1024


class DocumentError(ValueError):
    pass


def xml(data):
    root = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
    if root.getroottree().docinfo.doctype:
        raise DocumentError("文档包含不支持的 XML 声明，已停止读取。")
    return root


def val(element, path, default=None):
    if element is None:
        return default
    child = element.find(path)
    return child.get(VAL, default) if child is not None else default


def flag(element, path, default=False):
    if element is None:
        return default
    child = element.find(path)
    if child is None:
        return default
    return child.get(VAL, "true").lower() not in ("0", "false", "off", "no")


def digest(path):
    with open(path, "rb") as f:
        return sha256_stream(f)


def sha256_stream(f, target=None):
    h = sha256()
    while b := f.read(CHUNK):
        h.update(b)
        if target is not None:
            target.write(b)
    return h.hexdigest()


def snapshot(source: Path, target: Path):
    try:
        if source.name.startswith("~$"):
            raise DocumentError("这是 Word 的锁定文件，请打开对应的正式文档。")
        if not source.is_file():
            raise DocumentError("文件不存在或不可读。")
        if source.suffix.lower() not in (".docx", ".doc"):
            raise DocumentError("请打开 .docx 或 .doc 文稿。含宏文件请先在 Word 中另存为无宏的 .docx。")
        with source.open("rb") as src, target.open("xb") as dst:
            start = os.fstat(src.fileno())
            result = sha256_stream(src, dst)
            end = os.fstat(src.fileno())
            if (start.st_mtime_ns, start.st_size) != (end.st_mtime_ns, end.st_size):
                raise DocumentError("原稿在读取时发生了变化，请保存后重新打开。")
            return result
    except PermissionError:
        raise DocumentError("无法读取原稿。请检查访问权限或关闭独占该文件的程序。") from None


def same_file(a: Path, b: Path):
    if a.resolve() == b.resolve():
        return True
    return a.exists() and b.exists() and a.samefile(b)


def atomic_output(data: Path | bytes, dest: Path, original=None, overwrite=False):
    """写到目标目录内的临时文件后提交。源文件含硬链接、符号链接始终禁写。"""
    if original is not None and same_file(original, dest):
        raise DocumentError("这里是原稿，请选择其他文件名。")
    if dest.exists() and not overwrite:
        raise FileExistsError("目标文件已存在，请换一个名称。")
    fd, name = tempfile.mkstemp(dir=dest.parent, prefix=".zhangxu-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            if isinstance(data, bytes):
                f.write(data)
            else:
                with data.open("rb") as src:
                    shutil.copyfileobj(src, f, CHUNK)
            f.flush()
            os.fsync(f.fileno())
        if overwrite:
            os.replace(name, dest)
        elif os.name == "nt":
            os.rename(name, dest)
        else:
            os.link(name, dest)
    finally:
        Path(name).unlink(missing_ok=True)


@dataclass(slots=True)
class Package:
    document: ET._Element
    styles: ET._Element | None
    notice: str = ""
    proof_block: str = ""
    numbering: ET._Element | None = None
    theme_fonts: dict | None = None
    media: dict | None = None
    reusable: bool = True


def theme_fonts(z, names, settings):
    """解析 Word 文档主题中的拉丁与东亚字体，优先采纳文稿自己的主题语言。"""
    theme = next((n for n in sorted(names) if re.fullmatch("word/theme/theme[0-9]*\\.xml", n, re.I)), None)
    if not theme or z.getinfo(theme).file_size > 4 * 1024**2:
        return {}
    language = settings.find(W + "themeFontLang") if settings is not None else None
    locale = language.get(W + "eastAsia", "zh-CN") if language is not None else "zh-CN"
    script = {"zh-TW": "Hant", "zh-HK": "Hant", "zh-MO": "Hant", "ja-JP": "Jpan", "ko-KR": "Hang"}.get(
        locale, "Hans"
    )
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    root = xml(z.read(theme))
    result = {}
    for family in ("major", "minor"):
        item = root.find(f".//{ns}fontScheme/{ns}{family}Font")
        if item is None:
            continue
        western = item.find(ns + "latin")
        if western is not None and western.get("typeface"):
            result[family + "Ascii"] = result[family + "HAnsi"] = western.get("typeface")
        ea = item.find(ns + "ea")
        if ea is None or not ea.get("typeface"):
            ea = next((n for n in item.iterchildren(ns + "font") if n.get("script") == script), None)
        if ea is not None and ea.get("typeface"):
            result[family + "EastAsia"] = ea.get("typeface")
    return result


def _field_codes(node):
    return (
        "".join(t.text or "" for t in node.iter(W + "instrText")),
        " ".join(t.get(W + "instr", "") for t in node.iter(W + "fldSimple")),
    )


def _volatile_fields(node):
    # 同一个包在不同时间、路径或用户环境中可得到不同的值。跳过跨任务复用。
    return any(
        re.search(
            r"\b(?:DATE|TIME|PRINTDATE|FILENAME|FILESIZE|USERNAME|USERINITIALS|USERADDRESS|AUTOTEXT|ASK|FILLIN|DDEAUTO|MERGEFIELD|MERGEREC|MERGESEQ)\b",
            text,
            re.I,
        )
        for text in _field_codes(node)
    )


def _external_fields(node):
    codes = _field_codes(node)
    return any(
        re.search(r"\b(?:DDE(?:AUTO)?|INCLUDETEXT|INCLUDEPICTURE|LINK|DATABASE|RD)\s", code, re.I)
        for code in codes
    )


def read_package(path):
    try:
        with ZipFile(path) as z:
            entries = z.infolist()
            if len(entries) > 25000 or sum(m.file_size for m in entries) > 3 * 1024**3:
                raise DocumentError("文档展开后过大，建议拆分为章节后处理。")
            names = {m.filename for m in entries}
            if len(names) != len(entries) or any(m.flag_bits & 1 for m in entries):
                raise DocumentError("文件包含重复或加密的部件，请用 Word 重新另存。")
            if not {MAIN, "[Content_Types].xml"}.issubset(names):
                raise DocumentError("未找到标准 Word 正文。请将文件另存为 .docx。")
            if any(n.lower().startswith("_xmlsignatures/") for n in names):
                raise DocumentError("检测到数字签名，排版会使签名失效。请使用未签名的副本。")
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise DocumentError("此文档包含宏，请先另存为无宏的 .docx。")
            if any(
                m.file_size > 64 * 1024**2
                for m in entries
                if m.filename in (MAIN, STYLES, "word/numbering.xml")
                or m.filename.endswith(".rels")
                or m.filename == "word/settings.xml"
            ):
                raise DocumentError("正文或样式数据超过 64 MB，建议拆分为章节。")
            settings = None
            if "word/settings.xml" in names:
                settings = xml(z.read("word/settings.xml"))
                protect = settings.find(W + "documentProtection")
                if protect is not None and protect.get(W + "enforcement", "0") in ("1", "true", "on"):
                    raise DocumentError("文档已启用编辑保护，请在 Word 中确认权限后再处理。")
            root = xml(z.read(MAIN))
            if root.tag != W + "document" or root.find(W + "body") is None:
                raise DocumentError("该格式暂不支持，请在 Word 中另存为常规的 Word 文档（.docx）。")
            styles = xml(z.read(STYLES)) if STYLES in names else None
            notice = ""
            block = ""
            from .media import media_links

            media = {}
            for name in names:
                if name.endswith(".rels"):
                    relations = xml(z.read(name))
                    if name == "word/_rels/document.xml.rels":
                        media = media_links(relations, names)
                    for rel in relations:
                        if rel.get("TargetMode", "").strip().casefold() == "external" and not rel.get(
                            "Type", ""
                        ).endswith("/hyperlink"):
                            block = "文档有外部对象或链接模板。为避免加载外部资源，仅显示段落对照。"
            if any("activex/" in n.lower() for n in names) or root.find(".//" + W + "altChunk") is not None:
                block = "文档含外部内容块或控件，已关闭自动 Word 分页。"
            related = [
                n
                for n in names
                if re.fullmatch(r"word/(?:header\d*|footer\d*|footnotes|endnotes|comments)\.xml", n, re.I)
            ]
            reusable = not _volatile_fields(root)
            external = _external_fields(root)
            for n in related:
                if z.getinfo(n).file_size > 16 * 1024**2:
                    external = True
                    break
                part = xml(z.read(n))
                reusable = reusable and not _volatile_fields(part)
                external = external or _external_fields(part)
            if external:
                block = "检测到引用外部数据的域。保留域代码，仅显示段落对照。"
            if any(root.find(".//" + W + k) is not None for k in ("del", "ins", "moveFrom", "moveTo")):
                notice = "检测到修订，相关段落保持原样。"
            numbering = xml(z.read("word/numbering.xml")) if "word/numbering.xml" in names else None
            return Package(
                root,
                styles,
                notice,
                block,
                numbering,
                theme_fonts(z, names, settings),
                media,
                reusable and not block,
            )
    except BadZipFile:
        raise DocumentError("无法解包。文件可能已加密、损坏，或实际是 .doc。请用 Word 另存为 .docx。") from None
    except ET.XMLSyntaxError as exc:
        raise DocumentError(f"文档的 XML 格式有误（第 {exc.lineno} 行）。请在 Word 中修复后再试。") from None


def write_package(source, target, document, changed):
    """不经通用 DOCX 库重建关系。逐部件检查写入后的未压缩字节。"""
    if not changed:
        shutil.copyfile(source, target)
        if digest(source) != digest(target):
            raise DocumentError("复制校验失败。")
        with ZipFile(target) as z:
            if z.testzip():
                raise DocumentError("文档部件校验未通过。")
            return len(z.infolist()) - 1
    return _copy_parts(source, target, document)[0] - 1


def _write_document(package, info, document):
    """让序列化器直接写入 ZIP，同时记录完整的未压缩内容摘要。"""
    checksum = sha256()

    class Writer:
        def write(self, data):
            checksum.update(data)
            return dst.write(data)

    with package.open(info, "w") as dst:
        writer = Writer()
        if document.getprevious() is not None or document.getnext() is not None:
            # ElementTree 会额外输出根节点之外的注释或处理指令。此时沿用逐元素序列化。
            writer.write(ET.tostring(document, encoding="UTF-8", xml_declaration=True, standalone=True))
        else:
            ET.ElementTree(document).write(writer, encoding="UTF-8", xml_declaration=True, standalone=True)
    return checksum.hexdigest()


def _copy_parts(source, target, document):
    hashes = {}
    with (
        ZipFile(source) as old,
        target.open("xb") as stream,
        ZipFile(stream, "w", allowZip64=True, compresslevel=3) as new,
    ):
        new.comment = old.comment
        for info in old.infolist():
            name = info.filename
            meta = copy(info)
            if name == MAIN:
                if document is None:
                    continue
                hashes[name] = _write_document(new, meta, document)
            else:
                # 图片本身已经采用了压缩编码。对上一轮 DEFLATE 只节约很少空间的大图，
                # 以原始媒体字节流存入新的 ZIP，仍完整读取并按 SHA-256 核对每个部件。
                if (
                    info.file_size >= 512 * 1024
                    and info.compress_type == ZIP_DEFLATED
                    and info.compress_size >= info.file_size * 0.98
                    and name.startswith("word/media/")
                    and name.rsplit(".", 1)[-1].lower()
                    in ("png", "jpg", "jpeg", "gif", "webp", "tiff", "tif", "pdf")
                ):
                    meta.compress_type = ZIP_STORED
                with old.open(info) as src, new.open(meta, "w") as dst:
                    hashes[name] = sha256_stream(src, dst)
        length = stream.tell()
    with ZipFile(target) as z:
        if len(z.namelist()) != len(hashes) or set(z.namelist()) != set(hashes):
            raise DocumentError("输出包的部件清单发生了意外变化。")
        for name, expected in hashes.items():
            with z.open(name) as f:
                if sha256_stream(f) != expected:
                    raise DocumentError(f"校验未通过，部件 {name} 有变化。")
    return len(hashes), length


def _prefix_checksum(path, length):
    h = sha256()
    with path.open("rb") as stream:
        while length:
            chunk = stream.read(min(length, CHUNK))
            if not chunk:
                raise DocumentError("工作副本的媒体部件不完整。")
            length -= len(chunk)
            h.update(chunk)
        # 调用方继续读取已打开的文件，避免为完整包摘要再读取图片。
        prefix = h.hexdigest()
        while chunk := stream.read(CHUNK):
            h.update(chunk)
    return prefix, h.hexdigest()


def _manifest(package):
    return tuple(
        (
            e.filename,
            e.header_offset,
            e.file_size,
            e.compress_size,
            e.compress_type,
            e.CRC,
            e.flag_bits,
            e.extra,
            e.external_attr,
            e.comment,
        )
        for e in package.infolist()
        if e.filename != MAIN
    )


class VerifiedParts:
    """大型文稿同一会话复用已逐项验证过的非正文部件。

    首次逐项校验解包内容，留下只读的非正文部件包。后续仍从原稿读取正文，
    对新包复核每个部件的元数据与完整的物理字节区间，单独核对新正文。
    """

    def __init__(self, path, key):
        self.path = path
        self.key = key
        self.ready = False
        self.output_key = ""

    def _prepare(self, source):
        _, self.length = _copy_parts(source, self.path, None)
        with ZipFile(self.path) as z:
            self.checked = _manifest(z)
            self.comment = z.comment
        with ZipFile(source) as z:
            self.info = copy(z.getinfo(MAIN))
        self.checksum, _ = _prefix_checksum(self.path, self.length)
        self.ready = True

    def write(self, source, target, document):
        if not self.ready:
            self._prepare(source)
        with self.path.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst, CHUNK)
        try:
            with ZipFile(target, "a", allowZip64=True) as updated:
                if (
                    _manifest(updated) != self.checked
                    or MAIN in updated.namelist()
                    or updated.comment != self.comment
                ):
                    raise DocumentError("工作副本的部件目录发生变化，请重新读取原稿。")
                expected = _write_document(updated, copy(self.info), document)
            with ZipFile(target) as updated:
                if (
                    _manifest(updated) != self.checked
                    or updated.getinfo(MAIN).header_offset != self.length
                    or len(updated.infolist()) != len(self.checked) + 1
                    or updated.comment != self.comment
                ):
                    raise DocumentError("文稿部件校验异常，请重新读取原稿。")
                with updated.open(MAIN) as content:
                    if sha256_stream(content) != expected:
                        raise DocumentError("工作副本的正文校验异常，请重新读取原稿。")
            before, self.output_key = _prefix_checksum(target, self.length)
            if before != self.checksum:
                raise DocumentError("非正文部件发生意外变化，已取消排版。")
        except BadZipFile:
            raise DocumentError("工作副本部件无效，请重新读取原稿。") from None
        return len(self.checked)
