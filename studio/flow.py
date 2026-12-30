"""依据实际分节宽度调整独立图、普通数据表和目录引导线。

仅允许等比缩小内嵌图。尺寸修改单独记录，并在内容核验时还原为输入尺寸。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from math import ceil
import re
import unicodedata

from .docxio import C, W, WP, M, R, DocumentError, val
from .wordattrs import ensure, attr, put

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PIC = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"


def _num(e, key, default=0):
    try:
        return int(e.get(key, default)) if e is not None else default
    except (ValueError, TypeError):
        return default


def section_sizes(root):
    """提取纸张和原始边距以厘米为单位的数值，不包含页眉、页脚或段落。"""
    sizes = []
    for sec in root.iter(W + "sectPr"):
        if any(p.tag in (W + "sectPrChange", W + "sdt", W + "del") for p in sec.iterancestors()):
            continue
        size, mar = sec.find(W + "pgSz"), sec.find(W + "pgMar")
        if size is None or mar is None:
            continue
        twips = [_num(size, W + k) for k in ("w", "h")]
        if not all(0 < x <= 1000000 for x in twips):
            continue
        if any(mar.get(W + k) is None for k in ("top", "bottom", "left", "right")):
            continue
        twips.extend(abs(_num(mar, W + k)) for k in ("top", "bottom", "left", "right", "gutter"))
        sizes.append(tuple(round(min(1000000, x) * 2.54 / 1440, 4) for x in twips))
    return sizes


def _space(section):
    """版心宽高以 twip 为单位。没有明确列宽时不推测跨栏或分栏布局。"""
    if section is None:
        return None
    size = section.find(W + "pgSz")
    margins = section.find(W + "pgMar")
    cols = section.find(W + "cols")
    if size is None or margins is None or _num(cols, W + "num", 1) != 1:
        return None
    if cols is not None and len(cols.findall(W + "col")) > 1:
        return None
    if any(margins.get(W + k) is None for k in ("left", "right", "top", "bottom")):
        return None
    w = _num(size, W + "w") - sum(abs(_num(margins, W + k)) for k in ("left", "right", "gutter"))
    h = _num(size, W + "h") - sum(abs(_num(margins, W + k)) for k in ("top", "bottom"))
    if w < 1000 or h < 1000:
        return None
    return w, h


def _limits(root):
    # Word 把分节属性放在本节的最后一个段落里，最后一节则在 body 下。
    space = None
    for node in reversed(root.find(W + "body")):
        if node.tag == W + "sectPr":
            space = _space(node)
        elif node.tag in (W + "p", W + "tbl"):
            if node.tag == W + "p":
                end = node.find(f"{W}pPr/{W}sectPr")
                if end is not None:
                    space = _space(end)
            if space:
                yield node, space


def _mark(b, *labels):
    b.modified = tuple(sorted(set(b.modified).union(labels)))


def _side_position(node, b, width):
    """仅接受单栏内，已为一张图明确预留同侧缩进的普通段落。"""
    if (
        b.role != "picture"
        or b.front
        or b.table >= 0
        or b.fields
        or b.formula
        or b.numbered
        or b.figures != 1
        or len(b.assets) != 1
        or not b.text
    ):
        return
    asset = b.assets[0]
    if (
        asset.wrap not in ("front", "behind")
        or asset.kind != "picture"
        or asset.fixed
        or asset.fmt == "PDF"
        or not asset.member
    ):
        return
    anchor = node.find(f"{W}r/{W}drawing/{WP}anchor")
    if (
        anchor is None
        or anchor.get("locked", "0") not in ("0", "false")
        or anchor.get("simplePos", "0") not in ("0", "false")
        or anchor.find(WP + "wrapNone") is None
        or anchor.find(".//" + PIC + "pic") is None
        or any(_num(x, "rot") for x in anchor.iter(A + "xfrm"))
        or any(link.get(R + "link") for link in anchor.iter(A + "blip"))
    ):
        return
    h, v = anchor.find(WP + "positionH"), anchor.find(WP + "positionV")
    if (
        h is None
        or v is None
        or h.get("relativeFrom") != "column"
        or v.get("relativeFrom") != "paragraph"
        or v.findtext(WP + "posOffset") != "0"
        or len(h) != 1
        or len(v) != 1
    ):
        return
    side = h.findtext(WP + "align")
    ind = node.find(f"{W}pPr/{W}ind")
    if side not in ("left", "right") or ind is None or set(ind.attrib) != {W + side}:
        return
    if any(True for _ in node.iter(W + "bidi", W + "textDirection", W + "sectPr", W + "framePr", W + "br")):
        return
    reserved = _num(ind, W + side)
    extent = anchor.find(WP + "extent")
    x, y = (_num(extent, k) for k in ("cx", "cy"))
    if min(x, y) <= 0 or reserved * 635 < x + 63500 or width - reserved < 1440:
        return
    return h, side


def offer_side_space(root, candidates):
    """只为有前后衬排图片的文稿检查所在节，普通文稿不建立额外索引。"""
    pending = {p: b for b, p in candidates if b.assets[0].wrap in ("front", "behind")}
    if not pending:
        return
    for node, (width, _) in _limits(root):
        b = pending.pop(node, None)
        if b is not None and (found := _side_position(node, b, width)):
            side = "右" if found[1] == "right" else "左"
            note = f"图形可能与文字重叠。可保留原位，或移到段落{side}侧留白。"
            b.assets = (replace(b.assets[0], side=side, reason=note, ask=True),)
        if not pending:
            break


class SizeEdits:
    """只登记白名单内的版面属性，校验前还原并核对原始对象。"""

    def __init__(self):
        self.items = []

    def resize(self, node, key, value):
        allowed = (
            node.tag in (WP + "extent", A + "ext")
            and key in ("cx", "cy")
            or node.tag == W + "tab"
            and key == W + "pos"
        )
        old = node.get(key)
        if not allowed or not old or not old.isdigit() or not 0 < value <= int(old):
            raise DocumentError("尺寸调整不符合保护范围，已停止输出。")
        if value != int(old):
            self.items.append((node, key, old, str(value)))
            node.set(key, str(value))

    def align_side(self, node, b, width):
        # 按最终页边距再次核对。用户曾确认的选择不允许越过新模板的版心限制。
        found = _side_position(node, b, width)
        if not found:
            return False
        h, side = found
        if not b.assets[0].use_side or b.assets[0].side != ("右" if side == "right" else "左"):
            return False
        self.items.append((h, "relativeFrom", "column", "margin"))
        h.set("relativeFrom", "margin")
        _mark(b, "浮图移至留白")
        b.outcome = f"已将插图移至段落{b.assets[0].side}侧留白，保持环绕和尺寸。"
        return True

    def check(self, fingerprint, root, ignore):
        if not self.items:
            return fingerprint(root, ignore)
        for e, key, old, new in self.items:
            if e.get(key) != new:
                raise DocumentError("图表或目录尺寸有冲突，已停止输出。")
            e.set(key, old)
        try:
            return fingerprint(root, ignore)
        finally:
            for e, key, _, new in self.items:
                e.set(key, new)


def _fit_picture(node, b, width, height, edits, has_caption):
    if b.figures != 1 or b.floats or b.fields or b.text or b.numbered:
        return False
    inline = node.find(f"{W}r/{W}drawing/{WP}inline")
    if inline is None:
        return False
    frame = inline.find(WP + "extent")
    x, y = (_num(frame, k) for k in ("cx", "cy"))
    if min(x, y) <= 0:
        return False
    indent = node.find(f"{W}pPr/{W}ind")
    width -= sum(max(0, _num(indent, W + k)) for k in ("left", "right", "start", "end", "firstLine"))
    # 1 twip = 635 EMU。为图题与段落标记留出高度，绝不放大小图。
    scale = min(width * 635 / x, (height - (1080 if has_caption else 480)) * 635 / y, 1.0)
    if not 0 < scale < 1:
        return False
    data = inline.find(f"{A}graphic/{A}graphicData")
    if data is None or len(data) != 1:
        return False
    picture = data.find(PIC + "pic")
    shape = None
    if picture is not None:
        blip = picture.find(f"{PIC}blipFill/{A}blip")
        transform = picture.find(f"{PIC}spPr/{A}xfrm")
        if (
            blip is None
            or not blip.get(R + "embed")
            or blip.get(R + "link")
            or transform is None
            or _num(transform, "rot")
            or picture.find(f"{PIC}blipFill/{A}srcRect") is not None
        ):
            b.review = b.review or "图片超过版心，含裁剪、旋转或链接。请核对原有布局。"
            return False
        shape = transform.find(A + "ext")
        if (_num(shape, "cx"), _num(shape, "cy")) != (x, y):
            b.review = b.review or "图片的内部尺寸与外框不一致，已保留原大小。"
            return False
    elif data.find(C + "chart") is None:
        return False
    if scale < 0.5:
        b.review = b.review or "对象需要缩小一半以上才能放入版心，请确认图文可读性。"
    new = (max(1, int(x * scale)), max(1, int(y * scale)))
    for item in (frame, shape):
        if item is not None:
            edits.resize(item, "cx", new[0])
            edits.resize(item, "cy", new[1])
    if b.figure_sizes:
        b.figure_sizes = (b.figure_sizes[0], (new[0] / 12700, new[1] / 12700))
    _mark(b, "图表等比缩小")
    b.outcome = f"按本节版心等比缩小，宽度 {x / 360000:.2f} → {new[0] / 360000:.2f} 厘米。"
    return True


def _grid(tbl):
    blocked = (
        "vMerge",
        "gridSpan",
        "hMerge",
        "tblpPr",
        "tblPrEx",
        "tcPrChange",
        "tblGridChange",
        "tblPrChange",
        "gridBefore",
        "gridAfter",
        "tcFitText",
        "drawing",
        "object",
        "pict",
        "noWrap",
    )
    if any(True for _ in tbl.iter(M + "oMath", *(W + k for k in blocked))):
        return None
    rows = tbl.findall(W + "tr")
    columns = tbl.findall(f"{W}tblGrid/{W}gridCol")
    widths = [_num(c, W + "w") for c in columns]
    if len(columns) < 2 or min(widths) < 1 or not rows:
        return None
    if any(len(r.findall(W + "tc")) != len(widths) for r in rows):
        return None
    if any(el.get(W + "hRule") == "exact" for el in tbl.iter(W + "trHeight")):
        return None
    if any(_num(e, W + "w") for e in tbl.iter(W + "tblCellSpacing")):
        return None
    return rows, columns, widths


def _fit_table(tbl, b, width, grid):
    rows, columns, widths = grid
    total = sum(widths)
    width -= max(0, _num(tbl.find(f"{W}tblPr/{W}tblInd"), W + "w"))
    # Word 的表格居中以边框为准，给最外侧的细线留不到 1 磅的余量。
    if total <= width or width < 1000:
        return False
    ratio = (width - 16) / total
    if min(widths) * ratio < 260 or ratio < 0.55:
        b.review = b.review or "列宽过窄，自动缩放可能导致换行，请核对宽表或改用横页。"
        return False
    preferred = tbl.find(f"{W}tblPr/{W}tblW")
    if preferred is not None and preferred.get(W + "type") == "pct" and _num(preferred, W + "w") <= 5000:
        return False
    if preferred is not None and preferred.get(W + "type") not in ("auto", "dxa", "pct", None):
        return False
    cells = [row.findall(W + "tc") for row in rows]
    for row in cells:
        for cell in row:
            entry = cell.find(f"{W}tcPr/{W}tcW")
            if entry is not None and entry.get(W + "type") not in ("auto", "dxa", None):
                return False
    used = 0
    original = 0
    for i, col in enumerate(columns):
        original += widths[i]
        n = round(original * ratio) - used
        used += n
        attr(col, "w", n)
        for row in cells:
            tw = ensure(ensure(row[i], "tcPr"), "tcW")
            attr(tw, "w", n)
            attr(tw, "type", "dxa")
        widths[i] = n
    tw = ensure(ensure(tbl, "tblPr"), "tblW")
    attr(tw, "w", used)
    attr(tw, "type", "dxa")
    _mark(b, "表格适应版心")
    b.outcome = f"按本节版心收窄列宽，总宽 {total * 2.54 / 1440:.2f} → {used * 2.54 / 1440:.2f} 厘米。"
    return True


def _short_table(grid, height, rule):
    rows, _, widths = grid
    if len(rows) > 10 or not rule.enabled:
        return False
    size = rule.size
    if rule.line_mode == "auto":
        pitch = 1.35 * size * rule.line
    elif rule.line_mode == "keep":
        pitch = 2 * size
    else:
        pitch = max(1.25 * size, rule.line)
    pitch += sum(
        getattr(rule, k) * (size if getattr(rule, k + "_unit") == "line" else 1) for k in ("before", "after")
    )
    used = 0.0
    for row in rows:
        least = _num(row.find(f"{W}trPr/{W}trHeight"), W + "val") / 20
        nlines = 1
        for cell, width in zip(row.findall(W + "tc"), widths):
            pp = cell.findall(W + "p")
            if len(pp) != 1 or any(
                True for _ in cell.iter(W + "br", W + "cr", W + "tab", W + "fldChar", W + "fldSimple")
            ):
                return False
            s = "".join(t.text or "" for t in cell.iter(W + "t"))
            if len(s) > 64:
                return False
            ems = sum(1 if unicodedata.east_asian_width(c) in "WFA" else 0.57 for c in s)
            nlines = max(nlines, ceil(ems * size / max(1, width / 20 - 11)))
        used += max(nlines * pitch, least)
    return used <= height / 20 * 0.47


def _join_table(b, grid):
    changed = False
    for row in grid[0][:-1]:
        for cell in row.findall(W + "tc"):
            for para in cell.findall(W + "p"):
                changed |= put(ensure(para, "pPr"), "keepNext")
    if changed:
        _mark(b, "短表同页")
    return changed


_SECTION_NOTE = re.compile(
    r"^\s*(?:(?:见|由|如|从|参见)?\s*(?:[附续]?表\s*[\d一二三四五六七八九十]|Table\s+\d)|(?:注|说明|Note)\s*[:：])",
    re.I,
)


_NOTE = re.compile(r"^\s*(?:注(?:释)?|说明|Notes?)\s*[:：]", re.I)
_TABLE_LEAD = re.compile(
    r"^\s*(?:(?:参见|参考|根据|参照|见|由|如|从|据|按)\s*|(?:as\s+shown\s+in|see|from|in)\s+)?"
    r"(?P<label>[附续]?表|tab(?:le)?\.?)\s*(?=[\d一二三四五六七八九十零〇两IVXLCDMⅠ-Ⅻ(（\[【])",
    re.I,
)


def _corresponds(tbl, item, blocks):
    """只关联明确的表注或与紧邻表题同号的说明。按改号后的文字核对，避免串表。"""
    if any(
        f.get(W + "fldLock", "0") not in ("0", "false", "off")
        for f in tbl.getnext().iter(W + "fldChar", W + "fldSimple")
    ):
        return False
    text = (item.number_text or item.text).strip()
    if _NOTE.match(text):
        return True
    lead = _TABLE_LEAD.match(text)
    if not lead:
        return False
    caption = blocks.get(tbl.getprevious())
    if not caption or caption.role != "tabcap":
        return False
    if caption.skipped or caption.locked or caption.local:
        return False
    from .captions import parse_caption
    from .renumber import canonical

    above = parse_caption(caption.number_text or caption.text, "题注")
    below = parse_caption(text[lead.start("label") :], "题注")
    if not (above and above.match and below and below.match):
        return False
    x, y = above.match, below.match
    if x["label"].startswith("附") != y["label"].startswith("附"):
        return False
    if re.match(r"^(?:[、,/~～至和或与]|[-—–]\s*\d)", y["title"].strip()):
        return False
    return canonical(x["id"]) == canonical(y["id"]) and x["sub"] == y["sub"]


def _plain_note(para, item):
    return (
        item
        and item.role == "body"
        and not item.skipped
        and not item.local
        and not item.locked
        and item.target
        and not item.formula
        and not item.figures
        and not item.original.get("break_before")
        and not item.target.get("break_before")
        and not item.target.get("next")
        and not item.original.get("next")
        and not item.numbered
        and not any(True for _ in para.iter(W + "br", W + "cr", W + "tab", W + "sectPr"))
    )


def _join_notes(tbl, b, grid, blocks, width, height, extend=False):
    """不跨分页或分节。普通短表只带首段，紧贴下一节的短表最多带两段。"""
    if len(grid[0]) > 6:
        return False
    cursor = tbl.getnext()
    if cursor is None or cursor.tag != W + "p" or not _plain_note(cursor, blocks.get(cursor)):
        return False
    tail = [(cursor, blocks[cursor])]
    next_p = cursor.getnext()
    if next_p is not None and next_p.tag == W + "p" and _plain_note(next_p, blocks.get(next_p)):
        tail.append((next_p, blocks[next_p]))
        next_p = next_p.getnext()
    following = blocks.get(next_p)
    sect = next_p.find(f"{W}pPr/{W}sectPr") if following else None
    end_section = bool(
        sect is not None
        and not following.skipped
        and following.role == "blank"
        and val(sect, W + "type", "nextPage") in ("nextPage", "oddPage", "evenPage")
    )
    if end_section and _SECTION_NOTE.match(tail[0][1].text):
        # 兼容既有模板的节末处理，常规短表扩展只在用户开启后运行。
        reason = "节末表格与说明同页"
    elif extend and _corresponds(tbl, tail[0][1], blocks):
        tail = tail[:1]
        reason = "短表与说明同页"
    else:
        return False
    total = 0.0
    for _, item in tail:
        rule = item.target
        if rule.get("line_mode") != "auto":
            return False
        size = rule["size"]
        pitch = 1.35 * size * rule["line"]
        lines = ceil((len(item.text) + (rule.get("indent") or 0)) * size / max(1, width / 20))
        total += lines * pitch + sum(
            rule[k] * (size if rule[k + "_unit"] == "line" else 1) for k in ("before", "after")
        )
    if total > height / 20 * 0.26:
        return False
    changed = False
    for p in grid[0][-1].iter(W + "p"):
        changed |= put(ensure(p, "pPr"), "keepNext")
    if changed:
        _mark(b, reason)
    for i, (p, item) in enumerate(tail):
        pp = ensure(p, "pPr")
        edited = put(pp, "keepLines")
        item.target = dict(item.target, keep_lines=True)
        if i < len(tail) - 1:
            edited |= put(pp, "keepNext")
            item.target["next"] = True
        if edited:
            _mark(item, reason)
            changed = True
    return changed


def _toc(para, b, width, edits):
    if not re.search(r"\bPAGEREF\s", "".join(t.text or "" for t in para.iter(W + "instrText")), re.I):
        return False
    if any(True for _ in para.iter(W + "ins", W + "del", W + "sdt", W + "object", W + "drawing", W + "pPrChange")):
        return False
    if any(e.get(W + "fldLock", "0") not in ("0", "false", "off") for e in para.iter(W + "fldChar")):
        return False
    pp = para.find(W + "pPr")
    if pp is None:
        return False
    stops = [e for e in pp.findall(f"{W}tabs/{W}tab") if e.get(W + "val") == "right"]
    if len(stops) != 1:
        return False
    stop = stops[0]
    changed = False
    if _num(stop, W + "pos") > width:
        edits.resize(stop, W + "pos", width)
        changed = True
    spacing = ensure(pp, "spacing")
    for key, v in (
        ("lineRule", "auto"),
        ("line", 300),
        ("before", 0),
        ("after", 20),
        ("beforeLines", None),
        ("afterLines", None),
        ("beforeAutospacing", 0),
        ("afterAutospacing", 0),
    ):
        changed |= attr(spacing, key, v)
    changed |= put(pp, "snapToGrid", 0)
    changed |= put(pp, "keepLines")
    if changed:
        _mark(b, "目录版心与行距")
        b.target = dict(
            b.target,
            line=1.25,
            line_mode="auto",
            before=0,
            after=1,
            before_unit="pt",
            after_unit="pt",
            keep_lines=True,
        )
        b.reason = "自动目录，保留链接与域代码"
        b.outcome = "右端页码在版心内，目录行距为 1.25 倍，保留域代码和链接。"
    return changed


def adapt_sections(analysis, root, profile):
    opts = profile.settings
    edits = SizeEdits()
    stats = Counter()
    positioned = False
    for b, node in zip(analysis.blocks, analysis.nodes):
        if b.floats and b.assets and b.assets[0].use_side and not b.skipped:
            positioned = True
        if b.role == "picture" and b.figures == 1 and not (b.floats or b.text or b.fields or b.table >= 0):
            frame = node.find(f"{W}r/{W}drawing/{WP}inline/{WP}extent")
            x, y = (_num(frame, k) for k in ("cx", "cy"))
            if 0 < min(x, y) <= max(x, y) < 100_000_000:
                b.figure_sizes = ((x / 12700, y / 12700),) * 2
    if not (opts.fit_objects or opts.keep_small or opts.fit_toc or positioned):
        return edits, stats
    spaces = dict(_limits(root))
    by_node = {n: b for n, b in zip(analysis.nodes, analysis.blocks) if b.table < 0}
    rows = defaultdict(list)
    for b in analysis.blocks:
        if b.table >= 0:
            rows[b.table].append(b)
    for b, node in zip(analysis.blocks, analysis.nodes):
        if b.table >= 0 or b.skipped or node not in spaces:
            continue
        width, height = spaces[node]
        if b.role == "toc" and opts.fit_toc and b.kind == "paragraph":
            if _toc(node, b, width, edits):
                stats["toc_fitted"] += 1
        if b.floats and b.assets and b.assets[0].use_side:
            if edits.align_side(node, b, width):
                stats["side_aligned"] += 1
            else:
                b.review = "当前版心没有足够的侧边留白，浮图保留原位。"
        if b.locked:
            continue
        if b.role == "picture" and opts.fit_objects:
            following = analysis.blocks[b.id + 1 : b.id + 2]
            if _fit_picture(node, b, width, height, edits, following and following[0].role == "figcap"):
                stats["pictures_fitted"] += 1
        if b.role == "table" and (opts.fit_objects or opts.keep_small):
            if any(x.skipped or x.locked or x.local for x in rows[b.id]):
                continue
            grid = _grid(node)
            if grid is None:
                continue
            if opts.fit_objects and _fit_table(node, b, width, grid):
                stats["tables_fitted"] += 1
            if opts.keep_small and _short_table(grid, height, profile.rules["cell"]):
                if _join_table(b, grid):
                    stats["tables_kept"] += 1
                if _join_notes(node, b, grid, by_node, width, height, opts.keep_table_notes):
                    stats["table_notes_kept"] += 1
    return edits, stats
