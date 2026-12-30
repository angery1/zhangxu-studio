"""文稿中的图片角色与定位方式分别判定。只读包内关系，绝不启动嵌入对象。"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
import posixpath
import re
from urllib.parse import unquote

from .docxio import W, WP, R, C

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
ASVG = "{http://schemas.microsoft.com/office/drawing/2016/SVG/main}"
VML = "{urn:schemas-microsoft-com:vml}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
WRAP = {
    "inline": "嵌入型",
    "wrapSquare": "四周型环绕",
    "wrapTight": "紧密型环绕",
    "wrapThrough": "穿越型环绕",
    "wrapTopAndBottom": "上下型环绕",
    "front": "浮于文字上方",
    "behind": "衬于文字下方",
    "anchor": "浮动锚点",
    "vml": "旧式图形",
    "ole": "嵌入对象",
}
NAMES = {
    "picture": "插图",
    "math": "图片公式",
    "symbol": "行内符号",
    "keep": "保留原样",
    "chart": "原生图表",
    "native": "原生公式",
    "other": "嵌入对象",
    "aside": "插图移至侧边留白",
}
CHOICES = ("picture", "math", "symbol", "keep")
MATH_DESC = re.compile(
    r"公式|方程|数学表达式|\\(?:frac|sqrt)|(?:equation|mathtype|formula|latex|mathml)(?![a-z])", re.I
)
SYMBOL_DESC = re.compile(r"行内符号|字母|字符|数学符号|\b(?:glyph|symbol)\b", re.I)
NUMBER = re.compile(
    r"^(?:(?:公式|式|[Ee][Qq]\.?)\s*)?[(（]\s*(?:[A-Za-z0-9一二三四五六七八九十]+[.－\-–—])*\d+[a-z]?\s*[)）]$"
)
FAMILIES = {
    "png": "PNG",
    "svg": "SVG",
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "tif": "TIFF",
    "tiff": "TIFF",
    "gif": "GIF",
    "webp": "WebP",
    "emf": "EMF",
    "wmf": "WMF",
    "pdf": "PDF",
    "bmp": "BMP",
    "ico": "ICO",
    "eps": "EPS",
    "bin": "OLE",
    "vsd": "VSD",
    "vsdx": "VSDX",
}


def media_links(rels, names):
    """只允许引用当前包中已有的部件。外链只记类型，不能作为本地路径。"""
    out = {}
    for rel in rels:
        rid = rel.get("Id")
        if not rid or not rel.get("Type", "").endswith(
            ("/image", "/chart", "/oleObject", "/package", "/diagramData")
        ):
            continue
        if rel.get("TargetMode", "").strip().casefold() == "external":
            out[rid] = ("", "外链")
            continue
        path = unquote(rel.get("Target", "")).replace("\\", "/")
        member = posixpath.normpath(posixpath.join("/word", path)).lstrip("/")
        if member in names:
            ext = member.rsplit(".", 1)[-1].lower()
            out[rid] = (member, FAMILIES.get(ext, "图形"))
    return out


@dataclass(frozen=True, slots=True)
class Asset:
    key: str
    kind: str
    fmt: str
    wrap: str
    width: float
    height: float
    reason: str
    ask: bool = False
    member: str = ""
    fallback: str = ""
    fixed: bool = False
    manual: bool = False
    mixed: bool = False
    offset: int = 0
    side: str = ""
    use_side: bool = False

    @property
    def label(self):
        return NAMES[self.kind]

    @property
    def size(self):
        return (
            f"{self.width / 28.3465:.2f} × {self.height / 28.3465:.2f} cm"
            if self.width and self.height
            else "尺寸未声明"
        )

    @property
    def floating(self):
        return self.wrap not in {"inline", "ole", "vml"}

    @property
    def handling(self):
        if self.side and (self.kind == "aside" or self.use_side):
            return f"移到段落{self.side}侧已有的留白。保留锚定段、环绕方式和尺寸，请在分页预览中核对。"
        if self.fmt == "PDF":
            return "仅预览 PDF 图形的第一页。保留原始文件、尺寸与位置。"
        if self.wrap == "ole" and self.fmt.startswith("PDF"):
            return "只记录用途，保留内嵌 PDF、预览图和位置。不会启动外部程序。"
        if self.kind == "keep" and self.mixed:
            return "保留图形所在整段的原格式。若为公式或字符，选择对应用途即可单独排版文字。"
        if self.kind in ("other", "keep", "native") or self.fixed:
            return "保护整个对象及原有位置，不启动嵌入程序。"
        if self.floating:
            return "保留锚点、环绕和位置，不居中、不缩放、不加图题。"
        if self.kind in ("math", "symbol"):
            if self.wrap == "vml":
                return "保留旧版图形的原位置与尺寸，不自动添加图题。"
            if self.mixed:
                return "随正文排版。保留图像与基线，不单独居中、缩放或添加图题。"
            return "保留所在段原有对齐、编号与行距，不套用插图规则。"
        if self.mixed or self.wrap == "vml":
            return "保留图文所在段落的原格式，不拆分文字或调整图形布局。"
        return "按方案处理独立插图。保留原始图像和比例。"


def _number(v):
    try:
        x = float(v)
        return x if math.isfinite(x) and 0 < x < 1e10 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _vml(shape, key):
    found = re.search(r"(?:^|;)\s*" + key + r"\s*:\s*(\d+(?:\.\d+)?)(pt|in|mm|cm|px)?", shape, re.I)
    return (
        _number(found[1])
        * {"pt": 1, "cm": 72 / 2.54, "in": 72, "mm": 72 / 25.4, "px": 0.75}.get((found[2] or "").lower(), 1)
        if found
        else 0
    )


def _objects(p):
    """一个 AlternateContent 只取一个语义对象，优先 DrawingML。"""
    candidates = (W + "drawing", W + "pict", W + "object")
    for el in p.iter(*candidates):
        ignore = False
        for ancestor in el.iterancestors():
            if ancestor is p:
                break
            if ancestor.tag in (*candidates, W + "txbxContent", W + "del"):
                ignore = True
                break
            if ancestor.tag in (MC + "Choice", MC + "Fallback"):
                parent = ancestor.getparent()
                first = next((child for child in parent if any(True for _ in child.iter(*candidates))), None)
                if first is not ancestor:
                    ignore = True
                    break
        if not ignore:
            yield el


def _geometry(el):
    anchor = el.find(".//" + WP + "anchor")
    wrap = "inline"
    if anchor is not None:
        wrap = "anchor"
        for child in anchor:
            if not isinstance(child.tag, str):
                continue
            t = child.tag.removeprefix(WP)
            if t == "wrapNone":
                wrap = "behind" if anchor.get("behindDoc") in ("1", "true", "on") else "front"
            elif t in WRAP and t.startswith("wrap"):
                wrap = t
    extent = el.find(".//" + WP + "extent")
    if extent is not None:
        return wrap, _number(extent.get("cx")) / 12700, _number(extent.get("cy")) / 12700
    shp = el.find(".//" + VML + "shape")
    styles = shp.get("style", "") if shp is not None else ""
    if el.tag == W + "object":
        wrap = "ole"
    elif el.tag == W + "pict":
        wrap = "anchor" if "position:absolute" in styles.replace(" ", "").lower() else "vml"
        for e in el.iter():
            if str(e.tag).endswith("}wrap"):
                wrap = {
                    "square": "wrapSquare",
                    "tight": "wrapTight",
                    "through": "wrapThrough",
                    "topAndBottom": "wrapTopAndBottom",
                }.get(e.get("type"), "anchor")
    return wrap, _vml(styles, "width"), _vml(styles, "height")


def inspect_assets(p, idx, text, style, font, links):
    found = []
    offset = 0
    offsets = {}
    fragments = []
    for node in p.iter(W + "t", W + "tab", W + "br", W + "cr", W + "drawing", W + "pict", W + "object"):
        if node.tag in (W + "drawing", W + "pict", W + "object"):
            offsets[node] = offset
            continue
        if any(
            a.tag in (W + "drawing", W + "pict", W + "del", W + "object", W + "txbxContent")
            for a in node.iterancestors()
            if a is not p
        ):
            continue
        part = (node.text or "") if node.tag == W + "t" else "\t" if node.tag == W + "tab" else "\n"
        offset += len(part)
        fragments.append(part)
    raw = "".join(fragments)
    lead = len(raw) - len(raw.lstrip())
    for n, el in enumerate(_objects(p)):
        wrap, x, y = _geometry(el)
        docpr = el.find(".//" + WP + "docPr")
        descr = " ".join(docpr.get(k, "")[:160] for k in ("name", "descr", "title")) if docpr is not None else ""
        svg = el.find(".//" + ASVG + "svgBlip")
        primary = el.find(".//" + A + "blip")
        old = el.find(".//" + VML + "imagedata")
        embedded = next((e for e in el.iter() if str(e.tag).endswith("}OLEObject")), None)
        prog = embedded.get("ProgID", "") if embedded is not None else ""

        def link(obj):
            if obj is None:
                return "", ""
            rid = obj.get(R + "embed") or obj.get(R + "id") or obj.get(R + "link")
            return links.get(rid, ("", ""))

        image, fmt = link(primary if primary is not None else old)
        other = ""
        if svg is not None:
            vector, _ = link(svg)
            other, image, fmt = image, vector, "SVG"
        _, ext = link(embedded)
        if old is not None:
            descr += " " + " ".join(v[:160] for k, v in old.attrib.items() if k.endswith(("}title", "alt")))
        ole = el.tag == W + "object" or embedded is not None
        chart = el.find(".//" + C + "chart") is not None
        number = bool(NUMBER.fullmatch(text))
        mixed = bool(text) and not number
        floating = wrap not in ("inline", "vml", "ole")
        em = max(7, min(48, _number(font) or 12))
        fixed = False
        ask = False
        if ole:
            if re.search(r"Equation|MathType|DSMT", prog, re.I):
                kind, why, fmt, fixed = "native", "数学对象，保留可编辑结构", "MathType / OLE", True
            elif re.search(r"AcroExch|PDF", prog, re.I) or ext == "PDF":
                kind, why, fmt, ask = (
                    "keep",
                    "内嵌 PDF，只展示文档保存的预览。请核对用途。",
                    "PDF / OLE",
                    True,
                )
            elif re.fullmatch(r"Visio\.Drawing(?:\.\d+)?", prog, re.I) or ext in ("VSD", "VSDX"):
                subtype = ext if ext in ("VSD", "VSDX") else "OLE"
                kind, why, fmt, fixed = (
                    "other",
                    "Visio 图形，保留可编辑对象和预览",
                    f"Visio / {subtype}",
                    True,
                )
            else:
                kind, why, fmt, fixed = "other", "未激活的嵌入对象，保留其原始数据", ext or "OLE", True
        elif chart:
            kind, why, fmt, fixed = "chart", "Word 图表关系与数据部件", "图表", True
        elif fmt == "外链":
            kind, why, fixed = "keep", "外链内容不载入，保留原位置", True
        elif number or MATH_DESC.search(style + " " + descr) or re.fullmatch(r"equation\s*\d*", style, re.I):
            kind, why = "math", "图像旁有独立公式编号" if number else "样式或替代文字标明公式"
        elif mixed and (SYMBOL_DESC.search(descr) or (0 < x <= em * 1.8 and 0 < y <= em * 1.9 and not floating)):
            kind, why = "symbol", "与文字同段，尺寸接近一个字符"
        elif mixed and not floating and 0 < y <= em * 2.3 and x > em * 1.8:
            kind, why, ask = "math", "与文字同段的扁长图，可能是行内公式", True
        elif mixed and not floating:
            kind, why, ask = "keep", "图像夹在文字中，无法确定是符号、公式还是插图", True
        elif floating:
            kind, why, ask = "picture", "带文字环绕或浮动锚点，需确认图形用途", True
        elif 0 < y <= em * 3.3 and x >= max(em * 3, 3.6 * y):
            kind, why, ask = "math", "独立的扁长图，可能是公式或流程图", True
        elif 0 < x <= em * 2 and 0 < y <= em * 2:
            kind, why, ask = "symbol", "独立小图可能是符号、标志或编号", True
        else:
            kind, why, ask = "picture", "独立图形，需结合题注核对", True
        if fmt == "PDF" and not chart:
            why, ask = "PDF 图形，请核对用途。预览仅显示第一页。", True
        found.append(
            Asset(
                f"{idx}:{n}",
                kind,
                fmt or "图形",
                wrap,
                x,
                y,
                why,
                ask,
                image,
                other,
                fixed,
                False,
                mixed,
                max(0, min(len(text), offsets.get(el, 0) - lead)),
            )
        )
    return tuple(found)


def holds_text(keys, choices):
    """图文同段的插图或原样决定会保护承载该图形的段落。"""
    return any(choices.get(key) in ("keep", "picture") for key in keys)


def _formula_context(b, blocks, asset):
    """仅用于识别页的待确认建议。明确的图题与作者已选的用途优先。"""
    if (
        b.role != "picture"
        or b.locked
        or b.table >= 0
        or b.front
        or b.text
        or len(b.assets) != 1
        or b.fields
        or b.numbered
        or b.formula
        or b.original.get("align") != "center"
        or asset.wrap != "inline"
        or asset.fmt == "PDF"
        or not (asset.width >= 36 and 0 < asset.height <= asset.width / 2)
        or b.id + 1 >= len(blocks)
    ):
        return False
    following = blocks[b.id + 1]
    return (
        following.role == "body"
        and not (following.locked or following.assets or following.table >= 0)
        and re.match(r"^(?:上式(?!样)|式中[，,：:\s])", following.text.lstrip())
    )


def resolve_assets(blocks, choices, *, review=False):
    """将对象级决定映射到段落排版，绝不解除原有的结构性保护。"""
    provisional = False
    top = [b for b in blocks if b.role != "blank" and b.table < 0]
    # 典型两列或三列公式布局表。独立图形与右侧编号同一行，其他格不含文字。
    math_rows = {}
    for b in blocks:
        if b.table >= 0 and blocks[b.table].role == "equation":
            math_rows.setdefault((b.table, b.row), []).append(b)
    math_images = set()
    for row in math_rows.values():
        nonempty = [b for b in row if b.text.strip()]
        objects = [a for b in row for a in b.assets]
        if len(objects) == len(nonempty) == 1 and NUMBER.fullmatch(nonempty[0].text.strip()):
            obj = objects[0]
            if not (obj.fixed or obj.mixed or obj.floating or obj.wrap == "ole" or obj.fmt == "PDF"):
                math_images.add(obj.key)
    adjacent = set()
    for i, b in enumerate(top):
        if b.role == "figcap":
            if i and top[i - 1].assets:
                adjacent.add(top[i - 1].id)
            elif i + 1 < len(top) and top[i + 1].assets:
                adjacent.add(top[i + 1].id)
    for b in blocks:
        if not b.assets:
            continue
        new = []
        for asset in b.assets:
            if asset.key in math_images:
                asset = replace(asset, kind="math", reason="公式布局表内的独立图形与公式编号同行", ask=False)
            if (
                b.id in adjacent
                and len(b.assets) == 1
                and asset.ask
                and not asset.mixed
                and not b.has_ole
                and asset.fmt != "PDF"
                and asset.kind != "symbol"
                and not asset.floating
            ):
                asset = replace(asset, kind="picture", reason="相邻段为图题，按独立插图处理", ask=False)
            manual = choices.get(asset.key)
            if (
                review
                and not manual
                and asset.ask
                and asset.kind == "picture"
                and _formula_context(b, blocks, asset)
            ):
                # 不将暂定结论缓存为排版决定，直接排版的默认行为保持不变。
                provisional = True
                asset = replace(asset, kind="math", reason="紧接的正文在解释公式，请确认独立图片的用途。")
            # 段中只剩短括注时，应让作者选择图形的用途。确认图片公式后整个原段受保护。
            if (
                asset.mixed
                and (asset.ask or asset.kind == "math")
                and asset.wrap == "inline"
                and asset.fmt != "PDF"
                and asset.offset == 0
                and asset.width >= 36
                and len(b.assets) == 1
                and b.table < 0
                and not (b.locked or b.fields or b.formula or b.numbered)
                and b.role in ("ref", "body")
                and b.original.get("align") == "center"
                and re.fullmatch(
                    r"(?:\[[^][\n]{1,16}\]|［[^［］\n]{1,16}］|（[^（）\n]{1,16}）|\([^()\n]{1,16}\))", b.text
                )
            ):
                if manual == "math" or (not manual and not asset.ask and asset.kind == "math"):
                    asset = replace(asset, mixed=False)
                elif not manual:
                    asset = replace(asset, kind="math", reason="独立图片后仅有短括注，请确认是否为图片公式。")
            if manual == "aside" and asset.side and not asset.fixed:
                asset = replace(
                    asset, kind="picture", reason="已确认移到侧边留白", ask=False, manual=True, use_side=True
                )
            elif manual in CHOICES and not asset.fixed:
                asset = replace(asset, kind=manual, reason="已手动判定", ask=False, manual=True)
            new.append(asset)
        b.assets = tuple(new)
        if b.role in ("locked", "toc", "code") or b.has_ole or b.kind != "paragraph":
            continue
        kinds = {a.kind for a in new}
        mixed = any(a.mixed for a in new)
        if any(a.fmt == "PDF" for a in new):
            b.locked = True
            b.role = (
                "equation"
                if kinds == {"math"} and not mixed
                else "symbol"
                if kinds == {"symbol"} and not mixed
                else "locked"
            )
            b.reason = "保留 PDF 图形、尺寸与位置"
        elif kinds <= {"math", "symbol"} and not mixed:
            b.role = "equation" if "math" in kinds else "symbol"
            b.reason = "图片公式，保留编号、图片与对齐" if b.role == "equation" else "图片符号，保留原有尺寸和位置"
            b.locked = True
        elif (
            review
            and "keep" in kinds
            and mixed
            and b.inline_safe
            and b.role != "picture"
            and all(a.kind in ("math", "symbol") or a.kind == "keep" and a.ask and not a.fixed for a in new)
        ):
            # 仅识别页先展示可独立核对的文字。未判定时直接排版仍会保留整个段落。
            provisional = True
        elif "keep" in kinds or (len(kinds) > 1 and not kinds <= {"math", "symbol"}):
            b.locked = True
            b.role = "locked"
            b.reason = "同段图形保留原布局"
        elif mixed and kinds <= {"math", "symbol"} and not b.floats and b.inline_safe:
            if b.role == "picture":
                b.role = "cell" if b.table >= 0 else "body"
                b.locked = False
            if b.role in ("body", "cell"):
                b.reason = "含图片公式或符号，图形随文保留"
        elif mixed or b.floats or b.table >= 0:
            b.locked = True
            if mixed and b.role != "picture":
                b.role, b.level, b.reason = "locked", 0, "图文关系复杂，整段保留原样"
        b.auto_role = b.role
    return provisional


# 仅用于窗口和改动清单。原稿中的图形始终由自身 XML 表示。
def inline_marker(block):
    if not getattr(block, "assets", ()):
        return "〔公式〕"
    kinds = {asset.kind for asset in block.assets}
    if len(kinds) > 1 or getattr(block, "formula", False):
        return "〔行内对象〕"
    return {"math": "〔图片公式〕", "symbol": "〔图片符号〕"}.get(next(iter(kinds)), "〔图形〕")
