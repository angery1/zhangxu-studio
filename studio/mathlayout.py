"""只调整独立公式的版面；不拆分或重组数学表达式。"""

from __future__ import annotations

import re
from lxml import etree as ET

from .docxio import M, W
from .equations import SEQ_MATH
from .wordattrs import attr, ensure, put


def _font_size(p, size, edits):
    changed = False
    for math in p.iter(M + "oMath"):
        for run in math.iter(M + "r"):
            if run.find(M + "t") is None:
                continue
            rp = run.find(W + "rPr")
            if rp is None:
                rp = edits.add(ET.Element(W + "rPr"))
                run.insert(int(run.find(M + "rPr") is not None), rp)
            for tag in ("sz", "szCs"):
                e = rp.find(W + tag)
                if e is None:
                    e = edits.add(ensure(rp, tag))
                changed |= edits.math_property(e, round(size * 2))
    return changed


def _align(p, pp, alignment, edits):
    changed = put(pp, "jc", alignment)
    for group in p.findall(M + "oMathPara"):
        props = group.find(M + "oMathParaPr")
        if props is None:
            props = edits.add(ET.Element(M + "oMathParaPr"))
            group.insert(0, props)
        jc = props.find(M + "jc")
        if jc is None:
            jc = edits.add(ET.SubElement(props, M + "jc"))
        changed |= edits.math_property(jc, alignment)
    if pp.find(W + "ind") is not None and any(
        pp.find(W + "ind").get(W + k) for k in ("hanging", "hangingChars")
    ):
        return changed
    ind = ensure(pp, "ind")
    for k in ("firstLine", "firstLineChars"):
        changed |= attr(ind, k, "0")
    return changed


def _number_tabs(p, pp, b, width, edits):
    """只接受一个顶层 oMath 和在其后独立成串的编号。原有复杂制表位不动。"""
    math = p.find(M + "oMath")
    if not width or width > 31680 or math is None or b.formula != 1 or b.original.get("hanging"):
        return None
    if b.fields and (not SEQ_MATH.search(b.seq) or b.cross_reference):
        return None
    if any(n.tag in (W + "br", W + "cr", W + "hyperlink", W + "sym") for n in p.iter()):
        return None
    ind = pp.find(W + "ind")
    if ind is not None and any(
        ind.get(W + k, "0") != "0" for k in ("left", "right", "start", "end", "leftChars", "rightChars")
    ):
        return None
    idx = p.index(math)
    pre, post = p[:idx], p[idx + 1 :]
    if any(
        any((t.text or "").strip() for t in child.iter(W + "t"))
        or any(True for _ in child.iter(W + "fldChar", W + "fldSimple", W + "instrText"))
        for child in pre
        if child.tag != W + "pPr"
    ):
        return None
    if not any((t.text or "").strip() for child in post for t in child.iter(W + "t")):
        return None
    leading = sum(1 for child in pre if child.tag == W + "r" for _ in child.iter(W + "tab"))
    trailing = [
        t
        for child in post
        for t in child.iter(W + "t", W + "tab", W + "fldChar", W + "instrText")
        if t.tag != W + "t" or (t.text or "").strip()
    ]
    remaining = sum(1 for t in trailing if t.tag == W + "tab")
    if leading > 1 or remaining > 1 or remaining and trailing[0].tag != W + "tab":
        return None
    tabs = pp.find(W + "tabs")
    desired = (("center", width // 2), ("right", width))
    if tabs is not None:
        if len(tabs) != 2 or any(
            x.tag != W + "tab"
            or x.get(W + "val") != kind
            or not x.get(W + "pos", "").isdigit()
            or x.get(W + "leader", "none") != "none"
            for x, (kind, _) in zip(tabs, desired)
        ):
            return None
    elif b.original.get("tabs"):
        return None
    changed = False
    if tabs is None:
        tabs = ensure(pp, "tabs")
        for kind, pos in desired:
            edits.add(ET.SubElement(tabs, W + "tab", {W + "val": kind, W + "pos": str(pos)}))
        changed = True
    else:
        for tab, (_, pos) in zip(tabs, desired):
            changed |= edits.stop_position(tab, pos)
    for count, offset in ((remaining, 1), (leading, 0)):
        if not count:
            run = ET.Element(W + "r")
            edits.add(ET.SubElement(run, W + "tab"))
            p.insert(p.index(math) + offset, run)
            changed = True
    changed |= put(pp, "jc", "left")
    ind = ensure(pp, "ind")
    for key in ("firstLine", "firstLineChars", "left", "right"):
        changed |= attr(ind, key, "0")
    return changed


def format_math(node, b, opts, width, edits):
    if (
        b.kind != "paragraph"
        or b.table >= 0
        or b.skipped
        or b.has_ole
        or b.floats
        or b.assets
        or b.math_kind not in ("text", "numbered", "display")
        or b.numbered
        or b.front
        and opts.protect_front
        or b.cross_reference
        or node.find(f"{W}pPr/{W}sectPr") is not None
        or node.find(".//" + W + "pict") is not None
    ):
        return
    if b.fields:
        if not SEQ_MATH.search(b.seq) or b.math_kind != "numbered":
            return
        instructions = "".join(e.text or "" for e in node.iter(W + "instrText"))
        instructions += " " + " ".join(e.get(W + "instr", "") for e in node.iter(W + "fldSimple"))
        if len(re.findall(r"\b(?:SEQ|STYLEREF)\s", instructions, re.I)) != b.fields:
            return
    opts_active = (
        opts.space_equations
        or opts.equation_keep
        or opts.equation_minimum
        or opts.equation_size
        or opts.equation_align != "keep"
        or opts.equation_number_right
        and b.math_kind == "numbered"
    )
    if not opts_active:
        return
    pp = ensure(node, "pPr")
    changes = []
    target = dict(b.original)
    if opts.space_equations:
        spacing = ensure(pp, "spacing")
        for key, name in (("before", "段前"), ("after", "段后")):
            v = getattr(opts, "equation_" + key)
            if (
                attr(spacing, key, round(v * 20))
                | attr(spacing, key + "Lines", None)
                | attr(spacing, key + "Autospacing", "0")
            ):
                changes.append(name)
            target[key], target[key + "_unit"] = v, "pt"
    if opts.equation_keep:
        if put(pp, "keepLines"):
            changes.append("段中不分页")
        target["keep_lines"] = True
    minimum = opts.equation_minimum
    if (
        not minimum
        and (opts.equation_size or opts.equation_number_right)
        and b.original.get("line_mode") == "exact"
    ):
        minimum = b.original.get("line") or 1
    if minimum:
        spacing = ensure(pp, "spacing")
        if (
            attr(spacing, "lineRule", "atLeast")
            | attr(spacing, "line", round(minimum * 20))
            | put(pp, "snapToGrid", 0)
        ):
            changes.append("最小行距")
        target.update(line=minimum, line_mode="atLeast")
    if opts.equation_size and b.formula:
        if _font_size(node, opts.equation_size, edits):
            changes.append("公式字号")
        target["size"] = opts.equation_size
    has_tabs = any(True for r in node.iterchildren(W + "r") for _ in r.iter(W + "tab"))
    if b.math_kind == "numbered" and opts.equation_number_right:
        changed = _number_tabs(node, pp, b, width, edits)
        if changed is None:
            b.review = "保留复杂编号布局。请核对原制表位、分栏或公式组。"
        else:
            if changed:
                changes.append("公式居中、编号靠右")
            target.update(align="center", indent=0)
    elif opts.equation_align != "keep" and not has_tabs and not b.fields:
        if _align(node, pp, opts.equation_align, edits):
            changes.append("公式对齐")
        target["align"] = opts.equation_align
    if changes:
        b.modified, b.target = tuple(changes), target
        b.outcome = "、".join(changes) + "。保留数学内容、编号和域。"
