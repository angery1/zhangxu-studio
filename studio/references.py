"""只同步当前 Word 分页能确认的内部 PAGEREF 数字。

不更新域、不替换正文，不访问外部文件。分页进程只返回与本次正文 XML 绑定的
页码列表。书签名、标题、正文均不写入返回数据。
"""

from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from zipfile import ZipFile
from lxml import etree as ET

from .docxio import MAIN, W, DocumentError, xml, write_package

_PAGE = re.compile(
    r'^\s*PAGEREF\s+("?)((?:\w){1,80})\1\s*(?:\\h\s*)?(?:\\\*\s+(?:MERGEFORMAT|CHARFORMAT)\s*)?$', re.I
)
_NUMBER = re.compile(r"[1-9][0-9]{0,5}")
_BLOCKED = {
    W + key
    for key in (
        "ins",
        "del",
        "moveFrom",
        "moveTo",
        "sdt",
        "txbxContent",
        "object",
        "drawing",
        "fldSimple",
        "pPrChange",
        "customXml",
    )
}


@dataclass
class _Field:
    locked: bool
    body: bool = False
    code: list = field(default_factory=list)
    result: list = field(default_factory=list)
    nested: bool = False


@dataclass(frozen=True)
class Reference:
    name: str
    text: object


def _valid(node):
    return not any(e.tag in _BLOCKED for e in node.iterancestors())


def _locked(el):
    return el.get(W + "fldLock", "0").casefold() not in ("0", "off", "false")


def page_references(root):
    """跨段 TOC 的子域可以更新。只接受一个普通十进制结果、唯一的文内书签。"""
    starts = Counter()
    ids = Counter(e.get(W + "id") for e in root.iter(W + "bookmarkEnd") if _valid(e))
    begins = Counter(e.get(W + "id") for e in root.iter(W + "bookmarkStart"))
    for e in root.iter(W + "bookmarkStart"):
        name = e.get(W + "name", "")
        key = e.get(W + "id")
        starts[name.casefold()] += 1 if key and _valid(e) and begins[key] == ids[key] == 1 else 2
    stack = []
    out = []
    for el in root.iter(W + "fldChar", W + "t", W + "instrText", W + "tab", W + "br", W + "fldSimple"):
        if el.tag == W + "fldSimple":
            if stack:
                stack[-1].nested = True
            continue
        if el.tag == W + "fldChar":
            kind = el.get(W + "fldCharType")
            if kind == "begin":
                if stack:
                    stack[-1].nested = True
                in_toc = not stack or (
                    len(stack) == 1
                    and stack[0].body
                    and not stack[0].locked
                    and re.match(r"^\s*TOC\b", "".join(stack[0].code), re.I)
                )
                stack.append(_Field(not in_toc or _locked(el) or not _valid(el)))
            elif kind == "separate" and stack:
                top = stack[-1]
                top.locked |= top.body or _locked(el) or not _valid(el)
                top.body = True
            elif kind == "end" and stack:
                top = stack.pop()
                if top.locked or top.nested or not top.body or _locked(el) or not _valid(el):
                    continue
                m = _PAGE.fullmatch("".join(top.code))
                if not m or starts[m[2].casefold()] != 1 or len(top.result) != 1:
                    continue
                text = top.result[0]
                if _valid(text) and _NUMBER.fullmatch(text.text or ""):
                    out.append(Reference(m[2], text))
            else:
                return []
        elif stack:
            top = stack[-1]
            if not top.body and el.tag == W + "instrText":
                top.code.append(el.text or "")
            elif top.body and el.tag == W + "t":
                top.result.append(el)
            elif top.body and el.tag in (W + "br", W + "tab"):
                top.nested = True
    if stack:
        return []
    return out


def eligible_references(root, analysis):
    """保留原样和受保护段落也可能包含 PAGEREF。只传递允许更新的域序号。"""
    blocks = dict(zip(analysis.nodes, analysis.blocks))
    allow = []
    for i, ref in enumerate(page_references(root)):
        ancestors = [blocks[p] for p in ref.text.iterancestors() if p in blocks]
        if ancestors and all(not b.skipped and (not b.locked or b.role == "toc") for b in ancestors):
            allow.append(i)
    return tuple(allow)


def _load(source):
    with ZipFile(source) as z:
        raw = z.read(MAIN)
    return xml(raw), sha256(raw).hexdigest()


def page_index(pdf):
    return Path(pdf).with_suffix(".pages.json")


def _bookmark_reader(bookmarks):
    """同一类型库内只查询一次各成员编号，减少大量跨进程的名称查询。"""
    ids = {}

    def read(obj, member, flags, *args, reply=True):
        if member not in ids:
            ids[member] = obj.GetIDsOfNames(member)
        return obj.Invoke(ids[member], 0, flags, reply, *args)

    # 方法和属性采用同一套 Word COM 接口。保留动态分派以兼容其他版本和测试替身。
    raw = getattr(bookmarks, "_oleobj_", None)

    def page(name):
        nonlocal raw
        if raw is not None:
            try:
                item = read(raw, "Item", 1, name)
                hit = read(item, "Range", 2)
                read(hit, "Collapse", 1, 1, reply=False)
                return read(hit, "Information", 2, 1)
            except Exception:
                raw = None
        hit = bookmarks.Item(name).Range
        hit.Collapse(1)
        return hit.Information(1)

    return page


def collect_pages(doc, source, pdf, stop):
    """所有 COM 调用均在分页子进程中执行。超时、缺失和非十进制页码保留原值。"""
    root, stamp = _load(source)
    refs = page_references(root)
    if not refs:
        return
    if any(
        e.get(W + "fmt", "decimal") != "decimal" or e.get(W + "chapStyle") is not None
        for e in root.iter(W + "pgNumType")
    ):
        return
    get_page = _bookmark_reader(doc.Bookmarks)
    numbers = {}
    deadline = time.monotonic() + 14
    for item in refs:
        if item.name in numbers:
            continue
        if stop.exists():
            return
        if time.monotonic() >= deadline:
            break
        value = None
        try:
            # Range 是只读副本上的范围，Collapse(1) 定位到书签起点。
            n = get_page(item.name)  # wdActiveEndAdjustedPageNumber
            if type(n) is int and 1 <= n <= 999999:
                value = n
        except Exception:
            pass
        numbers[item.name] = value
    values = [numbers.get(r.name) for r in refs]
    if any(values):
        page_index(pdf).write_text(json.dumps({"document": stamp, "pages": values}), encoding="utf8")


def synced_copy(source, pdf, target, eligible=None):
    """导出阶段的独立步骤。无有效索引时直接复用排版副本。"""
    sidecar = page_index(pdf)
    if not Path(pdf).is_file() or not sidecar.is_file():
        return source, 0, 0
    root, stamp = _load(source)
    try:
        obj = json.loads(sidecar.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return source, 0, 0
    if not isinstance(obj, dict) or obj.get("document") != stamp:
        return source, 0, 0
    pages = obj.get("pages")
    refs = page_references(root)
    if not isinstance(pages, list) or len(pages) != len(refs):
        return source, 0, 0
    edits = []
    checked = 0
    allowed = set(eligible) if eligible is not None else None
    for i, (r, n) in enumerate(zip(refs, pages)):
        if allowed is not None and i not in allowed:
            continue
        if type(n) is not int or not 1 <= n <= 999999:
            continue
        checked += 1
        if r.text.text != str(n):
            edits.append((r.text, r.text.text, str(n)))
    if not edits:
        return source, 0, checked
    baseline = sha256(ET.tostring(root)).digest()
    for node, _, new in edits:
        node.text = new
    write_package(source, target, root, True)
    # 重新读取实际生成的包，只还原已确认的页码，其余正文 XML 必须完全一致。
    after, _ = _load(target)
    updated = page_references(after)
    if len(updated) != len(refs):
        raise DocumentError("内部引用结构有变化，已取消本次导出。")
    for old, current in zip(refs, updated):
        if old.name != current.name or old.text.text != current.text.text:
            raise DocumentError("内部页码校验失败，已取消本次导出。")
    for node, old, _ in edits:
        node.text = old
    for old, current in zip(refs, updated):
        current.text.text = old.text.text
    if sha256(ET.tostring(after)).digest() != baseline:
        raise DocumentError("页码以外的内容发生变化，已取消本次导出。")
    return target, len(edits), checked
