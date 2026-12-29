"""题注空白与原生公式的可逆直接格式。还原允许修改的项后再核对整份文档。"""

from __future__ import annotations

from contextlib import contextmanager

from .captions import edits_for, parse_caption
from .wordattrs import ensure, put
from .docxio import DocumentError, M, W

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
SEPARATORS = frozenset(" \u00a0\u3000\u2002\u2003\u2009\u202f-－.．·–—‐‑−﹣")


class LayoutEdits:
    def __init__(self):
        self.values = {}
        self.inserted = []

    @staticmethod
    def _value(node, key):
        return node.text if key is None else node.get(key)

    @staticmethod
    def _set(node, key, value):
        if key is None:
            node.text = value
        elif value is None:
            node.attrib.pop(key, None)
        else:
            node.set(key, value)

    def _change(self, node, key, value):
        old = self._value(node, key)
        if old == value:
            return False
        original = self.values.get((node, key), (old, old))[0]
        self.values[node, key] = original, value
        self._set(node, key, value)
        return True

    def replace_gap(self, node, start, end, new):
        text = node.text or ""
        if (
            node.tag != W + "t"
            or not 0 <= start <= end <= len(text)
            or not set(text[start:end] + new) <= SEPARATORS
        ):
            raise DocumentError("题注范围超出间隔或连接符，已停止输出。")
        value = text[:start] + new + text[end:]
        if value[:1].isspace() or value[-1:].isspace():
            self._change(node, XML_SPACE, "preserve")
        self._change(node, None, value)

    def stop_position(self, tab, value):
        if (
            tab.tag != W + "tab"
            or tab.getparent().tag != W + "tabs"
            or not 0 < value <= 31680
            or tab.get(W + "val") not in ("center", "right")
            or not tab.get(W + "pos", "").isdigit()
        ):
            raise DocumentError("制表位无效，已停止排版。")
        return self._change(tab, W + "pos", str(value))

    def math_property(self, node, value):
        if node.tag == M + "jc" and value in ("center", "left", "right"):
            return self._change(node, M + "val", value)
        if node.tag in (W + "sz", W + "szCs") and isinstance(value, int) and 2 <= value <= 192:
            return self._change(node, W + "val", str(value))
        raise DocumentError("无效的公式格式。")

    def add(self, element):
        if element.tag not in (W + "rPr", W + "sz", W + "szCs", M + "oMathParaPr", M + "jc", W + "tab"):
            raise DocumentError("公式格式节点无效。")
        self.inserted.append(element)
        return element

    @contextmanager
    def restored(self):
        detached = []
        for (node, key), (old, new) in self.values.items():
            if self._value(node, key) != new:
                raise DocumentError("题注或数学格式发生意外更改。")
            self._set(node, key, old)
        for e in reversed(self.inserted):
            # 只撤回刚才创建的空格式节点。任何额外子树都应触发保护校验。
            if (
                len(e)
                or e.text
                or (e.attrib and (e.tag != W + "tab" or not set(e.attrib) <= {W + "val", W + "pos"}))
            ):
                raise DocumentError("公式格式包含未预期的内容。")
            parent = e.getparent()
            detached.append((parent, parent.index(e), e))
            parent.remove(e)
        try:
            yield
        finally:
            for parent, i, e in reversed(detached):
                parent.insert(i, e)
            for (node, key), (_, new) in self.values.items():
                self._set(node, key, new)


def _parts(p):
    """为可编辑文本建立偏移。域结果、超链接、上标和批注不作为修改落点。"""
    pos = depth = 0
    for child in p:
        if child.tag == W + "pPr":
            continue
        ordinary = child.tag == W + "r" and child.find(f"{W}rPr/{W}vertAlign") is None
        for node in child.iter(W + "t", W + "fldChar"):
            if node.tag == W + "fldChar":
                if node.get(W + "fldCharType") == "begin":
                    depth += 1
                elif node.get(W + "fldCharType") == "end":
                    depth = max(0, depth - 1)
            elif node.text:
                end = pos + len(node.text)
                yield pos, end, node, ordinary and not depth and node.getparent() is child
                pos = end


def caption_layout(p, b, opts, edits, changes):
    role = b.role
    if all(getattr(opts, role + "_" + part) == "keep" for part in ("label_gap", "title_gap", "join")):
        return
    if (
        b.assets
        or b.cross_reference
        or b.numbered
        or b.table >= 0
        or p.find(".//" + W + "hyperlink") is not None
    ):
        return
    if any(n.getparent().tag == W + "r" for n in p.iter(W + "br", W + "cr", W + "tab")):
        b.outcome = "保留题注中的换行、制表位和编号。"
        return
    pieces = list(_parts(p))
    text = "".join(n.text for _, _, n, _ in pieces)
    if text.strip() != (b.number_text or b.text):
        return
    # Word 默认会在汉字和数字之间追加四分之一字的间距，需与用户的显式间隔一致。
    if getattr(opts, role + "_label_gap") != "keep":
        hit = parse_caption(text, "题注")
        if hit and hit.role == role and hit.match and not hit.match["label"][0].isascii():
            first = hit.match["id"][0]
            if first.isascii() and put(
                ensure(p, "pPr"), "autoSpaceDN" if first.isdigit() else "autoSpaceDE", 0
            ):
                changes.add("中西文间距")
    updated = text
    skipped = False
    bookmarked = b.fields or p.find(W + "bookmarkStart") is not None or p.find(W + "bookmarkEnd") is not None
    for start, end, gap in edits_for(text, role, opts):
        old = text[start:end]
        if not set(old + gap) <= SEPARATORS:
            skipped = True
            continue
        delimiter = bool((old + gap).strip())
        if delimiter and bookmarked:
            skipped = True
            continue
        if start == end:
            # 空隙恰好在域边界时，只写入相邻普通文字，域代码和结果完全不动。
            use = [x for x in pieces if x[3] and x[0] <= start < x[1]]
            if not use:
                use = [x for x in pieces if x[3] and x[1] == start]
        else:
            use = [x for x in pieces if x[0] < end and x[1] > start]
        if not use or any(not ok for _, _, _, ok in use):
            skipped = True
            continue
        for i, (a, z, node, _) in enumerate(use):
            edits.replace_gap(node, max(start - a, 0), min(end, z) - a, gap if i == 0 else "")
        updated = updated[:start] + gap + updated[end:]
        changes.add("编号连接符" if delimiter else "题注间隔")
    if updated != text:
        b.caption_text = updated.strip()
        b.outcome = ("题注预览  " + b.caption_text[:80]).strip()
    if skipped:
        b.outcome = (b.outcome + "  已保留涉及域、书签或特殊字符的编号格式。").strip()
