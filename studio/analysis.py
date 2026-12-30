"""识别结构与实际样式。所有 id 均按原文中的稳定顺序分配，与预览分页无关。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, fields
from operator import attrgetter
from pathlib import Path
import re
import unicodedata


from .docxio import W, M, WP, C, VAL, Package, val, read_package, DocumentError
from .numbering import LabelCounter
from .captions import caption as caption, parse_caption
from .equations import EQ_FIELD, EQ_STYLE, display_kind, expression, field_outside, math_table
from .media import Asset, inspect_assets, resolve_assets
from .presets import HEADINGS, LABELS, Profile, MARGINS, preset

LEVEL_NAME = re.compile(r"^(?:heading|标题|標題|标题级别|h)[ _-]*([1-9])(?:\s*(?:章|级|级标题))?$", re.I)
CN_LEVEL = re.compile(r"^([一二三四五六七八九])级标题$")
CHAPTER = re.compile(r"^第\s*([一二三四五六七八九十百千万〇零两\d]+)\s*([篇章节编部卷])")
NUM_TITLE = re.compile(r"^(\d{1,3}(?:[.．]\d{1,3}){0,8})(?:[.、．])?[\t \u3000]+(.+)$")
NUM_COMPACT = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){1,8})[、.]?([\u4e00-\u9fff].+)$")
UNIT_PREFIX = re.compile(
    r"^(?:[fpnumμµkMGT]?(?:Hz|bps|bit/s|B/s|B|W|V|A|s|m|g|Pa|F|H|Ω|J|rad|Sps|Sa/s)|"
    r"dB(?:m|i|W|Hz)?|℃|°C|km/h|m/s|ppm|rpm|fps)(?![a-zA-Z])"
)
# 组合单位也常出现在标题里。仅排除独立量值或有说明谓语的量值，不把变量 N、L 直接当单位。
MEASUREMENT = re.compile(
    r"^(?:[μumnkMGT]?(?:[Ll]/(?:min|s|h)|N[·⋅]m|Wh|Ah|VA|W[·⋅]h|J/kg|g/(?:cm|m)3)|[μumnkMGT][LlN])"
    r"(?=$|\s*(?:表示(?!法|方法|方式|形式|的|什么|何)|为(?!单位|例|基准|何|起点|什么|了)|是(?!否|什么|不是)|"
    r"相当于|对应(?!关系|表)|等于|约为))"
)
# 四段数字本身也可能是四级标题。仅在后面明确说明地址用途时按正文处理。
IPV4_STATEMENT = re.compile(
    r"(?:为(?!什么|何|了)|是(?!否|什么|不是)|表示|对应)\s*(?:.{1,32}的\s*)?"
    r"(?:(?:本机|本地|远端|默认|备用|首选|静态|管理|公网|私有|DNS|IP(?:v4)?)\s*)?"
    r"(?:地址|主机|网关|服务器|子网|网卡|端口|路由)(?:地址)?"
)
APPENDIX_NUMBER = re.compile(r"^([A-Z](?:\.\d{1,3}){1,8})[.、]?\s+(.+)$")
END_SENT = re.compile(r"[。；，,;！!？?]|\.\s*$")
REFERENCE = re.compile(r"^\[\s*\d{1,4}\s*\]")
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
    math_kind: str = ""
    caption_text: str = ""
    number_text: str = ""
    number_source: str = ""
    compact_chapter: int = 0
    number_note: str = ""
    number_changes: tuple = ()
    number_ranges: tuple = ()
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
    assets: tuple[Asset, ...] = ()
    inline_safe: bool = False

    @property
    def inline_objects(self):
        return any(a.kind in ("math", "symbol") for a in self.assets)

    @property
    def has_figure(self):
        return any(a.kind in ("picture", "chart") for a in self.assets) if self.assets else bool(self.figures)

    @property
    def display(self):
        content = self.excerpt or self.text.strip()
        if self.list_label:
            return (self.list_label + "  " + content).strip()
        return content or {
            "picture": "浮动插图" if self.floats else "嵌入式插图",
            "symbol": "图片符号",
            "equation": "公式或嵌入对象",
            "blank": "空白段落",
        }.get(self.role, LABELS.get(self.role, self.role))

    @property
    def after_display(self):
        return self.caption_text or self.number_text or self.display

    @property
    def contains_formula(self):
        return self.kind == "paragraph" and bool(
            self.formula or self.role == "equation" or any(a.kind == "math" for a in self.assets)
        )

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


# 一份长稿可有数万段。依照数据类声明顺序直接读取槽位，
# 避免每次刷新为每个段落生成所有字段的关键字字典。
_block_values = attrgetter(*(item.name for item in fields(Block) if item.init))


def _copy_block(b, props):
    clone = Block(*_block_values(b))
    clone.original = props
    clone.target = {}
    return clone


class AnalysisCache:
    """将一次识别绑定到不可变原稿。只缓存块信息和结构序号，不长期持有 XML 树。"""

    def __init__(self, key):
        self.key = key
        self.data = None
        self.hits = 0
        self.reviewed = False

    @staticmethod
    def _nodes(pkg):
        return pkg.document.iter(
            *(W + tag for tag in ("p", "tbl", "sdt", "customXml", "ins", "del", "altChunk"))
        )

    @staticmethod
    def _clone(blocks, compact=False):
        if not compact:
            return [_copy_block(b, b.original.copy()) for b in blocks]
        # 只让缓存内部共享完全相同的原始属性。交给核对和排版的字典仍各自独立。
        pool = {}
        saved = []
        for b in blocks:
            key = tuple(b.original.items())
            props = pool.get(key)
            if props is None:
                props = b.original.copy()
                if len(pool) < 384:
                    pool[key] = props
            saved.append(_copy_block(b, props))
        return saved

    def copy_review(self, key):
        # 仅复用未作人工改判的识别结果，不把旧稿的文字、局部样式或决定加入新稿。
        if self.key == key and key and self.reviewed and self.data and not self.data[0]:
            other = AnalysisCache(key)
            other.data = self.data
            other.reviewed = True
            return other

    def keep(self, pkg, choices, analysis, *, review=False):
        if len(analysis.blocks) > 25000:
            return
        order = {n: i for i, n in enumerate(analysis.nodes)}
        index = []
        for pos, n in enumerate(self._nodes(pkg)):
            if n in order:
                if order[n] != len(index):
                    return
                index.append(pos)
        if len(index) != len(order):
            return
        self.data = (
            dict(choices or {}),
            frozenset(index),
            self._clone(analysis.blocks, compact=True),
            analysis.stats.copy(),
            tuple(analysis.notices),
            analysis.proof_block,
        )
        self.reviewed = review

    def _locate(self, pkg, entry):
        _, index, blocks, _, _, protection = entry
        if protection != pkg.proof_block:
            return
        nodes = [n for i, n in enumerate(self._nodes(pkg)) if i in index]
        if len(nodes) == len(blocks):
            return nodes

    def for_numbering(self, pkg, key, confirmed):
        """只复用同一快照的结构索引。语义取自已确认结果，域与书签从包中重新读取。"""
        entry = self.data
        if not entry or not key or key != self.key:
            return
        blocks = entry[2]
        if len(confirmed) != len(blocks) or any(
            a.id != b.id or a.kind != b.kind or a.text != b.text for a, b in zip(blocks, confirmed)
        ):
            raise DocumentError("当前预览与文档结构不匹配，请刷新排版。")
        nodes = self._locate(pkg, entry)
        if nodes is not None:
            return Analysis(confirmed, nodes, {}, [], pkg.proof_block)

    def match(self, pkg, choices):
        entry = self.data
        if not entry or entry[0] != (choices or {}):
            return
        _, _, blocks, stats, notices, protection = entry
        nodes = self._locate(pkg, entry)
        if nodes is None:
            return
        self.hits += 1
        return Analysis(self._clone(blocks), nodes, stats.copy(), list(notices), protection)


def _cell_format(pp, rp):
    """仅对短的扁平属性建立键。多级编号、制表位等嵌套属性按原路径逐段解析。"""
    parts = []
    for group in (pp, rp):
        if group is None:
            parts.append(())
            continue
        if len(group) > 10:
            return None
        key = []
        for item in group:
            if len(item) or len(item.attrib) > 10 or not isinstance(item.tag, str):
                return None
            attrs = tuple(item.items())
            if any(len(v) > 128 for _, v in attrs):
                return None
            key.append((item.tag, attrs))
        parts.append(tuple(key))
    return tuple(parts)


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
        self.plain = {}
        self.cells = {}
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
        # 没有直接格式的段落可以复用样式继承结果。首个长文本串仍按上面的原规则选取。
        plain = (pp is None or len(pp) == 1 and pp[0].tag == W + "pStyle") and (
            rp is None or len(rp) == 1 and rp[0].tag == W + "rStyle"
        )
        cache = self.plain if plain else None
        key = (sid, runstyle)
        if not plain and p.getparent() is not None and p.getparent().tag == W + "tc":
            if (direct := _cell_format(pp, rp)) is not None:
                cache, key = self.cells, (sid, runstyle, direct)
        if cache is not None and (saved := cache.get(key)) is not None:
            name, values, level, why = saved
            return sid, name, values.copy(), level, why
        chain = self.chain(sid)
        plist = [pp] + [s.find(W + "pPr") for s in chain] + [self.defaults.get("pPr")]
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
        name = self.name(sid)
        if cache is not None and len(cache) < (384 if plain else 64):
            cache[key] = (name, attrs.copy(), level, why)
        return sid, name, attrs, level, why


def _int(s, default=None):
    if s is None:
        return default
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
            (
                "jc",
                "spacing",
                "ind",
                "numPr",
                "outlineLvl",
                "keepNext",
                "keepLines",
                "pageBreakBefore",
                "tabs",
            ),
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
            a.tag in (W + "drawing", W + "pict", W + "del", W + "object", W + "txbxContent", W + "pPr")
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
    if re.match(r"^[一二三四五六七八九十百〇零两]{1,6}(?:[、.．:：]\s*|\s+)\S", text):
        if len(text) > 45 or re.match(
            r"^[一二三四五六七八九十百〇零两]+\s*(?:个|年|组|倍|米|秒|项|套|次|种|维|兆|条|月|日)\b", text
        ):
            return "", "", ""
        return "h1", "中文章序", ""
    if re.fullmatch(r"[一二三四五六七八九十百]{1,5}(?:[.、:])?", text):
        return "", "", "h1"
    if re.match(r"^\([一二三四五六七八九十百]+\)\s*\S", text):
        return "h2", "中文括号序号", ""
    text = re.sub(r"(?<=\d)[ \t]*\.[ \t]*(?=\d)", ".", text)
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){1,8}", text) and not text.startswith("0."):
        return "", "", f"h{text.count('.') + 1}"
    title = NUM_TITLE.match(text) or NUM_COMPACT.match(text)
    if title:
        num, tail = title.group(1), title.group(2).strip()
        lvl = num.count(".") + 1
        if not tail or re.match(r"^[%‰°+\-×*/=<>≈≤≥]", tail):
            return "", "", ""
        if lvl == 4 and IPV4_STATEMENT.fullmatch(tail) and all(int(part) <= 255 for part in num.split(".")):
            return "", "IPv4 地址及说明", ""
        if 2 <= lvl <= 4 and re.match(
            r"^版(?:本)?(?:的)?(?:固件|程序|系统|软件|协议|驱动|客户端|服务端)(?:已经|仍然|引入了|支持了|保留了|新增了|修复了|更新了|不再)",
            tail,
        ):
            return "", "软件版本号及说明", ""
        if lvl <= 2 and (unit := UNIT_PREFIX.match(tail) or MEASUREMENT.match(tail)):
            return "", f"数字 {num} 后接单位 {unit[0]}，按测量值处理", ""
        if lvl <= 2 and (
            re.match(
                r"^(?:\d+(?![a-zA-Z\d])|年月|倍|年(?!度|均|报)|次(?!级|数)|个(?!人|性)|秒|毫秒|微秒|纳秒|分钟|小时|千克|毫米|厘米|千米|米|分贝|赫兹|伏特|瓦特|误差为|版本)",
                tail,
            )
        ):
            return "", "", ""
        if (
            re.match(r"^(?:点|至|到|以上|以下|版本|范围|左右|不同|小时|数量级)", tail)
            and lvl == 2
            and not strong
        ) or re.match(r"^[~–—\-±…]", tail):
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


def _table_meta(tbl):
    rows = tbl.findall(W + "tr")
    cells = [r.findall(W + "tc") for r in rows]
    ncol = max((len(r) for r in cells), default=0)
    desc = f"表格  ·  {len(rows)} 行 × {ncol} 列"
    pics = len(list(tbl.iter(*FIG_TAGS)))
    if math_table(rows, cells, pics):
        return desc, "公式布局表，保护对齐及编号", True
    if any(True for _ in tbl.iter(*LOCK_TAGS)) or tbl.find(".//" + W + "tbl") is not None:
        return desc, "含修订、控件或嵌套表格，保留整体布局", False
    if len(rows) < 2 or ncol < 2 or (pics and len(rows) <= 2):
        return desc, "单行、单列或图文布局表，保留整体布局", False
    return desc, "", False


def _scan_para(p, idx, styles, table, row, field_stack, media=None):
    sid, style, attrs, lev, why = styles.para(p)
    text = _text(p)
    tags = Counter(k.tag for k in p.iter())
    seq = (
        "".join(t.text or "" for t in p.iter(W + "instrText"))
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
    if b.figures or b.has_ole:
        b.assets = inspect_assets(p, idx, text, style, attrs.get("size"), media or {})
        b.floats = max(b.floats, sum(o.floating for o in b.assets))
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
            b.math_kind = "ole"
            b.formula += tags[W + "object"]
    elif not b.figures and EQ_FIELD.match(seq) and not b.formula:
        b.formula = 1
        if display_kind(field_outside(p), seq, False) == "inline":
            b.math_kind, b.role = "field_inline", "cell" if table >= 0 else "body"
            b.reason = "含行内 EQ 公式域的文字，保护域指令与结果"
        else:
            b.math_kind, b.locked = "field", True
            b.role, b.reason = "equation", "Word EQ 公式域，保护域指令与结果"
    elif b.formula and not b.figures and display_kind(text, seq, tags[M + "oMathPara"]) != "inline":
        b.math_kind = display_kind(text, seq, tags[M + "oMathPara"])
        b.role, b.locked = "equation", True
        b.reason = "Word 独立公式" + ("，含公式编号" if b.math_kind == "numbered" else "")
        if b.fields:
            b.reason += "，保护自动编号域"
        b.text = (_equation_text(p) + "   " + text).strip()
        b.excerpt = ("Word 公式  " + text).strip()
    elif b.figures:
        b.inline_safe = bool(
            text
            and not b.floats
            and not tags[W + "sectPr"]
            and not tags[W + "pict"]
            and not tags[M + "oMathPara"]
            and not tags[W + "object"]
        )
        b.role = "picture"
        if (
            b.inline_safe
            and b.assets
            and all(
                a.mixed
                and a.fmt != "PDF"
                and not a.fixed
                and (a.kind in ("math", "symbol") or (a.kind == "keep" and a.ask))
                for a in b.assets
            )
        ):
            # 标题、题注和列表也可以含行内符号。先保留其文字上下文，再交给段落分类。
            if re.match(r"^(?:code|preformatted|源代码|代码|程序清单|html preformatted)", style, re.I):
                b.role, b.locked, b.reason = "code", True, "代码样式，保留空格与等宽字体"
            elif tags[W + "tab"] and re.search(r"(?:\t|\.{3,})\s*(?:[IVX]+|\d{1,4})$", text) and not b.seq:
                b.role, b.locked, b.reason = "toc", True, "疑似手工目录，保留制表位"
            else:
                b.role = "cell" if table >= 0 else "body"
                b.reason = why if lev else "含图片公式或符号，图形随文保留"
        elif text or b.floats or tags[W + "pict"] or b.formula or tags[W + "sectPr"]:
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
    elif EQ_STYLE.match(style) and not b.formula:
        b.role, b.locked, b.reason, b.math_kind = "equation", True, "公式专用样式", "text"
    elif tags[W + "tab"] and re.search(r"(?:\t|\.{3,})\s*(?:[IVX]+|\d{1,4})$", text) and not b.seq:
        b.role, b.locked, b.reason = "toc", True, "疑似手工目录，保留制表位"
    if b.formula and not b.math_kind:
        b.math_kind = "inline"
    return b


def _front_marker(stream, i):
    b = stream[i]
    if b.role != "toc":
        return re.fullmatch(r"摘要|中文摘要|abstract", re.sub(r"\s+", "", b.text), re.I)
    if (
        "\t" not in b.text
        or b.fields
        or TOC_STYLE.match(b.style)
        or (i + 1 < len(stream) and stream[i + 1].role == "toc")
    ):
        return True
    # 正文已经出现多个明确编号时，单独的“文字 + 制表位 + 数字”只保护本段。
    # 单行目录、成组目录、目录域和目录样式仍保护前置页。
    return (
        sum(
            bool(re.match(r"^\d{1,3}(?:\.\d{1,3}){1,8}\s+\S", _norm(p.text)))
            for p in stream[:i]
            if p.kind == "paragraph" and not p.locked
        )
        < 2
    )


def _classify(blocks):
    """弱置信度结果留给人确认，不把公式、列表和引用句自动升为标题。"""
    stream = [b for b in blocks if b.table < 0 and b.role != "blank"]
    front_end = next((i for i in range(min(len(stream), 100)) if _front_marker(stream, i)), -1)
    second_page = next((i for i, b in enumerate(stream[:48]) if b.page_hint > 1), 0)
    cover = (
        second_page
        and sum(
            1
            for b in stream[:second_page]
            if re.search(
                "大学|学院|院系|作者|学号|课题组|日期|导师|专业|编制|审核|版本号|报告人|项目名称|学生姓名",
                b.text,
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
        close = ""
        if prev and prev.role == "picture":
            close = "figcap"
        elif nex and nex.role == "table":
            close = "tabcap"
        elif prev and prev.role == "table":
            close = "tabcap"
        elif nex and nex.role == "picture":
            close = "figcap"
        cap = parse_caption(b.text, b.style, b.seq, close, reference=b.cross_reference)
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
        elif (
            re.match(r"^(?:附录(?:\s*[A-Z一二三四五\d])?(?:\s|$|[:：])|appendix\b)", t, re.I) and len(t) < 64
        ):
            b.role, b.reason, phase = "appendix", "附录小节", "body"
            appendix = True
            last_level = 1
        elif cap and not (b.level and not b.seq and not re.search("caption|题注", b.style, re.I)):
            b.role, b.reason, b.review = cap.role, cap.reason, cap.question
        elif b.level and b.level <= 9:
            b.role, phase = f"h{b.level}", "body"
        elif appendix and (match := APPENDIX_NUMBER.match(t)) and not END_SENT.search(t) and len(t) <= 86:
            b.role, b.reason = f"h{match[1].count('.') + 1}", "附录章节编号 " + match[1]
        elif phase == "ref" and compact not in ("致谢", "acknowledgements", "acknowledgments"):
            b.role, b.reason = "ref", "位于参考文献小节"
        elif REFERENCE.match(t) or re.search(r"^(?:bibliography|参考文献正文|文献条目)$", b.style, re.I):
            b.role, b.reason = "ref", "参考文献序号或样式"
        elif not (b.formula or b.fields or b.assets or b.numbered or b.front) and expression(t):
            b.role, b.hint, b.reason = "other", "equation", "纯文本含等式和数学运算符"
            b.review = "这段可能是独立算式，请核对。选择公式将保留原文字和上下标。"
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
            and not _heading_text(t, strong)[0]
        ):
            b.role, b.reason = "title", "文首居中的大号或加粗短段"
        else:
            role, why, hint = _heading_text(t, strong)
            if role:
                b.role, b.reason, phase = role, why, "body"
            elif hint:
                b.role, b.reason, b.hint = "other", "编号短段，可能是列表或标题", hint
                b.review = "标题和列表都可能，请确认。未确认时保留原样。"
            elif (
                i == 0
                and not b.fields
                and not b.formula
                and 4 <= len(compact) <= 52
                and not END_SENT.search(t)
                and re.search(
                    r"(?:工程|试验|实验|评估|测试|设计|技术|分析|检测|验证|调研|研究)报告$|(?:学位|毕业)论文$",
                    compact,
                )
            ):
                b.role, b.hint, b.reason = "other", "title", "文首短段含报告或论文名称"
                b.review = "文首使用了普通段落样式。请核对是否为文题。"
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
                b.role, b.reason = "body", why or ("普通段落" if not b.formula else "含行内公式的正文")
        if b.role in HEADINGS:
            b.level = int(b.role[1])
            if b.level > last_level + 1 and last_level:
                b.review = f"从 {last_level} 级跳至 {b.level} 级，请核对大纲。"
            last_level = b.level
        if b.role == "title" and not cover:
            b.front = False
    for b in blocks:
        b.auto_role = b.role


def _ordinal(raw):
    """只用于核对父级，不改写原稿里的中文序号。"""
    if raw.isdecimal():
        return int(raw)
    if not raw or len(raw) > 4:
        return None
    n = "零一二三四五六七八九"
    raw = raw.replace("两", "二").replace("〇", "零")
    if len(raw) == 1 and raw in n:
        return n.index(raw)
    if "十" in raw:
        a, _, b = raw.partition("十")
        if (not a or len(a) == 1 and a in n) and (not b or len(b) == 1 and b in n):
            return (n.index(a) if a else 1) * 10 + (n.index(b) if b else 0)
    return None


def _check_siblings(history, b, seq, parent):
    """只询问手写标题的同级顺序，不重排段落，不推断缺失内容。"""
    level = len(seq)
    # 遇到新的上级，丢弃下层历史。自动列表、层级冲突不构成后续跳号依据。
    for k in tuple(history):
        if k > level:
            del history[k]
    if (
        b.numbered
        or level != b.level
        or b.review
        or (level > 1 and parent and parent != seq[:-1])
        or (level == 1 and not re.match(r"^第\s*[一二三四五六七八九十百零〇两\d]+\s*章", b.text))
    ):
        history.pop(level, None)
        return
    prefix, n = seq[:-1], seq[-1]
    previous = history.get(level)
    if not previous or previous[0] != prefix:
        history[level] = (prefix, {n: b.id}, n, 1)
        return
    _, seen, last, streak = previous
    label = ".".join(map(str, seq))
    if n in seen:
        b.review = f"标题编号 {label} 与第 {seen[n] + 1} 项重复。请核对层级，确认后保留原号。"
    elif n < last:
        b.review = f"同级标题倒序。第 {seen[last] + 1} 项末级为 {last}，此处为 {n}。请核对原号。"
    elif n > last + 1 and streak >= 2:
        b.review = f"同级标题跳号。第 {seen[last] + 1} 项末级为 {last}，此处为 {n}。请核对原号。"
    seen.setdefault(n, b.id)
    history[level] = (prefix, seen, n, streak + 1 if n == last + 1 and not b.review else 1)


def _sequence_context(blocks):
    """结合前后章号，支持正文样式的中文章号 + 阿拉伯数字小节。"""
    candidates = []
    compact = set()
    resets = set()
    new_scope = False
    linked = {
        b.original.get("num_id")
        for b in blocks
        if b.numbered and b.role in HEADINGS and b.original.get("num_id")
    }
    for b in blocks:
        if b.table < 0 and b.role in ("h1", "appendix", "ref_head", "title"):
            new_scope = True
        if (
            b.table >= 0
            or b.locked
            or b.kind != "paragraph"
            or b.front
            or b.role not in (*HEADINGS, "list", "other", "body")
        ):
            continue
        t = _norm(b.display)
        if not t or len(t) > 86 or END_SENT.search(t):
            continue
        if b.numbered and b.list_label and b.role == "list":
            role, _, hint = _heading_text(t)
            if not (role or hint):
                continue
        elif b.role not in HEADINGS and not b.hint:
            # 无空格的“一绪论”“2测量条件”只有在下文出现对应小节时才采用。
            # 先排除“一体化”“三维”“一组”等普通词和量词，避免将描述提升为标题。
            joined = re.fullmatch(
                r"([一二三四五六七八九十]{1,3}|[1-9]\d{0,2})(?:[\t ]*\n[\t ]*)?"
                r"([\u4e00-\u9fff][^\n]{1,35})",
                t,
            )
            if (
                b.role == "body"
                and not b.formula
                and not b.fields
                and joined
                and not re.match(
                    r"体化|方面|般|定|次|种|维|级|阶|相|组|条|项|个|套|类|路|台|位|对|倍|米|秒|年|月|日|分之|毫米|千米|赫兹|小时|分钟|毫秒|分贝",
                    joined[2],
                )
                and (v := _ordinal(joined[1]))
            ):
                candidates.append((b, (v,)))
                compact.add(b.id)
            continue
        t = re.sub(r"(?<=\d)[ \t]*\.[ \t]*(?=\d)", ".", t)
        ch = re.match(r"^(?:第\s*)?([一二三四五六七八九十百零〇两\d]{1,5})(?:[章篇部、:\s]|\.(?!\d)|$)", t)
        section = re.match(r"^(\d{1,3}(?:\.\d{1,3}){1,8})(?!\d|\.\d)", t)
        if section:
            seq = tuple(int(x) for x in section[1].split("."))
        elif ch and (v := _ordinal(ch[1])) is not None:
            seq = (v,)
        else:
            continue
        if new_scope:
            # 带数字的一级标题会自然开启新分支。无号标题之后也可合法重启节号。
            if len(seq) > 1:
                resets.add(b.id)
            new_scope = False
        candidates.append((b, seq))
    # 没有配对小节的短句既不作为标题，也不隔断其前后的编号证据。
    if compact:
        paired = []
        next_number = ()
        for b, seq in reversed(candidates):
            if b.id in compact and (len(next_number) != 2 or next_number[:1] != seq):
                continue
            paired.append((b, seq))
            next_number = seq
        candidates = paired[::-1]
        compact.intersection_update(b.id for b, _ in candidates)
    branch = {}
    history = {}
    for k, (b, seq) in enumerate(candidates):
        if b.id in resets:
            history.clear()
            branch.clear()
        level = len(seq)
        parent = branch.get(level - 1)
        after = candidates[k + 1][1] if k + 1 < len(candidates) else ()
        child = bool(len(after) == level + 1 and after[:-1] == seq)
        peer = bool(level > 1 and len(after) == level and after[:-1] == seq[:-1] and after[-1] == seq[-1] + 1)
        if b.role == "list" and b.original.get("num_id") in linked:
            # 一套编号的其他级明确关联 Word 标题样式，单独空出的级别可能有意用作列表。
            if child:
                b.hint = f"h{level}"
                b.review = f"上下级编号吻合，但该级未关联标题样式。请核对是否为 {level} 级标题。"
            continue
        if b.role not in HEADINGS and (child or b.numbered and (peer or level > 1 and parent == seq[:-1])):
            b.level = level
            b.role = b.auto_role = f"h{level}"
            b.hint = b.review = ""
            b.reason = "上下级编号吻合" if child else "Word 多级序号与相邻章节吻合"
            if b.id in compact:
                b.compact_chapter = seq[0]
                b.reason = "紧排章号与后续小节吻合"
                if len(compact) == 1 or after[-1] != 1:
                    b.review = "章号和文字未分隔，请核对是否为一级标题。"
        elif b.role == "other" and level == 1 and re.match(r"^\d+[.、]", _norm(b.text)):
            earlier = candidates[k - 1][1] if k else ()
            if (earlier == (seq[0] - 1,) or after == (seq[0] + 1,)) and branch.get(2):
                b.hint = "list"
                b.reason = "小节内的连续短编号"
                b.review = "可能是分项列表，请核对是否属于章节。"
        elif (
            b.role in HEADINGS
            and b.original.get("outline") in (None, 9)
            and b.reason.startswith(
                (
                    "中文章序",
                    "中文括号",
                    "中文章、节",
                    "1 段式",
                    "2 段式",
                    "3 段式",
                    "4 段式",
                    "5 段式",
                    "6 段式",
                    "7 段式",
                    "8 段式",
                    "9 段式",
                )
            )
        ):
            if len(seq) > 1 and parent is not None and parent != seq[:-1]:
                b.review = "编号与最近的上级标题不一致，请核对是否为标题。"
            elif len(seq) > 1 and (child or parent == seq[:-1]) and not b.review:
                b.reason = "与父级或子级编号吻合 · " + ".".join(map(str, seq))
        if b.role in HEADINGS:
            _check_siblings(history, b, seq, parent)
            branch = {key: val for key, val in branch.items() if key < level}
            branch[level] = seq


def analyze(
    pkg: Package, media_choices=None, cache: AnalysisCache | None = None, *, review=False
) -> Analysis:
    if cache is not None and (not review or cache.reviewed):
        cached = cache.match(pkg, media_choices)
        if cached is not None:
            return cached
    styles = Styles(pkg.styles, pkg.numbering, pkg.theme_fonts)
    blocks, nodes = [], []
    floating = []
    stack = []
    page, sections = 1, 0
    body = pkg.document.find(W + "body")
    for node in body:
        if node.tag == W + "p":
            b = _scan_para(node, len(blocks), styles, -1, -1, stack, pkg.media)
            if b.floats and len(b.assets) == 1:
                floating.append((b, node))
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
                    b = _scan_para(p, len(blocks), styles, idx, row, substack, pkg.media)
                    b.page_hint = page
                    if lock or stack:
                        b.inline_safe = False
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
    if floating:
        from .flow import offer_side_space

        offer_side_space(pkg.document, floating)
    provisional = resolve_assets(blocks, media_choices or {}, review=review)
    LabelCounter(styles, pkg.numbering).assign(blocks)
    _sequence_context(blocks)
    stats = {
        "paragraphs": sum(1 for _ in body.iter(W + "p")),
        "tables": sum(1 for _ in body.iter(W + "tbl")),
        "formulas": sum(1 for _ in body.iter(M + "oMath"))
        + sum(
            1
            for n in body.iter()
            if (prog := n.get("ProgID")) and re.search("Equation|MathType|DSMT", prog, re.I)
        ),
        "figures": sum(a.kind in ("picture", "chart") for b in blocks for a in b.assets),
        "image_math": sum(a.kind == "math" for b in blocks for a in b.assets),
        "symbols": sum(a.kind == "symbol" for b in blocks for a in b.assets),
        "floating": sum(a.floating for b in blocks for a in b.assets),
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
    stats["eq_fields"] = sum(b.math_kind in ("field", "field_inline") for b in blocks)
    stats["formulas"] += stats["eq_fields"]
    stats["native_math"] = stats["formulas"]
    stats["formulas"] += stats["image_math"]
    result = Analysis(blocks, nodes, stats, notices, pkg.proof_block)
    # 仍有图形用途不明时，临时提供给核对页的文字判定不能成为排版计划。
    if cache is not None and not provisional:
        cache.keep(pkg, media_choices, result, review=review)
    return result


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
