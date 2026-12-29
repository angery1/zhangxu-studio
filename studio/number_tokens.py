"""给题注与引用建立只读位置索引。只允许局部数字和白名单内的 SEQ 开关变更。"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from copy import deepcopy
import re

from lxml import etree as ET

from .docxio import W, M, DocumentError
from .layout_edits import XML_SPACE

# 只接受可理解的字段开关。未解析的代码保持原样交由复核。
_FORMAT = r"(?:\s+\\\*\s+(?:ARABIC|MERGEFORMAT|CHARFORMAT))*"
_SEQ = re.compile(
    r'^\s*SEQ\s+("[^"\\]{1,64}"|[\w.]{1,64})' + _FORMAT + r"(?:\s+\\[rs]\s+\d{1,6})?" + _FORMAT + r"\s*$",
    re.I,
)
_REF = re.compile(r'^\s*REF\s+("?[\w.]{1,80}"?)(?:\s+\\h|\s+\\\*\s+(?:MERGEFORMAT|CHARFORMAT))*\s*$', re.I)
_SWITCH = re.compile(r"\s+\\[rs]\s+\d{1,6}", re.I)
_ALLOWED = re.compile(
    r"[A-Za-zＡ-Ｚａ-ｚ\d一二三四五六七八九十百零〇两Ⅰ-Ⅻⅰ-ⅻ.．·‐‑–—－−﹣\- \u00a0\u2002\u2003\u2009\u202f\u3000]*"
)
_RESULT = re.compile(r"(?:[A-Z]\s*[-.]?\s*)?\d{1,6}(?:[-.]\d{1,6}){0,5}[a-zA-Z]?")
_BARRIER = {
    W + n
    for n in (
        "drawing",
        "pict",
        "object",
        "sym",
        "fldData",
        "del",
        "txbxContent",
        "sdt",
        "ins",
        "moveFrom",
        "moveTo",
        "footnoteReference",
        "endnoteReference",
    )
} | {M + "oMath", M + "oMathPara"}
_TOKEN = {
    W + n
    for n in (
        "t",
        "instrText",
        "fldChar",
        "bookmarkStart",
        "bookmarkEnd",
        "br",
        "cr",
        "tab",
        "fldSimple",
        "noBreakHyphen",
        "softHyphen",
    )
}


_SEQ_NAME = re.compile(r'^\s*SEQ\s+(?:"([^"]+)"|([\w.]+))', re.I)


def sequence_slots(root):
    """记录主文档中每个 SEQ 的实际顺序。未选中的域也可能占用同名计数器。"""
    result = {}
    counters = {}

    def note(head, code):
        m = _SEQ_NAME.match(code)
        if not m:
            return
        name = (m[1] or m[2]).casefold()
        counters[name] = counters.get(name, 0) + 1
        result[head] = counters[name]

    stack = []
    for node in root.iter(W + "fldSimple", W + "fldChar", W + "instrText"):
        if node.tag == W + "fldSimple":
            note(node, node.get(W + "instr", ""))
        elif node.tag == W + "instrText":
            if stack and stack[-1][1] is not None:
                stack[-1][1].append(node.text or "")
        else:
            op = node.get(W + "fldCharType")
            if op == "begin":
                stack.append([node, []])
            elif stack and op in ("separate", "end"):
                head, code = stack[-1]
                if code is not None:
                    note(head, "".join(code))
                stack[-1][1] = None
                if op == "end":
                    stack.pop()
    return result, counters


def require(ok):
    if not ok:
        raise DocumentError("编号范围与原文不一致，未输出副本。请重新检查编号。")


@dataclass(slots=True, eq=False)
class Field:
    a: int
    head: object
    z: int = -1
    code: list = field(default_factory=list)
    simple: bool = False
    separated: bool = False
    blocked: bool = False
    name: str = ""
    kind: str = "other"

    @property
    def instruction(self):
        if self.simple:
            return self.head.get(W + "instr", "")
        return "".join(t.text or "" for t in self.code)

    def close(self, end):
        self.z = end
        instr = self.instruction
        for kind, pattern in (("seq", _SEQ), ("ref", _REF)):
            if m := pattern.fullmatch(instr):
                self.kind = kind
                self.name = m[1].strip('"').casefold()
                break
        else:
            if re.match(r"^\s*(?:SEQ|REF)\s", instr, re.I):
                self.blocked = True
            if re.match(r"^\s*STYLEREF\s", instr, re.I):
                self.kind = "style"
        if not self.separated:
            self.blocked = True


@dataclass(slots=True)
class Piece:
    a: int
    z: int
    node: object
    owner: Field | None
    safe: bool
    link: str = ""


class Tape:
    """偏移只用于本次解析的段落。数学对象以占位符隔开，绝不拼接其左右的数字。"""

    def __init__(self, p):
        self.p = p
        self.pieces = []
        self.fields = []
        self.marks = []
        self.broken = False
        stack = []
        marks = {}
        chunks = []
        pos = 0

        def locked(el):
            return el.get(W + "fldLock", "").casefold() in ("1", "true", "on")

        def begin(head, is_simple=False):
            if stack:
                stack[-1].blocked = True
            entry = Field(
                pos, head, simple=is_simple, separated=is_simple, blocked=bool(stack) or locked(head)
            )
            self.fields.append(entry)
            stack.append(entry)
            return entry

        for child in p:
            if child.tag == W + "pPr":
                continue
            # iterwalk 的 skip_subtree 避免把文本框、公式内部和备用图当作正文。
            walk = ET.iterwalk(child, events=("start", "end"))
            for event, node in walk:
                tag = node.tag
                if event == "end":
                    if tag == W + "fldSimple":
                        if stack and stack[-1].simple and stack[-1].head is node:
                            stack.pop().close(pos)
                        else:
                            self.broken = True
                    continue
                if tag in _BARRIER:
                    walk.skip_subtree()
                    chunks.append("\ufffc")
                    pos += 1
                    if stack:
                        stack[-1].blocked = True
                    continue
                if tag not in _TOKEN:
                    continue
                if tag == W + "fldSimple":
                    begin(node, True)
                elif tag == W + "fldChar":
                    op = node.get(W + "fldCharType")
                    if op == "begin":
                        begin(node)
                    elif not stack or stack[-1].simple:
                        self.broken = True
                    elif op == "separate":
                        stack[-1].separated = True
                        stack[-1].blocked |= locked(node)
                    elif op == "end":
                        top = stack.pop()
                        top.blocked |= locked(node)
                        top.close(pos)
                    else:
                        self.broken = True
                elif tag == W + "instrText":
                    if stack and not stack[-1].separated:
                        stack[-1].code.append(node)
                    elif stack:
                        stack[-1].blocked = True
                elif tag == W + "bookmarkStart":
                    if stack:
                        stack[-1].blocked = True
                    marks[node.get(W + "id")] = (node.get(W + "name", "").casefold(), pos)
                elif tag == W + "bookmarkEnd":
                    if stack:
                        stack[-1].blocked = True
                    item = marks.pop(node.get(W + "id"), None)
                    if item and item[0]:
                        self.marks.append((*item, pos))
                elif tag == W + "t" and node.text:
                    run = node.getparent()
                    owner = stack[-1] if stack else None
                    link = child.get(W + "anchor", "").casefold() if child.tag == W + "hyperlink" else ""
                    inside = child.tag in (W + "r", W + "fldSimple") or bool(link)
                    safe = (
                        inside
                        and run.tag == W + "r"
                        and run.find(f"{W}rPr/{W}vanish") is None
                        and run.find(f"{W}rPr/{W}vertAlign") is None
                        and (owner is None or owner.separated)
                    )
                    end = pos + len(node.text)
                    self.pieces.append(Piece(pos, end, node, owner, safe, link))
                    chunks.append(node.text)
                    pos = end
                elif tag in {W + "br", W + "cr", W + "tab", W + "noBreakHyphen", W + "softHyphen"}:
                    chunks.append(
                        "\t" if tag == W + "tab" else "\n" if tag in (W + "br", W + "cr") else "\u2011"
                    )
                    pos += 1
        self.text = "".join(chunks)
        self.broken |= bool(stack)

    def parts(self, a, z):
        return [p for p in self.pieces if p.a < z and p.z > a]

    def plain(self, a, z, owner=None):
        if a == z:
            return True
        parts = self.parts(a, z)
        return (
            not self.broken
            and all(p.safe and p.owner is owner for p in parts)
            and sum(min(z, p.z) - max(a, p.a) for p in parts) == z - a
            and _ALLOWED.fullmatch(self.text[a:z]) is not None
            and not any(a < edge < z for _, s, e in self.marks for edge in (s, e))
        )

    def direct_child(self, field):
        obj = field.head
        if obj.tag == W + "fldChar":
            obj = obj.getparent()
        if obj.getparent() is not self.p:
            return None
        if obj.tag == W + "r" and any(e.tag not in (W + "rPr", W + "fldChar") for e in obj):
            return None
        return obj

    def number_field(self, a, z):
        """仅支持字面前缀 + 单个 SEQ 数字，或与当前章节匹配的 STYLEREF 前缀。"""
        owners = {p.owner for p in self.parts(a, z) if p.owner}
        seq = [f for f in owners if f.kind == "seq"]
        style = [f for f in owners if f.kind == "style"]
        if (
            not self.broken
            and len(seq) == 1
            and len(style) <= 1
            and len(owners) == 1 + len(style)
            and not any(f.blocked for f in owners)
        ):
            f = seq[0]
            if (
                a <= f.a < f.z == z
                and self.text[f.a : z].isdecimal()
                and self.direct_child(f) is not None
                and self.plain(f.a, z, f)
            ):
                if style:
                    h = style[0]
                    if h.a == a and h.z < f.a and self.text[a : h.z].isdecimal() and self.plain(h.z, f.a):
                        return f, h
                elif self.plain(a, f.a):
                    return f, None
        return None, None


class NumberEdits:
    """独立的变更日志，在原有内容校验前可逆还原。修改入口只接受编号和 SEQ 的计数开关。"""

    def __init__(self):
        self.history = {}
        self.caption_refs = {}  # 已改号的 REF，供排版后按书签核对显示间距。
        self.inserted = []

    def _set(self, node, key, value):
        require(
            (node.tag in (W + "t", W + "instrText") and key in (None, XML_SPACE))
            or (node.tag == W + "fldSimple" and key == W + "instr")
        )
        old = node.text if key is None else node.get(key)
        if old == value:
            return
        self.history[node, key] = (self.history.get((node, key), (old, old))[0], value)
        self._write(node, key, value)

    @staticmethod
    def _write(node, key, val):
        if key is None:
            node.text = val
        elif val is None:
            node.attrib.pop(key, None)
        else:
            node.set(key, val)

    def replace(self, tape, a, z, new, owner=None):
        old = tape.text[a:z]
        if old == new:
            return
        require(
            0 <= a < z <= len(tape.text)
            and tape.plain(a, z, owner)
            and _ALLOWED.fullmatch(new)
            and len(new) <= 40
        )
        parts = tape.parts(a, z)
        for i, part in enumerate(parts):
            n = part.node
            text = n.text or ""
            off, end = max(0, a - part.a), min(z, part.z) - part.a
            require(text[off:end] == tape.text[max(a, part.a) : min(z, part.z)])
            result = text[:off] + (new if i == 0 else "") + text[end:]
            if result[:1].isspace() or result[-1:].isspace():
                self._set(n, XML_SPACE, "preserve")
            self._set(n, None, result)

    def _counter(self, f, value):
        code = f.instruction
        require(f.kind == "seq" and _SEQ.fullmatch(code) and not f.blocked)
        original = _SWITCH.search(code)
        if value is None:
            newcode = _SWITCH.sub("", code)
        else:
            require(0 < value <= 999999)
            switch = " \\r " + str(value)
            if original:
                newcode = code[: original.start()] + switch + code[original.end() :]
            else:
                pos = len(code.rstrip())
                newcode = code[:pos] + switch + code[pos:]
        require(_SEQ.fullmatch(newcode))
        if newcode == code:
            return
        if f.simple:
            self._set(f.head, W + "instr", newcode)
        else:
            for i, n in enumerate(f.code):
                self._set(n, None, newcode if i == 0 else "")
                if i == 0:
                    self._set(n, XML_SPACE, "preserve")

    def number(self, tape, a, z, new, reset=False):
        require(_RESULT.fullmatch(new))
        seq, style = tape.number_field(a, z)
        if not seq:
            self.replace(tape, a, z, new)
            return
        m = re.fullmatch(r"(.*?)([0-9]+)", new)
        require(m)
        prefix, tail = m.groups()
        self.replace(tape, seq.a, seq.z, tail, seq)
        self._counter(seq, int(tail) if reset else None)
        start = a
        if style:
            require(prefix.startswith(tape.text[style.a : style.z]))
            prefix = prefix[style.z - style.a :]
            start = style.z
        if start < seq.a:
            self.replace(tape, start, seq.a, prefix)
        elif prefix:
            anchor = tape.direct_child(seq)
            require(anchor is not None and _ALLOWED.fullmatch(prefix))
            run = ET.Element(W + "r")
            template = anchor.find(W + "rPr")
            if template is None:
                first = tape.parts(seq.a, seq.z)[0].node.getparent()
                template = first.find(W + "rPr")
            if template is not None:
                run.append(deepcopy(template))
            ET.SubElement(run, W + "t").text = prefix
            anchor.addprevious(run)
            self.inserted.append((run, prefix))

    @contextmanager
    def restored(self):
        removed = []
        for (n, key), (before, after) in self.history.items():
            actual = n.text if key is None else n.get(key)
            require(actual == after and n.getparent() is not None)
            self._write(n, key, before)
        for r, prefix in reversed(self.inserted):
            require(
                r.tag == W + "r"
                and len(r.findall(W + "t")) == 1
                and r.find(W + "t").text == prefix
                and all(n.tag in (W + "t", W + "rPr") for n in r)
            )
            parent = r.getparent()
            removed.append((parent, parent.index(r), r))
            parent.remove(r)
        try:
            yield
        finally:
            for parent, i, run in reversed(removed):
                parent.insert(i, run)
            for (n, key), (_, value) in self.history.items():
                self._write(n, key, value)
