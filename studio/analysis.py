"""识别结构与实际样式。所有 id 均按原文中的稳定顺序分配，与预览分页无关。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
import unicodedata


from .docxio import W, M, WP, C, VAL, Package, val, read_package, DocumentError
from .numbering import LabelCounter
from .presets import HEADINGS, LABELS, Profile, MARGINS, preset

LEVEL_NAME = re.compile(r"^(?:heading|标题|標題|标题级别|h)[ _-]*([1-9])(?:\s*(?:章|级|级标题))?$", re.I)
CN_LEVEL = re.compile(r"^([一二三四五六七八九])级标题$")
CHAPTER = re.compile(r"^第\s*([一二三四五六七八九十百千万〇零两\d]+)\s*([篇章节编部卷])")
NUM_TITLE = re.compile(r"^(\d{1,3}(?:[.．]\d{1,3}){0,8})(?:[.、．])?[\t \u3000]+(.+)$")
NUM_COMPACT = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){1,8})[、.]?([\u4e00-\u9fff].+)$")
CAP = re.compile(
    r"^(续?表|图表|图|附图|附表|fig(?:ure)?\.?|tab(?:le)?\.?)\s*"
    r"((?:[A-Z][.-]?)?\d+(?:[.·—–-]\d+)*|[一二三四五六七八九十]+|[IVX]+)(.*)$",
    re.I,
)
CAP_SENTENCE = re.compile(
    r"^(?:中|为|是|可见|给出|展示|显示|所示|列出|说明了|描述了|反映|表明|表示|"
    r"和图|和表|对比了|的|分别|所列|记录了|shows?\b|presents?\b|illustrates?\b|is\b|lists?\b)",
    re.I,
)
UNIT_PREFIX = re.compile(
    r"^(?:[fpnumμµkMGT]?(?:Hz|bps|bit/s|B/s|B|W|V|A|s|m|g|Pa|F|H|Ω|J|rad|Sps|Sa/s)|"
    r"dB(?:m|i|W|Hz)?|℃|°C|km/h|m/s|ppm|rpm|fps)(?![a-zA-Z])"
)
APPENDIX_NUMBER = re.compile(r"^([A-Z](?:\.\d{1,3}){1,8})[.、]?\s+(.+)$")
END_SENT = re.compile(r"[。；，;！!？?]|\.\s*$")
REFERENCE = re.compile(r"^\[\s*\d{1,4}\s*\]")
EQ_NO = re.compile(r"^[（(]\s*(?:[A-Za-z\d]+[.－\-–])*\d+[a-z]?\s*[）)]$")
TOC_STYLE = re.compile(
    r"^(?:toc\s*\d*|目录\s*\d*|table of contents.*|toc heading|目录标题|图表目录|table of figures)$", re.I
)
SPECIAL = (
    "sdt",
    "customXml",
    "ins",
    "del",
    "moveFrom",
    "moveTo",
    "pPrChange",
    "rPrChange",
    "sectPrChange",
    "tblPrChange",
    "tcPrChange",
    "permStart",
    "permEnd",
)
LOCK_TAGS = {W + t for t in SPECIAL}
FIG_TAGS = {W + "drawing", W + "pict"}
EQ_TAGS = {M + "oMath", W + "object"}
TEXT_TAGS = {W + "t", W + "tab", W + "br", W + "cr"}


@dataclass(slots=True)
class Block:
    id: int
    kind: str
    text: str
    role: str
    reason: str = ""
    style: str = ""
    style_id: str = ""
    level: int = 0
    hint: str = ""
    locked: bool = False
    review: str = ""
    table: int = -1
    row: int = -1
    front: bool = False
    numbered: bool = False
    formula: int = 0
    figures: int = 0
    floats: int = 0
    fields: int = 0
    charts: int = 0
    has_ole: bool = False
    seq: str = ""
    chapter: str = ""
    modified: tuple = ()
    # 当前排版结果的进程内标识，仅用于比较相邻两次排版，不写入偏好和报告。
    layout_id: int | None = None
    outcome: str = ""
    skipped: bool = False
    original: dict = field(default_factory=dict)
    target: dict = field(default_factory=dict)
    auto_role: str = ""
    page_hint: int = 0
    excerpt: str = ""
    local: bool = False
    list_label: str = ""
    fixed_tracking: bool = False
    cross_reference: bool = False
    # 原稿与排版稿中独立嵌入图的长宽，单位为磅；仅用于当前会话的分页节选。
    figure_sizes: tuple = ()

    @property
    def display(self):
        content = self.excerpt or self.text.strip()
        if self.list_label:
            return (self.list_label + "  " + content).strip()
        return content or {
            "picture": "浮动插图" if self.floats else "嵌入式插图",
            "equation": "公式或嵌入对象",
            "blank": "空白段落",
        }.get(self.role, LABELS.get(self.role, self.role))

    @property
    def contains_formula(self):
        return self.kind == "paragraph" and bool(self.formula or self.role == "equation")

    @property
    def visible_content(self):
        return self.role != "blank" and not (
            self.role == "toc" and self.kind == "paragraph" and not self.text.strip()
        )

    @property
    def heading(self):
        return self.role in HEADINGS or self.role in ("title", "abstract_head", "ref_head", "appendix")


@dataclass
class Analysis:
    blocks: list[Block]
    nodes: list
    stats: dict
    notices: list
    proof_block: str = ""


class Styles:
    """解析 basedOn 和文档默认值，不根据内部样式 id 的数字猜级别。"""

    def __init__(self, root, numbering=None, theme=None):
        self.theme = theme or {}
        self.styles = {}
        self.default_id = ""
        self.defaults = {}
        if root is not None:
            for st in root.findall(W + "style"):
                key = st.get(W + "styleId")
                if key is None:
                    continue
                self.styles[key] = st
                if st.get(W + "type") == "paragraph" and st.get(W + "default") in ("true", "on", "1"):
                    self.default_id = key
            for tag in ("pPr", "rPr"):
                self.defaults[tag] = root.find(f"{W}docDefaults/{W}{tag}Default/{W}{tag}")
        self.cache = {}
        self.numbers = {}
        if numbering is not None:
            abstracts = {a.get(W + "abstractNumId"): a for a in numbering.iterchildren(W + "abstractNum")}
            for num in numbering.iterchildren(W + "num"):
                ref = val(num, W + "abstractNumId")
                if ref not in abstracts:
                    continue
                levels = {n.get(W + "ilvl"): n for n in abstracts[ref].iterchildren(W + "lvl")}
                for override in num.iterchildren(W + "lvlOverride"):
                    if (replacement := override.find(W + "lvl")) is not None:
                        levels[override.get(W + "ilvl")] = replacement
                self.numbers[num.get(W + "numId")] = levels

    def paragraph_styles(self):
        """Word 固定内置标题的级别，重分类时按样式名寻找本地化目标。"""
        result = {"body": self.default_id}
        for sid, st in self.styles.items():
            if st.get(W + "type") != "paragraph":
                continue
            name = self.name(sid).strip()
            if match := LEVEL_NAME.fullmatch(name):
                result.setdefault("h" + match[1], sid)
        return result

    def style_number(self, sid):
        out = {}
        for st in self.chain(sid):
            num = st.find(f"{W}pPr/{W}numPr")
            if num is None:
                continue
            for k in ("numId", "ilvl"):
                value = val(num, W + k)
                if value is not None:
                    out.setdefault(k, value)
        return out

    def _number_heading(self, sid, attrs):
        """只对明确映射到标题样式或大纲级别的编号自动升格。"""
        levels = self.numbers.get(attrs.get("num_id"), {})
        n = levels.get(attrs.get("num_level"))
        if n is None and sid:
            n = next((el for el in levels.values() if val(el, W + "pStyle") == sid), None)
        if n is None:
            return 0
        ref = val(n, W + "pStyle", "")
        typ = val(n, W + "numFmt", "")
        if typ in ("bullet", "none"):
            return 0
        fmt = val(n, W + "lvlText", "")
        if len(re.findall(r"%[1-9]", fmt)) >= 2 or re.match(r"第%[1-9][章节篇]", fmt):
            attrs["multi_number"] = _int(n.get(W + "ilvl"), 0) + 1
        level = _int(val(n.find(W + "pPr"), W + "outlineLvl"))
        if level is not None and 0 <= level <= 8:
            return level + 1
        for st in self.chain(ref):
            head = LEVEL_NAME.fullmatch(val(st, W + "name", "").strip())
            if head:
                return int(head[1])
            level = _int(val(st.find(W + "pPr"), W + "outlineLvl"))
            if level is not None and 0 <= level <= 8:
                return level + 1
        return 0

    def chain(self, sid):
        if sid not in self.cache:
            seen = set()
            out = []
            k = sid
            while k and k in self.styles and k not in seen and len(out) < 32:
                seen.add(k)
                st = self.styles[k]
                out.append(st)
                k = val(st, W + "basedOn")
            self.cache[sid] = out
        return self.cache[sid]

    def name(self, sid):
        return val(self.styles.get(sid), W + "name", sid or "Normal")

    def para(self, p):
        pp = p.find(W + "pPr")
        sid = val(pp, W + "pStyle", self.default_id)
        chain = self.chain(sid)
        plist = [pp] + [s.find(W + "pPr") for s in chain] + [self.defaults.get("pPr")]
        # 首段常以加粗小标签或上标文献号开头，选可见文本最多的普通文本串。
        run = None
        longest = -1
        for r in p.iterchildren(W + "r"):
            t = r.find(W + "t")
            if t is None:
                continue
            size = len((t.text or "").strip())
            if size > longest and val(r.find(W + "rPr"), W + "vertAlign") not in ("subscript", "superscript"):
                run, longest = r, size
        rp = run.find(W + "rPr") if run is not None else None
        runstyle = val(rp, W + "rStyle", "")
        rlist = [rp] + [s.find(W + "rPr") for s in self.chain(runstyle) + chain] + [self.defaults.get("rPr")]
        attrs = properties(plist, rlist, self.theme)
        level = 0
        why = ""
        explicit = attrs.get("outline")
        if explicit is not None and 0 <= explicit <= 8:
            level = explicit + 1
            why = f"Word 大纲级别 {level}"
        elif explicit is None:
            for st in chain or [None]:
                name = val(st, W + "name", sid)
                match = LEVEL_NAME.fullmatch(name.strip())
                cn = CN_LEVEL.fullmatch(name.strip())
                if match or cn:
                    level = int(match[1]) if match else "一二三四五六七八九".index(cn[1]) + 1
                    why = f"样式「{name}」"
                    break
        builtin = LEVEL_NAME.fullmatch(self.name(sid).strip())
        if builtin and int(builtin[1]) != level:
            level = int(builtin[1])
            why = f"Word 内置样式「{self.name(sid)}」"
        if not level and explicit is None and attrs.get("numbered"):
            level = self._number_heading(sid, attrs)
            if level:
                why = f"多级编号关联到第 {level} 级标题"
        return sid, self.name(sid), attrs, level, why


def _int(s, default=None):
    try:
        return int(s)
    except (ValueError, TypeError, OverflowError):
        return default


def properties(plist, rlist, theme=None):
    props = {}
    for group, elems, tags in (
        (
            "p",
            plist,
            ("jc", "spacing", "ind", "numPr", "outlineLvl", "keepNext", "keepLines", "pageBreakBefore", "tabs"),
        ),
        ("r", rlist, ("sz", "rFonts", "b", "i", "color", "spacing")),
    ):
        for pr in elems:
            if pr is None:
                continue
            for el in pr:
                if not isinstance(el.tag, str) or not el.tag.startswith(W):
                    continue
                key = el.tag[len(W) :]
                if key not in tags:
                    continue
                if key == "spacing" and group == "r":
                    props.setdefault("tracking", el.get(VAL))
                elif key in ("rFonts", "ind", "spacing"):
                    if key == "rFonts" and theme:
                        for name in ("eastAsia", "ascii", "hAnsi"):
                            applied = theme.get(el.get(W + name + "Theme", ""))
                            if applied:
                                props.setdefault(name, applied)
                    for k, v in el.attrib.items():
                        props.setdefault(k.removeprefix(W), v)
                elif key == "numPr":
                    if (num := val(el, W + "numId")) is not None:
                        props.setdefault("num", num)
                    if (ilvl := val(el, W + "ilvl")) is not None:
                        props.setdefault("ilvl", ilvl)
                elif key in ("b", "i", "keepNext", "keepLines", "pageBreakBefore", "tabs"):
                    props.setdefault(key, el.get(VAL, "1") not in ("0", "off", "false"))
                else:
                    props.setdefault(key, el.get(VAL))
    out = {}
    for attr, key in (
        ("eastAsia", "cn"),
        ("ascii", "en"),
        ("jc", "align"),
        ("b", "bold"),
        ("i", "italic"),
        ("color", "color"),
        ("keepNext", "next"),
        ("keepLines", "keep_lines"),
        ("pageBreakBefore", "break_before"),
    ):
        if attr in props:
            out[key] = props[attr]
    if "en" not in out and "hAnsi" in props:
        out["en"] = props["hAnsi"]
    if "outlineLvl" in props:
        out["outline"] = _int(props["outlineLvl"])
    if "num" in props and props["num"] != "0":
        out["numbered"] = True
        out["num_id"] = props["num"]
        out["num_level"] = props.get("ilvl")
    if "tabs" in props:
        out["tabs"] = True
    if (space := _int(props.get("tracking"))) is not None:
        out["tracking"] = space / 20
    if (size := _int(props.get("sz"))) is not None:
        out["size"] = size / 2
    if (line := _int(props.get("line"))) is not None:
        mode = props.get("lineRule", "auto")
        out.update(line_mode=mode, line=round(line / (240 if mode == "auto" else 20), 3))
    for key in ("before", "after"):
        if (num := _int(props.get(key + "Lines"))) is not None:
            out[key], out[key + "_unit"] = num / 100, "line"
        elif (num := _int(props.get(key))) is not None:
            out[key], out[key + "_unit"] = num / 20, "pt"
    if "hangingChars" in props or "hanging" in props:
        out["hanging"] = True
    elif (n := _int(props.get("firstLineChars"))) is not None:
        out["indent"] = n / 100
    elif (n := _int(props.get("firstLine"))) is not None and out.get("size"):
        out["indent"] = round(n / 20 / out["size"], 2)
    return out


def _text(p):
    # Only top-level paragraph text. Ignore text boxes, deleted runs and OMML.
    fragments = []
    for n in p.iter(*TEXT_TAGS):
        if any(
            a.tag in (W + "drawing", W + "pict", W + "del", W + "object", W + "txbxContent")
            for a in n.iterancestors()
            if a is not p
        ):
            continue
        fragments.append(n.text or "" if n.tag == W + "t" else "\t" if n.tag == W + "tab" else "\n")
    return "".join(fragments).strip()


def _equation_text(p):
    return " ".join("".join(n.text or "" for n in m.iter(M + "t")) for m in p.iter(M + "oMath"))[:180]


def _norm(text):
    return unicodedata.normalize("NFKC", text).strip()


def _heading_text(text, strong=False):
    if not text or "\n" in text or len(text) > 86 or END_SENT.search(text):
        return "", "", ""
    if match := CHAPTER.match(text):
        if re.match(r"(?:中|介绍了|给出|说明了|将|为|讨论了|的)", text[match.end() :].lstrip()):
            return "", "", ""
        return ("h2" if match[2] == "节" else "h1"), "中文章、节编号", ""
    if re.match(r"^(chapter|part)\s+[\dIVXLCDM]+\b", text, re.I):
        return "h1", "英文章节编号", ""
    if re.match(r"^[一二三四五六七八九十百]+、\s*\S", text):
        return "h1", "中文大写序号", ""
    if re.match(r"^\([一二三四五六七八九十百]+\)\s*\S", text):
        return "h2", "中文括号序号", ""
    title = NUM_TITLE.match(text) or NUM_COMPACT.match(text)
    if title:
        num, tail = title.group(1), title.group(2).strip()
        lvl = num.count(".") + 1
        if not tail or re.match(r"^[%‰°+\-×*/=<>≈≤≥]", tail):
            return "", "", ""
        if lvl <= 2 and (
            UNIT_PREFIX.match(tail)
            or re.match(
                r"^(?:\d+(?![a-zA-Z\d])|年月|倍|年|次|个|秒|毫秒|微秒|纳秒|分钟|小时|千克|毫米|厘米|千米|米|分贝|赫兹|伏特|瓦特|误差为|版本)",
                tail,
            )
        ):
            return "", "", ""
        if num.startswith("0.") or (
            re.fullmatch(r"\d{2}\.\d{2}\.\d{2}", num) and re.search("记录|日期|试验日志|会议|修订", tail)
        ):
            return "", "", ""
        if lvl == 1 and not strong and (re.match(r"^\d+[.、]", text) or len(tail) > 24):
            return "", "", "h1"
        if lvl == 2 and not strong and re.search(r"[a-z]$", tail) and len(tail) < 4:
            return "", "", "h2"
        return f"h{lvl}", f"{lvl} 段式章节编号 {num}", ""
    if re.match(r"^\d{1,2}[、.][\u4e00-\u9fff]", text):
        return ("h1", "序号与标题字形", "") if strong else ("", "", "h1")
    return "", "", ""


def caption(text, style="", seq="", nearby=False):
    match = CAP.match(_norm(text))
    is_style = bool(re.search("题注|图注|表注|图题|表题|caption", style, re.I))
    if match:
        tail = match[3].strip(" \t:：.、")
        if (
            not is_style
            and not seq
            and (
                CAP_SENTENCE.match(tail)
                or (not nearby and (len(tail) > 88 or re.search(r"[。；！?]|[.]\s*$", tail)))
            )
        ):
            return ""
        return "tabcap" if re.match(r"续?表|附表|tab", match[1], re.I) else "figcap"
    if re.search(r"\bSEQ\s+\"?(?:表|table)\b", seq, re.I) or style in ("表注", "表题"):
        return "tabcap"
    if re.search(r"\bSEQ\s+\"?(?:图|figure)\b", seq, re.I) or style in ("图注", "图题"):
        return "figcap"
    if is_style and (text or seq):
        return "tabcap" if re.match(r"^表|tab", text, re.I) else "figcap"
    return ""


def _table_meta(tbl):
    rows = tbl.findall(W + "tr")
    cells = [r.findall(W + "tc") for r in rows]
    ncol = max((len(r) for r in cells), default=0)
    desc = f"表格  ·  {len(rows)} 行 × {ncol} 列"
    math = len(list(tbl.iter(M + "oMath")))
    ole = len(list(tbl.iter(W + "object")))
    pics = len(list(tbl.iter(*FIG_TAGS)))
    numbers = any(EQ_NO.match(_text(p)) for p in tbl.iter(W + "p"))
    if (math or ole or numbers) and (
        len(rows) == 1 or numbers or (ncol <= 3 and all(any(True for _ in r.iter(*EQ_TAGS)) for r in rows))
    ):
        return desc, "公式布局表，保护对齐及编号", True
    if any(True for _ in tbl.iter(*LOCK_TAGS)) or tbl.find(".//" + W + "tbl") is not None:
        return desc, "含修订、控件或嵌套表格，保留整体布局", False
    if len(rows) < 2 or ncol < 2 or (pics and len(rows) <= 2):
        return desc, "单行、单列或图文布局表，保留整体布局", False
    return desc, "", False


def _scan_para(p, idx, styles, table, row, field_stack):
    sid, style, attrs, lev, why = styles.para(p)
    text = _text(p)
    tags = Counter(k.tag for k in p.iter())
    seq = (
        " ".join(t.text or "" for t in p.iter(W + "instrText"))
        + " "
        + " ".join(t.get(W + "instr", "") for t in p.iter(W + "fldSimple"))
    )
    b = Block(
        idx,
        "paragraph",
        text,
        "body",
        why,
        style,
        sid,
        lev,
        table=table,
        row=row,
        numbered=attrs.get("numbered", False),
        original=attrs,
    )
    b.formula = tags[M + "oMath"]
    b.has_ole = bool(tags[W + "object"])
    b.fixed_tracking = bool(
        attrs.get("tracking") or any(val(r, W + "spacing", "0") != "0" for r in p.iter(W + "rPr"))
    )
    b.figures = sum(tags[t] for t in FIG_TAGS)
    if b.formula:
        fragments = []
        for part in p:
            if part.tag == M + "oMath" or part.tag == M + "oMathPara":
                fragments.append("〔公式〕")
            elif part.tag in (W + "r", W + "hyperlink"):
                fragments.extend(t.text or "" for t in part.iter(W + "t"))
        b.excerpt = "".join(fragments).strip() or "数学公式"
    b.floats = tags[WP + "anchor"]
    b.charts = tags[C + "chart"]
    b.fields = tags[W + "fldSimple"]
    b.cross_reference = bool(re.search(r"\b(?:REF|PAGEREF|NOTEREF)\s", seq, re.I))
    if re.search(r"\bSEQ\s", seq, re.I):
        b.seq = seq.strip()
    in_field = bool(field_stack)
    toc_here = "toc" in field_stack or re.search(r"\bTOC\b", seq, re.I)
    for t in p.iter(W + "fldChar", W + "instrText"):
        if t.tag == W + "instrText":
            if field_stack and re.search(r"\bTOC\b", t.text or "", re.I):
                field_stack[-1] = "toc"
        elif t.get(W + "fldCharType") == "begin":
            field_stack.append("field")
            b.fields += 1
        elif t.get(W + "fldCharType") == "end" and field_stack:
            field_stack.pop()
    if (
        toc_here
        or TOC_STYLE.match(style)
        or re.sub(r"\s+", "", text).lower() in ("目录", "contents", "tableofcontents")
    ):
        b.role, b.locked, b.reason = "toc", True, "目录或目录域，保留原有链接与页码"
    elif any(k in tags for k in LOCK_TAGS) or in_field or bool(field_stack):
        b.role, b.locked, b.reason = "locked", True, "修订、内容控件或跨段域"
    elif tags[W + "txbxContent"] or tags[W + "altChunk"] or tags[W + "subDoc"]:
        b.role, b.locked, b.reason = "locked", True, "包含文本框或引用内容"
    elif b.has_ole:
        is_eq = any(re.search("Equation|MathType|DSMT", t.get("ProgID", ""), re.I) for t in p.iter())
        b.role, b.locked = ("equation" if is_eq else "locked"), True
        b.reason = "MathType / 旧公式对象，保留原样" if is_eq else "OLE 嵌入对象，保留原样"
        if is_eq:
            b.formula += tags[W + "object"]
    elif b.formula and (
        tags[M + "oMathPara"]
        or not text
        or EQ_NO.match(text)
        or re.fullmatch(r"[\s,.;，。；:：()（）\-\d]*", text)
    ):
        b.role, b.locked, b.reason = "equation", True, "独立数学公式，保留编号、制表位和行距"
        b.text = (_equation_text(p) + "   " + text).strip()
        b.excerpt = ("Word 公式  " + text).strip()
    elif b.figures:
        b.role = "picture"
        if text or b.floats or tags[W + "pict"] or b.formula or tags[W + "sectPr"]:
            b.locked, b.reason = True, "图文混排或浮动对象，保留锚点和环绕"
        else:
            b.reason = "嵌入式图片或图表"
    elif not text and not b.seq:
        if lev and b.numbered:
            b.role, b.reason = f"h{lev}", why
        else:
            b.role, b.locked, b.reason = "blank", True, "空白、分页符或分节段"
    elif table >= 0:
        b.role, b.reason = "cell", "表格单元格"
    elif re.match(r"^(?:code|preformatted|源代码|代码|程序清单|html preformatted)", style, re.I):
        b.role, b.locked, b.reason = "code", True, "代码样式，保留空格与等宽字体"
    elif re.match(r"^(?:equation|公式|数学公式)\s*\d*$", style, re.I):
        b.role, b.locked, b.reason = "equation", True, "公式专用样式"
    elif tags[W + "tab"] and re.search(r"(?:\t|\.{3,})\s*(?:[IVX]+|\d{1,4})$", text) and not b.seq:
        b.role, b.locked, b.reason = "toc", True, "疑似手工目录，保留制表位"
    return b


def _classify(blocks):
    """弱置信度结果留给人确认，不把公式、列表和引用句自动升为标题。"""
    stream = [b for b in blocks if b.table < 0 and b.role != "blank"]
    front_end = next(
        (
            i
            for i, b in enumerate(stream[:100])
            if b.role == "toc" or re.fullmatch(r"摘要|中文摘要|abstract", re.sub(r"\s+", "", b.text), re.I)
        ),
        -1,
    )
    second_page = next((i for i, b in enumerate(stream[:48]) if b.page_hint > 1), 0)
    cover = (
        second_page
        and sum(
            1
            for b in stream[:second_page]
            if re.search(
                "大学|学院|院系|作者|学号|课题组|日期|导师|专业|编制|审核|版本号|报告人|项目名称|学生姓名", b.text
            )
        )
        >= 2
    )
    if cover and front_end == -1:
        front_end = second_page
    phase = "body"
    appendix = False
    last_level = 0
    for i, b in enumerate(stream):
        b.front = 0 <= i < front_end
        if b.locked or b.kind == "table" or b.role == "picture":
            if b.role == "toc":
                phase = "body"
            continue
        t = _norm(b.text)
        compact = re.sub(r"\s+", "", t).lower()
        strong = bool(b.original.get("bold") or b.original.get("size", 0) >= 14 or b.original.get("next"))
        prev = stream[i - 1] if i else None
        nex = stream[i + 1] if i + 1 < len(stream) else None
        close = (prev and prev.role == "picture") or (nex and nex.kind == "table")
        cap = caption(t, b.style, b.seq, close)
        if b.style.lower() in ("title", "文稿标题", "文档标题", "论文题目", "标题", "主标题"):
            b.role, b.reason = "title", f"样式「{b.style}」"
        elif compact in ("摘要", "中文摘要", "英文摘要", "abstract", "内容摘要"):
            b.role, b.reason, phase = "abstract_head", "摘要小节", "abstract"
        elif re.match(r"^(?:摘\s*要|abstract)\s*[:：]", t, re.I):
            b.role, b.reason, phase = "abstract", "带摘要标签的段落", "abstract"
        elif re.match(r"^(?:关\s*键\s*[词字]|key\s*words?|index terms)\s*[:： ]", t, re.I):
            b.role, b.reason, phase = "keywords", "中英文关键词", "body"
        elif compact in ("参考文献", "参考资料", "references", "bibliography", "文献目录"):
            b.role, b.reason, phase = "ref_head", "参考文献小节", "ref"
        elif re.match(r"^(?:附录(?:\s*[A-Z一二三四五\d])?(?:\s|$|[:：])|appendix\b)", t, re.I) and len(t) < 64:
            b.role, b.reason, phase = "appendix", "附录小节", "body"
            appendix = True
            last_level = 1
        elif cap and not (b.level and not b.seq and not re.search("caption|题注", b.style, re.I)):
            b.role, b.reason = cap, ("Word SEQ 题注域" if b.seq else "题注样式或图表编号")
        elif b.level and b.level <= 9:
            b.role, phase = f"h{b.level}", "body"
        elif appendix and (match := APPENDIX_NUMBER.match(t)) and not END_SENT.search(t) and len(t) <= 86:
            b.role, b.reason = f"h{match[1].count('.') + 1}", "附录章节编号 " + match[1]
        elif phase == "ref" and compact not in ("致谢", "acknowledgements", "acknowledgments"):
            b.role, b.reason = "ref", "位于参考文献小节"
        elif REFERENCE.match(t) or re.search(r"^(?:bibliography|参考文献正文|文献条目)$", b.style, re.I):
            b.role, b.reason = "ref", "参考文献序号或样式"
        elif (
            b.numbered
            or re.match(r"^(?:list|列表|项目符号)", b.style, re.I)
            or re.match(r"^(?:[•●▪◆]|[（(]\d{1,3}[)）])", t)
        ):
            b.role, b.reason = "list", "列表或自动编号，保留层级与缩进"
            maybe_level = b.original.get("multi_number")
            if maybe_level and 1 <= maybe_level <= 9 and not END_SENT.search(t) and len(t) < 54:
                b.hint, b.review = f"h{maybe_level}", f"多级编号短段可能为 {maybe_level} 级标题，请核对。"
            elif strong and not END_SENT.search(t) and len(t) <= 32:
                b.review = "编号短段可能是标题，请确认层级。"
        elif b.front and (
            re.search("学校|大学|学院|姓名|作者|学号|日期|导师|专业|单位|报告人|年.*月", t) or i > 0
        ):
            b.role, b.reason = "cover", "卷首信息"
        elif (
            i == 0
            and len(t) <= 72
            and b.original.get("align") == "center"
            and strong
            and not NUM_TITLE.match(t)
            and not CHAPTER.match(t)
        ):
            b.role, b.reason = "title", "文首居中的大号或加粗短段"
        else:
            role, why, hint = _heading_text(t, strong)
            if role:
                b.role, b.reason, phase = role, why, "body"
            elif hint:
                b.role, b.reason, b.hint = "other", "编号短段，可能是列表或标题", hint
                b.review = "标题和列表都可能，请确认。未确认时保留原样。"
            elif compact in (
                "引言",
                "绪论",
                "前言",
                "结论",
                "总结",
                "致谢",
                "introduction",
                "conclusion",
                "acknowledgements",
                "acknowledgments",
            ):
                b.role, b.reason, phase = "h1", "常见章节名", "body"
            elif phase == "abstract":
                b.role, b.reason = "abstract", "位于摘要小节"
            elif (
                strong
                and len(t) < 36
                and not END_SENT.search(t)
                and not b.formula
                and not b.fields
                and (b.original.get("size", 0) >= 14 or b.original.get("align") == "center")
            ):
                b.role, b.review, b.reason = (
                    "other",
                    "疑似无编号标题，请指定类别或保留。",
                    "大号短段，未找到层级依据",
                )
            else:
                b.role, b.reason = "body", "普通段落" if not b.formula else "含行内公式的正文"
        if b.role in HEADINGS:
            b.level = int(b.role[1])
            if b.level > last_level + 1 and last_level:
                b.review = f"从 {last_level} 级跳至 {b.level} 级，请核对大纲。"
            last_level = b.level
        if b.role == "title" and not cover:
            b.front = False
    for b in blocks:
        b.auto_role = b.role


def analyze(pkg: Package) -> Analysis:
    styles = Styles(pkg.styles, pkg.numbering, pkg.theme_fonts)
    blocks, nodes = [], []
    stack = []
    page, sections = 1, 0
    body = pkg.document.find(W + "body")
    for node in body:
        if node.tag == W + "p":
            b = _scan_para(node, len(blocks), styles, -1, -1, stack)
            if b.original.get("break_before") and blocks:
                page += 1
            b.page_hint = page
            blocks.append(b)
            nodes.append(node)
            page += sum(1 for el in node.iter(W + "br") if el.get(W + "type") == "page")
            section = node.find(f"{W}pPr/{W}sectPr")
            if section is not None:
                sections += 1
                if val(section, W + "type", "nextPage") not in ("continuous", "nextColumn"):
                    page += 1
        elif node.tag == W + "tbl":
            desc, lock, equation = _table_meta(node)
            idx = len(blocks)
            blocks.append(
                Block(
                    idx,
                    "table",
                    desc,
                    "equation" if equation else "table",
                    lock or "Word 表格",
                    locked=bool(lock or stack),
                    page_hint=page,
                )
            )
            nodes.append(node)
            substack = []
            for row, tr in enumerate(node.iterchildren(W + "tr")):
                for p in tr.iter(W + "p"):
                    if any(a.tag in (W + "p", W + "txbxContent") for a in p.iterancestors()):
                        continue
                    b = _scan_para(p, len(blocks), styles, idx, row, substack)
                    b.page_hint = page
                    if lock or stack:
                        b.locked = True
                        b.reason = lock or "表格在域内"
                    blocks.append(b)
                    nodes.append(p)
        elif node.tag == W + "sectPr":
            sections += 1
        elif node.tag in (W + "sdt", W + "customXml", W + "ins", W + "del", W + "altChunk"):
            toc = any(re.search(r"\bTOC\b", t.text or "", re.I) for t in node.iter(W + "instrText"))
            b = Block(
                len(blocks),
                "group",
                "自动目录" if toc else "内容控件或修订区块",
                "toc" if toc else "locked",
                "保留控件内部结构",
                locked=True,
                page_hint=page,
            )
            nodes.append(node)
            blocks.append(b)
    _classify(blocks)
    LabelCounter(styles, pkg.numbering).assign(blocks)
    stats = {
        "paragraphs": sum(1 for _ in body.iter(W + "p")),
        "tables": sum(1 for _ in body.iter(W + "tbl")),
        "formulas": sum(1 for _ in body.iter(M + "oMath"))
        + sum(1 for n in body.iter() if re.search("Equation|MathType|DSMT", n.get("ProgID", ""), re.I)),
        "figures": sum(1 for _ in body.iter(*FIG_TAGS)),
        "charts": sum(1 for _ in body.iter(C + "chart")),
        "ole": sum(1 for _ in body.iter(W + "object")),
        "sections": sections,
        "fields": sum(1 for n in body.iter(W + "fldChar") if n.get(W + "fldCharType") == "begin")
        + sum(1 for _ in body.iter(W + "fldSimple")),
        "bookmarks": sum(1 for _ in body.iter(W + "bookmarkStart")),
    }
    notices = [pkg.notice] if pkg.notice else []
    if stack:
        notices.append("存在未闭合的域，相关段落已保护。")
    return Analysis(blocks, nodes, stats, notices, pkg.proof_block)


@dataclass
class Learned:
    profile: Profile
    counts: dict
    margins: dict
    evidence: dict
    rotate_margins: bool = False


def _page_format(pkg):
    """只接受各节一致、或横向页的长短边正好交换的常规边距。"""
    sets, normalized = [], []
    kinds = set()
    for section in pkg.document.iter(W + "sectPr"):
        if any(a.tag in (W + "sectPrChange", W + "del") for a in section.iterancestors()):
            continue
        el = section.find(W + "pgMar")
        if el is None:
            return {}, False
        values = tuple(_int(el.get(W + k)) for k in MARGINS)
        if any(v is None or v < 0 or v * 2.54 / 1440 > 25 for v in values):
            return {}, False
        size = section.find(W + "pgSz")
        landscape = size is not None and (
            size.get(W + "orient") == "landscape"
            or (_int(size.get(W + "w")) or 0) > (_int(size.get(W + "h")) or 100000)
        )
        kinds.add(landscape)
        sets.append(values)
        normalized.append(values[2:] + values[:2] if landscape else values)
    rotate = len(kinds) == 2 and len(set(normalized)) == 1 and len(set(sets)) > 1
    if not rotate and len(set(sets)) != 1:
        return {}, False
    chosen = normalized[0] if rotate else sets[0]

    def cm(v):
        n = v * 2.54 / 1440
        return round(n, 2) if round(round(n, 2) * 1440 / 2.54) == v else round(n, 3)

    return {k: cm(v) for k, v in zip(MARGINS, chosen)}, rotate


def shared_margins(pkg):
    return _page_format(pkg)[0]


def sample_document(source: Path, base=None):
    """以实际匹配的文段为样本，只采纳明确出现过的版式值。"""
    import copy

    pkg = read_package(source)
    doc = analyze(pkg)
    evidence = {}
    profile = copy.deepcopy(base or preset())
    # 只返回格式，不把来源路径、文件名、段落片段或样式名带入持久化对象。
    profile.name = "样稿方案"
    groups = {}
    for b in doc.blocks:
        if not b.locked and not b.front and b.role in profile.rules and b.text and not b.review:
            groups.setdefault(b.role, []).append(b.original)
    counts = {}
    for key, rule in profile.rules.items():
        samples = groups.get(key, [])
        rule.enabled = False
        if not samples:
            continue
        found = set()
        for keys in (
            ("cn",),
            ("en",),
            ("align",),
            ("size",),
            ("bold",),
            ("italic",),
            ("color",),
            ("line_mode", "line"),
            ("indent",),
            ("before_unit", "before"),
            ("after_unit", "after"),
            ("next",),
            ("keep_lines",),
            ("break_before",),
        ):
            votes = Counter(tuple(o[k] for k in keys) for o in samples if all(k in o for k in keys))
            if keys[0] in ("cn", "en"):
                votes = Counter(
                    {
                        key: count
                        for key, count in votes.items()
                        if key[0]
                        and not re.search("Cambria Math|Wingdings|Webdings|MT Extra|Symbol", key[0], re.I)
                    }
                )
            if not votes:
                continue
            values, frequency = votes.most_common(1)[0]
            # 局部强调、彩色警告或偶然的斜体不能代表该类全部段落。
            if keys[0] in ("bold", "italic", "color") and 2 * frequency <= len(samples):
                continue
            for attr, value in zip(keys, values):
                if attr in ("bold", "italic"):
                    value = "on" if value else "off"
                if attr == "color":
                    if not value or (value != "auto" and not re.fullmatch(r"[0-9A-Fa-f]{6}", value)):
                        continue
                    if value != "auto":
                        value = value.upper()
                if attr == "align" and value not in ("left", "right", "both", "center"):
                    continue
                if attr in ("cn", "en") and (not value or len(value) > 80 or value.startswith(("+", "@"))):
                    continue
                if attr == "cn":
                    value = {"simsun": "宋体", "simhei": "黑体", "kaiti": "楷体", "fangsong": "仿宋"}.get(
                        value.lower(), value
                    )
                if attr == "size" and not 1 <= value <= 200:
                    continue
                if attr == "indent" and not 0 <= value <= 30:
                    continue
                if attr in ("before", "after") and not 0 <= value <= 200:
                    continue
                if attr == "line" and not 0.1 <= value <= (12 if rule.line_mode == "auto" else 240):
                    continue
                if attr == "line_mode" and value not in ("auto", "exact", "atLeast"):
                    continue
                setattr(rule, attr, value)
                found.add(attr)
        if found:
            evidence[key] = found
            counts[key] = len(samples)
            rule.enabled = True
    if not counts:
        raise DocumentError("未能从样稿读取明确的段落样式，请换一份带正文或标题的文档。")
    profile.settings.add_figure = profile.settings.add_table = False
    profile.settings.rotate_margins = profile.settings.black_lists = False
    margins, rotate = _page_format(pkg)
    return Learned(profile, counts, margins, evidence, rotate)


def learn(source: Path, base=None):
    learned = sample_document(source, base)
    return learned.profile, learned.counts
