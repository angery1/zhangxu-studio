"""可审计的局部 OOXML 改写。只在选定的直接格式上打补丁。"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from contextlib import nullcontext
from dataclasses import dataclass, asdict, replace
from hashlib import sha256
from pathlib import Path
import re
import time

from lxml import etree as ET

from .analysis import Block, analyze, Styles, LEVEL_NAME, _ordinal
from .docxio import W, M, DocumentError, read_package, write_package, val, flag, digest
from .presets import Profile, Rule, Options, HEADINGS

from .wordattrs import ensure, attr, put
from .flow import adapt_sections, section_sizes, _limits
from .captions import SPACE
from .layout_edits import LayoutEdits, caption_layout
from .mathlayout import format_math
from .references import eligible_references


def _font(rp, rule, changes):
    if rule.cn or rule.en:
        fonts = ensure(rp, "rFonts")
        for name, ref, value, label in (
            ("eastAsia", "eastAsiaTheme", rule.cn, "中文字体"),
            ("ascii", "asciiTheme", rule.en, "西文字体"),
            ("hAnsi", "hAnsiTheme", rule.en, "西文字体"),
        ):
            if value and (attr(fonts, name, value) | attr(fonts, ref, None)):
                changes.add(label)
    if rule.tracking is not None and put(rp, "spacing", round(rule.tracking * 20)):
        changes.add("字距")
    if put(rp, "sz", round(rule.size * 2)):
        changes.add("字号")
    if rule.bold != "keep" and put(rp, "b", "1" if rule.bold == "on" else "0"):
        changes.add("字重")
    if rule.italic != "keep" and put(rp, "i", "1" if rule.italic == "on" else "0"):
        changes.add("斜体")
    if rule.color != "keep":
        _ink(rp, rule.color, changes)


def _ink(rp, value, changes):
    # 主题颜色、色调和新版文字填充会覆盖 w:color。只清理普通文字的直接填充。
    color = ensure(rp, "color")
    if (
        attr(color, "val", value)
        | attr(color, "themeColor", None)
        | attr(color, "themeTint", None)
        | attr(color, "themeShade", None)
    ):
        changes.add("字体颜色")
    for fill in rp.findall("{http://schemas.microsoft.com/office/word/2010/wordml}textFill"):
        rp.remove(fill)
        changes.add("字体颜色")


def protected_char_styles(styles):
    protected = set()
    for sid, node in styles.styles.items():
        if node.get(W + "type") != "character":
            continue
        for style in styles.chain(sid):
            rp = style.find(W + "rPr")
            if (
                re.search(
                    "Hyperlink|Footnote Reference|Endnote Reference|超链接|脚注引用|尾注引用",
                    val(style, W + "name", ""),
                    re.I,
                )
                or val(rp, W + "vertAlign") in ("superscript", "subscript")
                or flag(rp, W + "vanish")
                or (
                    rp is not None
                    and (
                        rp.find(W + "position") is not None
                        or any(
                            re.search(r"Symbol|Wingdings|Webdings|Cambria Math|MT Extra", v, re.I)
                            for f in rp.iterchildren(W + "rFonts")
                            for v in f.attrib.values()
                        )
                    )
                )
            ):
                protected.add(sid)
                break
    return protected


_RUN_CHILDREN = frozenset(
    W + tag for tag in ("rPr", "t", "br", "tab", "cr", "lastRenderedPageBreak", "noBreakHyphen", "softHyphen")
)


def _runs(p, protected_styles=()):
    # Preserve fields, hyperlinks, note anchors, equations, glyphs, explicit super/subscripts.
    depth = 0
    for r in p.iterchildren(W + "r"):
        skip = bool(depth)
        for fld in r.iterchildren(W + "fldChar"):
            skip = True
            if fld.get(W + "fldCharType") == "begin":
                depth += 1
            elif fld.get(W + "fldCharType") == "end":
                depth = max(0, depth - 1)
        if skip or r.find(W + "t") is None:
            continue
        if any(t.tag not in _RUN_CHILDREN for t in r):
            continue
        rp = r.find(W + "rPr")
        if rp is not None:
            fonts = rp.find(W + "rFonts")
            if (
                val(rp, W + "rStyle") in protected_styles
                or val(rp, W + "vertAlign") in ("superscript", "subscript")
                or flag(rp, W + "vanish")
                or rp.find(W + "position") is not None
                or re.search(
                    "Hyperlink|FootnoteReference|EndnoteReference|超链接|脚注引用|尾注引用",
                    val(rp, W + "rStyle", ""),
                    re.I,
                )
                or (
                    fonts is not None
                    and any(
                        re.search(r"Symbol|Wingdings|Webdings|Cambria Math|MT Extra", x, re.I)
                        for x in fonts.attrib.values()
                    )
                )
            ):
                continue
        yield r, rp


def align_word_style(node, block, styles, roles, generated):
    """Word 忽略内置标题上的跨级 outlineLvl，必须同时切换该段的样式引用。
    不修改 styles.xml 和 numbering.xml，不给手打编号叠加新的自动编号。
    """
    old = LEVEL_NAME.fullmatch(block.style.strip())
    if not old or block.role == "h" + old[1]:
        return False
    pp = ensure(node, "pPr")
    default = roles.get("body", "")
    proposed = roles.get(block.role, default)
    new_num = styles.style_number(proposed)
    original_num = styles.style_number(block.style_id)
    if new_num.get("numId") not in ("0", None):
        # 不把标题样式的自动编号添加在手动编号前面。
        proposed = default
    if original_num.get("numId") not in (None, "0") and pp.find(W + "numPr") is None:
        # 原编号来自样式。切换到中性段落时显式保留原序列和原列表层次。
        num = ensure(pp, "numPr")
        generated.add(num)
        put(num, "ilvl", original_num.get("ilvl", int(old[1]) - 1))
        put(num, "numId", original_num["numId"])
        block.outcome = "已切换内置标题样式，保留原自动编号层次。请在 Word 中核对编号。"
    if proposed:
        return put(pp, "pStyle", proposed)
    ps = pp.find(W + "pStyle")
    if ps is not None:
        pp.remove(ps)
        return True
    return False


def _paragraph_properties(pp, b, rule, opts, changes):
    if rule.align != "keep" and put(pp, "jc", rule.align):
        changes.add("对齐")
    if rule.next and put(pp, "keepNext"):
        changes.add("与下段同页")
    if rule.keep_lines and put(pp, "keepLines"):
        changes.add("段中不分页")
    if rule.break_before and b.table < 0 and put(pp, "pageBreakBefore"):
        changes.add("段前分页")
    if opts.widow and b.role in ("body", "abstract", "ref") and put(pp, "widowControl"):
        changes.add("孤行控制")
    if opts.heading_outline and b.role in HEADINGS and put(pp, "outlineLvl", int(b.role[1]) - 1):
        changes.add("大纲级别")
    if (
        opts.heading_outline
        and b.auto_role in HEADINGS
        and b.role not in HEADINGS
        and put(pp, "outlineLvl", "9")
    ):
        changes.add("改为正文级别")
    spacing = ensure(pp, "spacing")
    for key, label in (("before", "段前"), ("after", "段后")):
        perline = getattr(rule, key + "_unit") == "line"
        n = round(getattr(rule, key) * (100 if perline else 20))
        k, other = (key + "Lines", key) if perline else (key, key + "Lines")
        if attr(spacing, k, n) | attr(spacing, other, None) | attr(spacing, key + "Autospacing", "0"):
            changes.add(label)
    line = rule.line
    mode = rule.line_mode
    if (b.inline_objects or b.formula and opts.protect_formula) and mode == "exact":
        mode = "atLeast"
        b.outcome = (
            "行内图形的固定行距已改为最小值，防止裁切。"
            if b.inline_objects
            else "行内公式的固定行距已改为最小值，防止裁切。"
        )
    if mode != "keep":
        if attr(spacing, "line", round(line * (240 if mode == "auto" else 20))) | attr(
            spacing, "lineRule", mode
        ):
            changes.add("行距")
        if put(pp, "snapToGrid", "0"):
            changes.add("取消网格对齐")
    if rule.indent is not None and not (
        b.numbered or b.original.get("hanging") or b.original.get("tabs") and "\t" in b.text
    ):
        ind = ensure(pp, "ind")
        if attr(ind, "firstLineChars", round(rule.indent * 100)) | attr(
            ind, "firstLine", round(rule.indent * rule.size * 20)
        ):
            changes.add("首行缩进")


def apply_paragraph(p, b: Block, rule: Rule, opts: Options, protected_styles=(), templates=None):
    # 缓存只在一次排版中有效，且调用方仅为未修改的方案规则传入。
    # 只克隆缺失的格式节点，不替换任何已有属性、文字、字段或图形。
    changes = set()
    pp = p.find(W + "pPr")
    plain = (
        templates is not None
        and pp is None
        and b.role == b.auto_role
        and b.role in ("body", "cell", "ref", "abstract")
        and not (b.numbered or b.formula or b.assets or b.original.get("hanging") or b.original.get("tabs"))
    )
    key = ("p", b.role, b.table >= 0)
    if plain and key in templates:
        pattern, hints = templates[key]
        pp = deepcopy(pattern)
        p.insert(0, pp)
        changes.update(hints)
    else:
        if pp is None:
            pp = ensure(p, "pPr")
        _paragraph_properties(pp, b, rule, opts, changes)
        if plain:
            templates[key] = deepcopy(pp), frozenset(changes)
    for r, rp in _runs(p, protected_styles):
        if rp is not None or templates is None:
            _font(rp if rp is not None else ensure(r, "rPr"), rule, changes)
        else:
            if b.role not in templates:
                pattern = ET.Element(W + "rPr")
                updates = set()
                _font(pattern, rule, updates)
                templates[b.role] = pattern, frozenset(updates)
            pattern, hints = templates[b.role]
            r.insert(0, deepcopy(pattern))
            changes.update(hints)
    # Numbered headings may contain no visible text at all; set the paragraph mark independently.
    if b.role in HEADINGS and (not b.text or b.numbered or rule.color != "keep"):
        _font(ensure(pp, "rPr"), rule, changes)
    return changes


def _pair_last_references(analysis):
    """仅连接每个文献区最后两条短条目，避免整段文献被串成同一页。"""
    blocks = analysis.blocks
    for i in range(len(blocks) - 1):
        a, b = blocks[i], blocks[i + 1]
        if a.role != "ref" or b.role != "ref" or (i + 2 < len(blocks) and blocks[i + 2].role == "ref"):
            continue
        if not all(
            x.target and not x.local and not x.locked and not x.skipped and x.table < 0 and len(x.text) <= 260
            for x in (a, b)
        ):
            continue
        if b.target.get("break_before") or b.original.get("break_before"):
            continue
        if put(ensure(analysis.nodes[i], "pPr"), "keepNext"):
            a.modified = tuple(sorted(set(a.modified) | {"末两条文献同页"}))
        a.target = dict(a.target, next=True)


def _border(parent, edge, points):
    border = ensure(parent, edge)
    changed = attr(border, "val", "single" if points else "nil")
    if points:
        for k, v in (
            ("sz", round(points * 8)),
            ("color", "000000"),
            ("space", "0"),
            ("themeColor", None),
            ("themeTint", None),
            ("themeShade", None),
        ):
            changed |= attr(border, k, v)
    return changed


def _compact_header(rows):
    """合并前每格各有一个段落时，重复表头常留下与列跨度一一对应的尾空行。"""
    if (
        len(rows) < 3
        or not all(flag(row, f"{W}trPr/{W}tblHeader") for row in rows[:2])
        or rows[0].find(f"{W}trPr/{W}trHeight") is not None
        or any(True for _ in rows[0].iter(W + "vMerge", W + "hMerge", W + "textDirection"))
    ):
        return False
    blanks = []
    spans = []
    for cell in rows[0].iterchildren(W + "tc"):
        paras = cell.findall(W + "p")
        span = val(cell, f"{W}tcPr/{W}gridSpan", "1")
        if span != str(len(paras)) or not paras or not any(t.text for t in paras[0].iter(W + "t")):
            return False
        spans.append(len(paras))
        for p in paras[1:]:
            # 保留作者主动插入的空格、换行、域、书签、修订及指定行高的空段。
            if any(n.tag not in (W + "pPr", W + "r") for n in p):
                return False
            if any(n.tag != W + "rPr" for r in p.iterchildren(W + "r") for n in r):
                return False
            pp = p.find(W + "pPr")
            if pp is not None and any(
                n.tag not in (W + "pStyle", W + "spacing", W + "jc", W + "rPr") for n in pp
            ):
                return False
            spacing = p.find(f"{W}pPr/{W}spacing")
            if spacing is not None and (
                spacing.get(W + "lineRule", "auto") != "auto"
                or any(W + key in spacing.attrib for key in ("beforeLines", "afterLines"))
            ):
                return False
            blanks.append(p)
    if len(blanks) < 3 or sum(k > 1 for k in spans) < 2 or sum(spans) != len(rows[1].findall(W + "tc")):
        return False
    for p in blanks:
        spacing = ensure(ensure(p, "pPr"), "spacing")
        for k, v in (("before", 0), ("after", 0), ("line", 20), ("lineRule", "exact")):
            attr(spacing, k, v)
    return True


def apply_table(tbl, b, opts, *, fit_header=False):
    changes = set()
    rows = tbl.findall(W + "tr")
    complex_table = any(
        True
        for _ in tbl.iter(
            W + "vMerge",
            W + "gridSpan",
            W + "hMerge",
            W + "tblpPr",
            W + "tblPrEx",
            W + "tcPrChange",
            W + "tblGridChange",
        )
    )
    if opts.table_align != "keep" and tbl.find(f"{W}tblPr/{W}tblpPr") is None:
        if put(ensure(tbl, "tblPr"), "jc", opts.table_align):
            changes.add("表格对齐")
    if opts.no_split:
        for tr in rows:
            if put(ensure(tr, "trPr"), "cantSplit"):
                changes.add("行内不分页")
    if (opts.repeat_header or opts.three_line) and complex_table:
        b.review = "有合并单元格、浮动定位或行级特例，未自动改变表头和边框。"
        if (
            fit_header
            and opts.repeat_header
            and tbl.find(f"{W}tblPr/{W}tblpPr") is None
            and _compact_header(rows)
        ):
            b.review = "已收紧合并表头末尾的空行，保留重复行范围和边框。请核对跨页效果。"
            changes.add("合并表头空行")
    elif rows:
        if opts.repeat_header and put(ensure(rows[0], "trPr"), "tblHeader"):
            changes.add("跨页表头")
        if opts.three_line:
            border = ensure(ensure(tbl, "tblPr"), "tblBorders")
            for edge in ("top", "bottom", "left", "right", "insideH", "insideV"):
                if _border(border, edge, 1.5 if edge in ("top", "bottom") else 0):
                    changes.add("三线表")
            for i, tr in enumerate(rows):
                for tc in tr.iterchildren(W + "tc"):
                    bd = ensure(ensure(tc, "tcPr"), "tcBorders")
                    for edge, pt in (
                        ("top", 1.5 if i == 0 else 0),
                        ("bottom", 1.5 if i == len(rows) - 1 else 0.75 if i == 0 else 0),
                        ("left", 0),
                        ("right", 0),
                    ):
                        if _border(bd, edge, pt):
                            changes.add("三线表")
    return changes


def apply_margins(root, opts):
    count = 0
    if not opts.margins:
        return count
    portrait = {k: round(getattr(opts, k) * 1440 / 2.54) for k in ("top", "bottom", "left", "right")}
    for section in root.iter(W + "sectPr"):
        if any(
            parent.tag in (W + "sectPrChange", W + "sdt", W + "del") for parent in section.iterancestors()
        ):
            continue
        page = section.find(W + "pgSz")
        existing = section.find(W + "pgMar")
        w, h = (
            (int(page.get(W + "w", "11906")), int(page.get(W + "h", "16838")))
            if page is not None
            else (11906, 16838)
        )
        landscape = w > h or (page is not None and page.get(W + "orient") == "landscape")
        margins = portrait
        if opts.rotate_margins and landscape:
            margins = dict(
                top=portrait["left"], bottom=portrait["right"], left=portrait["top"], right=portrait["bottom"]
            )
        gutter = int(existing.get(W + "gutter", 0)) if existing is not None else 0
        if (
            margins["top"] + margins["bottom"] >= h - 567
            or margins["left"] + margins["right"] + gutter >= w - 567
        ):
            raise DocumentError("页边距过大，部分分节的正文区域不足 1 厘米。请减小页边距。")
        pg = ensure(section, "pgMar")
        if existing is None:
            for k, v in (("header", 720), ("footer", 720), ("gutter", 0)):
                attr(pg, k, v)
        if any([attr(pg, k, n) for k, n in margins.items()]):
            count += 1
    return count


PROTECTED = {
    W + k
    for k in (
        "drawing",
        "pict",
        "object",
        "fldSimple",
        "fldChar",
        "instrText",
        "bookmarkStart",
        "bookmarkEnd",
        "t",
        "delText",
        "del",
        "ins",
        "sdt",
        "hyperlink",
        "footnoteReference",
        "endnoteReference",
        "numPr",
        "commentRangeStart",
        "commentRangeEnd",
        "commentReference",
        "sym",
        "tab",
        "br",
        "headerReference",
        "footerReference",
        "pgNumType",
        "cols",
        "pgSz",
        "lastRenderedPageBreak",
        "permStart",
        "permEnd",
        "moveFrom",
        "moveTo",
        "pPrChange",
        "rPrChange",
        "sectPrChange",
    )
} | {M + "oMathPara", M + "oMath"}


def fingerprint(root, ignore=()):
    """按顺序校验正文、图形、域、公式、书签等原节点的完整结构，忽略排版新建的题注段。"""
    h = sha256()
    tags = tuple(PROTECTED | {node.tag for node in ignore})
    it = ET.iterwalk(root, events=("start",), tag=tags)
    for _, e in it:
        if ignore and e in ignore:
            it.skip_subtree()
        elif e.tag in PROTECTED:
            h.update(ET.tostring(e, encoding="utf-8", with_tail=False))
            h.update(b"\0")
            it.skip_subtree()
    return h.hexdigest()


def _new_caption(label, number, chapter, rule, opts):
    p = ET.Element(W + "p")

    def run(tag, text=None):
        r = ET.SubElement(p, W + "r")
        if rule.enabled:
            _font(ensure(r, "rPr"), rule, set())
        child = ET.SubElement(r, W + tag)
        if text is not None:
            child.text = text
            child.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return child

    role = "figcap" if label == "图" else "tabcap"
    join = getattr(opts, role + "_join")
    join = "-" if join == "keep" else join
    if getattr(opts, role + "_label_gap") != "keep":
        put(ensure(p, "pPr"), "autoSpaceDN", 0)
    gap = SPACE.get(getattr(opts, role + "_label_gap"), " ")
    run("t", label + gap + (chapter + join if chapter else ""))
    run("fldChar").set(W + "fldCharType", "begin")
    ident = label + ("章" + chapter if chapter else "")
    run("instrText", f" SEQ {ident} \\* ARABIC ")
    run("fldChar").set(W + "fldCharType", "separate")
    run("t", str(number))
    run("fldChar").set(W + "fldCharType", "end")
    if rule.enabled:
        apply_paragraph(p, Block(-1, "paragraph", label, "figcap" if label == "图" else "tabcap"), rule, opts)
    return p


def _equation_spacing(node, b, opts):
    """只改无域、非浮动的独立公式外段距，制表位、公式和编号不参与。"""
    if (
        not opts.space_equations
        or not opts.space_image_equations
        or not b.assets
        or b.kind != "paragraph"
        or b.role != "equation"
        or b.table >= 0
        or b.skipped
        or b.has_ole
        or b.floats
        or b.fields
        or b.numbered
        or b.front
        and opts.protect_front
        or node.find(f"{W}pPr/{W}sectPr") is not None
        or node.find(".//" + W + "pict") is not None
        or b.assets
        and any(a.kind != "math" or a.mixed or a.fixed or a.fmt == "PDF" for a in b.assets)
        or not (b.formula or b.assets)
    ):
        return
    spacing = ensure(ensure(node, "pPr"), "spacing")
    changed = []
    for prop, name in (("before", "段前"), ("after", "段后")):
        value = round(getattr(opts, "equation_" + prop) * 20)
        if (
            attr(spacing, prop, value)
            | attr(spacing, prop + "Lines", None)
            | attr(spacing, prop + "Autospacing", "0")
        ):
            changed.append(name)
    if changed:
        b.modified = tuple(changed)
        b.outcome = "仅调整公式段前后间距。保留对齐、制表位、编号及公式对象。"
        b.target = dict(
            b.original,
            before=opts.equation_before,
            after=opts.equation_after,
            before_unit="pt",
            after_unit="pt",
        )


def _objects(analysis, profile):
    """题注仅在显式启用、位置确定且编号不会与原文混用时创建。"""
    opts = profile.settings
    nodes = analysis.nodes
    top = [b for b in analysis.blocks if b.table < 0 and b.role != "blank"]
    existing = Counter(b.role for b in top if b.role in ("figcap", "tabcap"))
    # Mixed static captions and fields cannot be safely renumbered without changing the original text.
    added, counters = set(), Counter()
    chapter, chapter_index = "", 0
    for i, b in enumerate(top):
        if b.role == "h1":
            chapter_index += 1
            m = re.match(r"^(?:第\s*)?(\d{1,3})\b|^第\s*(\d+)\s*章", b.text)
            cn = re.match(r"^\s*第?\s*([一二三四五六七八九十零〇两百]{1,5})(?:[ .、．章篇]|$)", b.display)
            chapter = (m[1] or m[2]) if m else str((cn and _ordinal(cn[1])) or chapter_index)
        if b.role not in ("picture", "table") or b.locked or b.skipped:
            continue
        picture = b.role == "picture"
        role, label = ("figcap", "图") if picture else ("tabcap", "表")
        next_b = top[i + 1] if i + 1 < len(top) else None
        prev_b = top[i - 1] if i else None
        adjacent = next_b if picture else prev_b
        other = prev_b if picture else next_b
        has_caption = adjacent is not None and adjacent.role == role
        enabled = profile.rules[role].enabled
        auto = opts.add_figure if picture else opts.add_table
        can_bind = opts.bind_caption and enabled
        node = nodes[b.id]
        if has_caption:
            if (
                picture
                and can_bind
                and not adjacent.skipped
                and node.getnext() is nodes[adjacent.id]
                and put(ensure(node, "pPr"), "keepNext")
            ):
                b.modified += ("图题同页",)
            continue
        if other and other.role == role:
            continue
        if not auto:
            if not (b.front and opts.protect_front):
                b.review = b.review or f"附近未识别到{label}题，请核对是否需要补充。"
            continue
        if existing[role] or (opts.chapter and not chapter) or b.figures > 1:
            b.review = (
                "原稿已有同类题注，未混入新编号，请人工核对。"
                if existing[role]
                else "未确定章节号或一段包含多图，未自动插入题注。"
            )
            continue
        section = chapter if opts.chapter else ""
        counters[(role, section)] += 1
        index = counters[(role, section)]
        p = _new_caption(label, index, section, profile.rules[role], opts)
        if picture:
            node.addnext(p)
            if can_bind:
                put(ensure(node, "pPr"), "keepNext")
        else:
            node.addprevious(p)
        added.add(p)
        b.modified += ("新增题注",)
        generated = "".join(t.text or "" for t in p.iter(W + "t"))
        b.outcome = f"已添加 {generated}，请在 Word 中补写题名。"
    return added


@dataclass
class Result:
    blocks: list[Block]
    stats: dict
    notices: list
    proof_block: str
    path: Path
    elapsed: float
    integrity: str
    page_state: tuple = ()
    reference_ids: tuple[int, ...] = ()
    proof_key: str = ""

    @property
    def review_count(self):
        return self.stats["review"]


def format_document(
    source: Path,
    target: Path,
    profile: Profile,
    overrides: dict[int, str] | None = None,
    skip: set[int] | None = None,
    progress=None,
    local: dict[int, dict] | None = None,
    media_choices: dict[str, str] | None = None,
    accepted: set[int] | None = None,
    cache=None,
    parts=None,
    numbering=None,
    allow_stale_preview=False,
) -> Result:
    """source 是快照，target 必须是新路径。每次预览从同一个原稿开始。"""
    start = time.perf_counter()
    if target.exists() or source.resolve() == target.resolve():
        raise DocumentError("工作副本已存在，请使用新的目标路径。")
    overrides, skip = overrides or {}, skip or set()
    report = progress or (lambda *a: None)
    report(8, "读取文档结构")
    if cache is not None or parts is not None:
        stamp = digest(source)
        if cache is not None and stamp != cache.key or parts is not None and stamp != parts.key:
            raise DocumentError("工作副本已改变，请重新打开原稿。")
    pkg = read_package(source)
    analysis = analyze(pkg, media_choices, cache=cache)
    report(27, "识别标题、公式与图表")
    root = pkg.document
    before = fingerprint(root)
    opts = profile.settings
    paper_sizes = section_sizes(root)
    margins = apply_margins(root, opts)
    layout_edits = LayoutEdits()
    widths = {p: area[0] for p, area in _limits(root)} if opts.equation_number_right else {}
    skip_tables = set()
    keep_headers = set()
    styles = Styles(pkg.styles, pkg.numbering)
    style_roles = styles.paragraph_styles()
    protected_styles = protected_char_styles(styles)
    inherited_numbering = set()
    rule_data = {key: asdict(r) for key, r in profile.rules.items()}
    templates = {}
    deltas = {}
    first_count = 0
    for b in analysis.blocks:
        if b.kind == "paragraph" and b.table < 0:
            first_count += 1
        if accepted and b.id in accepted:
            b.review = ""
        manual = overrides.get(b.id)
        if (
            manual
            and (manual in profile.rules or manual == "list")
            and not b.locked
            and b.kind == "paragraph"
            and b.role != "picture"
        ):
            b.role, b.reason, b.review = manual, "手动指定类别", ""
            b.level = int(manual[1]) if manual in HEADINGS else 0
        if manual == "equation" and b.kind == "paragraph" and not b.locked and b.table < 0 and not b.assets:
            b.role, b.locked, b.reason, b.review = "equation", True, "手动指定为独立公式", ""
            b.math_kind = "display" if b.formula else "text"
        if manual == "equation" and b.kind == "table" and not b.locked:
            b.role, b.locked, b.reason = "equation", True, "手动判定为公式布局表，保留整体布局与编号"
            skip_tables.add(b.id)
        keep = (
            b.id in skip
            or b.table in skip_tables
            or (
                first_count <= opts.skip_first
                and opts.skip_first > 0
                and (b.table < 0 or b.kind != "paragraph")
            )
            or (opts.protect_front and b.front and not manual)
        )
        if b.table >= 0 and b.row == 0 and (keep or manual or local and b.id in local):
            keep_headers.add(b.table)
        if keep:
            b.skipped = True
            b.outcome = "手动保留原样" if b.id in skip else "位于保留范围"
            b.review = ""
            if b.kind == "table":
                skip_tables.add(b.id)
    numbers = None
    caption_opts = opts
    if numbering:
        from .renumber import execute, StaleNumbering, sync_caption_refs

        report(32, "核对编号与引用目标")
        try:
            numbers, summary = execute(analysis, numbering)
        except StaleNumbering as error:
            if not allow_stale_preview:
                raise DocumentError(str(error)) from error
            summary = {"numbering_invalid": True}
            analysis.notices.append(str(error))
        except ValueError as error:
            raise DocumentError(str(error)) from error
        analysis.stats.update(summary)
        for role in ("tabcap", "figcap"):
            if role in numbering.get("roles", ("tabcap", "figcap")):
                caption_opts = replace(caption_opts, **{role + "_join": "keep"})
    for i, (b, node) in enumerate(zip(analysis.blocks, analysis.nodes)):
        manual = overrides.get(b.id)
        if i % 250 == 0:
            report(35 + int(42 * i / max(1, len(analysis.nodes))), "按规则排版")
        if b.skipped or b.locked:
            if b.role == "equation":
                if b.assets:
                    _equation_spacing(node, b, opts)
                else:
                    format_math(node, b, opts, widths.get(node), layout_edits)
            continue
        if b.role == "table":
            fit_header = b.id not in keep_headers and profile.rules["cell"].enabled
            b.modified = tuple(sorted(apply_table(node, b, opts, fit_header=fit_header)))
        elif b.role == "picture":
            if opts.picture_align != "keep" and put(ensure(node, "pPr"), "jc", opts.picture_align):
                b.modified = ("图片对齐",)
        elif b.role == "list" and opts.black_lists:
            # 独立列表只改文字颜色，保留项目符号、自动编号、缩进和行距。
            changes = set()
            for run, rp in _runs(node, protected_styles):
                _ink(rp if rp is not None else ensure(run, "rPr"), "000000", changes)
            b.modified = tuple(changes)
            b.target = {"color": "000000"}
        elif rule := profile.rules.get(b.role):
            if local and b.id in local and local[b.id]:
                rule = replace(rule, **local[b.id])
                b.local = True
            if not rule.enabled:
                b.outcome = "此段样式未启用" if b.local else "此类样式未启用"
                continue
            updated_style = (
                manual
                and opts.heading_outline
                and align_word_style(node, b, styles, style_roles, inherited_numbering)
            )
            if (
                b.role == "figcap"
                and rule.keep_lines
                and i + 1 < len(analysis.blocks)
                and analysis.blocks[i + 1].floats
                and b.table < 0
            ):
                # Word 对紧接着浮动锚点的独立图题新增 keepLines 时，会把图题推到浮图下方。
                # 保留图与题的 keepNext，不删除文稿既有的段中不分页设置。
                rule = replace(rule, keep_lines=False)
                b.outcome = "下段有浮动图形，沿用原稿的段中分页设置。"
            standard = rule is profile.rules[b.role]
            changes = apply_paragraph(node, b, rule, opts, protected_styles, templates if standard else None)
            if b.role in ("figcap", "tabcap"):
                caption_layout(node, b, caption_opts, layout_edits, changes)
            if updated_style:
                changes.add("段落样式")
                if b.role not in HEADINGS:
                    put(ensure(node, "pPr"), "outlineLvl", "9")
            delta = tuple(sorted(changes))
            b.modified = deltas.setdefault(delta, delta) if len(deltas) < 256 else delta
            b.target = rule_data[b.role] if standard else asdict(rule)
            if (b.inline_objects or b.formula and opts.protect_formula) and rule.line_mode == "exact":
                b.target = dict(b.target, line_mode="atLeast")
            if (
                rule.line_mode == "exact"
                and rule.line <= rule.size
                and not b.formula
                and not b.inline_objects
            ):
                b.review = b.review or "固定行距不大于字号，文字可能被裁切。"
    if numbers is not None:
        sync_caption_refs(analysis, numbers, layout_edits)
        for b in analysis.blocks:
            if b.number_changes:
                b.modified = (*b.modified, *b.number_changes)
                b.outcome = (b.number_note + "  " + b.outcome).strip()
        if summary.get("seq_preserved"):
            analysis.notices.append(
                f"按确认调整了 {summary['seq_preserved']} 个独立 SEQ 计数起点，保留原显示值。请在 Word 更新域后复核。"
            )
        analysis.notices.append(
            f"已重排 {summary['renumbered']} 个编号，同步 {summary['word_refs']} 处交叉引用与 {summary['manual_refs']} 处手打引用。已按确认保留 {summary['numbers_kept']} 处。"
        )
    if opts.widow:
        _pair_last_references(analysis)
    report(78, "核对域和嵌入对象")
    added = _objects(analysis, profile)
    sizes, flow_stats = adapt_sections(analysis, root, profile)
    # 对同一不可变原稿比较相邻两次的实际产物。表体的文字变动只计入对应单元格。
    # 本地散列仅作界面提示，文件完整性仍由下方独立校验。
    for block, node in zip(analysis.blocks, analysis.nodes):
        if not block.modified:
            continue
        if block.kind == "table":
            stamp = (block.modified, opts.table_align if "表格对齐" in block.modified else None)
        else:
            stamp = hash(ET.tostring(node, with_tail=False))
        if "新增题注" in block.modified:
            cap = node.getnext() if block.role == "picture" else node.getprevious()
            if cap in added:
                stamp = (stamp, hash(ET.tostring(cap, with_tail=False)))
        block.layout_id = hash(stamp)
    page_state = tuple(
        tuple(sec.get(W + k) for k in ("top", "bottom", "left", "right")) for sec in root.iter(W + "pgMar")
    )
    with layout_edits.restored(), numbers.restored() if numbers is not None else nullcontext():
        after = sizes.check(fingerprint, root, added | inherited_numbering)
    if before != after:
        raise DocumentError("内容保护校验失败，已取消本次输出。原文件未改动。")
    stats = analysis.stats
    stats.update(flow_stats)
    reference_ids = ()
    if stats["fields"] and opts.sync_pages:
        reference_ids = eligible_references(root, analysis)
        stats["page_refs"] = len(reference_ids)
    stats.update(
        caption_gaps=sum(bool(b.caption_text) for b in analysis.blocks),
        display_math=sum(
            b.kind == "paragraph" and b.math_kind in ("numbered", "display", "text") for b in analysis.blocks
        ),
        numbered_math=sum(b.math_kind == "numbered" for b in analysis.blocks),
        inline_math=sum(b.formula for b in analysis.blocks if b.math_kind in ("inline", "field_inline")),
        math_formatted=sum(
            bool(b.modified) and not b.assets and b.role == "equation" for b in analysis.blocks
        ),
        changed=sum(bool(b.modified) for b in analysis.blocks),
        margins=margins,
        section_sizes=paper_sizes,
        added=len(added),
        review=sum(bool(b.review) for b in analysis.blocks),
        protected=sum(b.locked and b.role != "blank" for b in analysis.blocks),
        headings=sum(b.role in HEADINGS for b in analysis.blocks),
        max_level=max((b.level for b in analysis.blocks if b.role in HEADINGS), default=0),
    )
    if added:
        analysis.notices.append(f"已添加 {len(added)} 处 SEQ 题注。请补写题名并在 Word 中核对编号。")
    if stats["fields"]:
        analysis.notices.append("定稿前请在 Word 中更新并核对目录、题注和交叉引用。")
    report(88, "核对文件部件")
    changed = bool(stats["changed"] or margins or added)
    if parts is not None and changed:
        stats["parts"] = parts.write(source, target, root)
    else:
        stats["parts"] = write_package(source, target, root, changed)
    report(100, "排版副本已校验")
    return Result(
        analysis.blocks,
        stats,
        analysis.notices,
        analysis.proof_block,
        target,
        time.perf_counter() - start,
        after,
        page_state,
        reference_ids,
        parts.output_key if parts is not None and changed else "",
    )
