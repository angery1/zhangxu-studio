"""重编号的目标、旧号、书签和手工引用映射。所有定位均以原稿为准，不连锁替换。"""

from __future__ import annotations

from collections import defaultdict, Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
import re
import unicodedata

from .analysis import _ordinal
from .captions import parse_caption, _TRANSLATE
from .number_tokens import Tape, NumberEdits, sequence_slots
from .docxio import DocumentError
from .equations import math_no
from .media import inline_marker

LABELS = {"figcap": "图", "tabcap": "表", "equation": "式"}
TYPES = tuple(LABELS)
_CN = r"一二三四五六七八九十两零〇"
_N = rf"(?:\d{{1,6}}|[{_CN}]{{1,5}})"
_SEP = r"[-.·–—‐‑−﹣]"
_NUM = rf"(?:[A-Za-z]\s*+(?:{_SEP}\s*+)?+)?{_N}(?:\s*+{_SEP}\s*+{_N}){{0,5}}"
_ROMAN = r"(?:[IVXLCDM]{1,9}|[Ⅰ-Ⅻⅰ-ⅻ]{1,3})(?![A-Za-z])"
_LABEL = (
    r"(?:(?:附|续)?(?:图表|图|表)|公式|式|方程|(?<![A-Za-z])(?:fig(?:ure)?|tab(?:le)?|eq(?:uation)?)s?\.?)"
)
_POSSIBLE = re.compile(
    r"图|圖|表|式|方程|[（(【\[]\s*[\d一二三四五六七八九十]|fig|tab|eq|ｆｉｇ|ｔａｂ|ｅｑ", re.I
)
_HIT = re.compile(
    rf"(?P<label>{_LABEL})\s*+(?:第\s*+)?(?:[\[(]\s*+)?(?P<num>{_NUM}|{_ROMAN})(?!\d|[.]\d)", re.I
)
_NEXT = re.compile(
    rf"\s*+(?P<sep>[、,，~～至到]|及|和|与|或|and\b|to\b|[-–—−](?=\s*[\[(])|(?<=[a-zA-Z)])[-–—−])\s*+(?:(?P<open>[\[(])\s*+)?(?P<num>{_NUM})(?!\d|[.]\d)",
    re.I,
)
_PAREN = re.compile(rf"(?P<br>[\[(])\s*(?P<num>{_NUM})(?P<sub>[A-Za-z]?)\s*(?P<end>[])])")
_POSTFIX = re.compile(rf"第\s*(?P<num>{_NUM})\s*式(?!样|子)")
_DERIVATION = re.compile(
    r"\s*(?:[,，]?\s*(?:得|得到|可得|计算得|联立得|可化为|化简为|合并为|可整理为|等价于|可表示为))\s*"
)
_SPLIT_NUMBER = re.compile(r"\s*\ufffc(?:\s*\ufffc)*\s*[\d.\-–—]")
_NOT_MATH = re.compile(
    r"(?:样式|格式|模式|方式|形式|文献|编号|文中第|条款|条目|列表|步骤|工况|假设|项目|附注|参考资料)\s*$"
)
_EQTEXT = re.compile(rf"[\[(]\s*(?P<num>{_NUM})(?P<sub>[a-zA-Z]?)\s*[])]\s*$")
_NEAR = re.compile(
    r"(?:将|由|把|代入|联立|联解|结合|带入|见|参照|根据|参见|整理|利用|参阅|依照|和|与|至|、)\s*$"
)
_PAREN_RANGE = re.compile(r"[])]\s*[-–—−~～]\s*$")
_PREDICATE = re.compile(
    r"(?:中|可知|可得|得到|求得|可见|所示|给出|代入|得到|两侧|两边|等号|相加|相减|联立|即为)"
)
_UNITS = re.compile(
    r"^\s*(?:[kmgtnμ]?hz|[kmg]?bps|dB[mW]?|mm|km|ms|kW|mW|kg|MHz|GHz|[smvawg]|[μun]m|m/s|mv|ma|dbi|kb|mb|gb|tb|[kmg]?bit|rpm|khz|[mμu]?s)(?![A-Za-z0-9])|^\s*[%°℃]",
    re.I,
)
_FALSE_PREFIX = re.compile(
    r"(?:代表|发表|报表|填表|仪表|手表|秒表|水表|电表|里程表|功率表|万用表|电[压流]表|压力表|流量表|转速表|图表格|图像|插图中|格式|模式|方式|样式|形式|正式|调制方式|算式中)$"
)
_BAD_SUFFIX = re.compile(
    r"^\s*(?:个|次|组|项|月|日|年|时|处|种|张|位|块|台|套|只|件|支|册|份(?=$|[\s，。、,;；：:)）])|号线|小时|分钟|秒|倍|天|度|周|米)"
)
_FIELD_START = re.compile(r'^\s*REF\s+"?([\w.]+)', re.I)
_SPACE = re.compile(r"\s+")
_CODE = re.compile(r"(?:https?://|www\.|[\w.]+[@\\])[^\s，。；、]*$|[/_#\\]$", re.I)
_CROSS_CHAPTER = re.compile(
    r"(?:[前后上下另跨异]一?[篇章节文]|上述|前述|前面|后面|前一|另一|他章|附录|续[图表]|"
    r"第\s*[\d一二三四五六七八九十百]+\s*[章篇节]|(?<![a-z])(?:chapters?|previous|next|appendix|earlier|above|below)\b)",
    re.I,
)
_EXPLICIT = re.compile(rf"第\s*({_N})\s*章(?:中的?|内的?|的)?\s*$")


def _fold(t):
    return t.translate(_TRANSLATE)


def canonical(raw):
    if raw and raw[0] != "0" and raw.isascii() and raw.isdecimal():
        return raw
    raw = _SPACE.sub("", _fold(raw)).upper()

    def part(s):
        n = _ordinal(s) if len(s) <= 6 else None
        return str(n) if n is not None else s

    return "-".join(part(s) for s in re.split(_SEP, raw))


def _roman_chapter(raw):
    raw = unicodedata.normalize("NFKC", raw).upper()
    if not re.fullmatch(r"(?=.)M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", raw):
        return ""
    values = dict(I=1, V=5, X=10, L=50, C=100, D=500, M=1000)
    seq = [values[c] for c in raw] + [0]
    return str(sum(-a if a < b else a for a, b in zip(seq, seq[1:])))


def _chapter(b):
    if b.compact_chapter:
        return str(b.compact_chapter)
    t = _fold(b.display).strip()
    if m := re.match(rf"^(?:chapter|chap\.)\s+({_ROMAN})(?=\W|$)", t, re.I):
        return _roman_chapter(m[1])
    if m := re.match(rf"^\(\s*({_N})\s*\)", t):
        return str(_ordinal(m[1]) or "")
    if m := re.match(r"^(?:附录|Appendix)\s*([A-Z])(?=\W|[\u3400-\u9fff]|$)", t, re.I):
        return m[1].upper()
    m = re.match(
        rf"^(?:第\s*|(?:chapter|chap\.)\s*)?({_N})(?=\s*(?:章|篇|部分)|[、/\s:)]|\.(?!\d)|$)", t, re.I
    )
    if m:
        v = _ordinal(m[1])
        if v:
            return str(v)
    return ""


def _family(label):
    return (
        "tabcap"
        if re.match(r"^(?:附|续)?表|tab", label, re.I)
        else "figcap"
        if re.match(r"^(?:附|续)?图|fig", label, re.I)
        else "equation"
    )


def _trim(t, a, z):
    while a < z and t[a].isspace():
        a += 1
    while z > a and t[z - 1].isspace():
        z -= 1
    return a, z


@dataclass(slots=True)
class Token:
    code: str
    block: int
    role: str
    chapter: str
    section: int
    old: str
    a: int
    z: int
    kind: str
    context: str
    issue: str = ""
    cautious: str = ""
    pinned: str = ""
    parent: str = ""
    seq: str = ""
    seq_position: int = 0
    seq_value: str = ""
    style: str = ""
    owner: object = None
    sub: str = ""
    explicit_chapter: str = ""
    counter: str = ""
    snippet_at: int = 0
    prefix: str = ""
    suffix: str = ""
    image_formula: bool = False

    @property
    def key(self):
        return canonical(self.old)

    @property
    def label(self):
        return self.render(self.old)

    def render(self, value):
        if self.kind == "counter":
            return "序号 " + value
        if self.prefix or self.suffix:
            return self.prefix + value + self.suffix
        return LABELS[self.role] + ("（" + value + "）" if self.role == "equation" else value)


@dataclass(slots=True)
class Catalog:
    targets: list = field(default_factory=list)
    refs: list = field(default_factory=list)
    tapes: dict = field(default_factory=dict)
    chapters: dict = field(default_factory=dict)
    extras: dict = field(default_factory=dict)
    sequences: dict = field(default_factory=dict)
    stamp: str = ""
    ignored: int = 0
    local_blocks: set = field(default_factory=set)

    def finalize(self):
        self.stamp = sha256(
            json.dumps(
                [
                    self.sequences,
                    *[
                        (
                            t.code,
                            t.role,
                            t.chapter,
                            t.section,
                            t.old,
                            t.a,
                            t.z,
                            t.kind,
                            t.issue,
                            t.cautious,
                            t.pinned,
                            t.parent,
                            t.seq,
                            t.seq_position,
                            t.seq_value,
                            t.style,
                            t.sub,
                            t.explicit_chapter,
                            t.counter,
                            t.context,
                        )
                        for t in (*self.targets, *self.refs, *self.extras.values())
                    ],
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()


def _snippet(t, a, z, marker):
    start = max(a - 34, 0)
    end = min(len(t), max(z + 48, 70))
    content = _SPACE.sub(" ", t[start:end].replace("\ufffc", marker)).strip()
    return ("…" if start else "") + content + ("…" if end < len(t) else "")


def _token(b, tape, role, chapter, section, a, z, kind):
    token = Token(
        ("t" if kind in ("target", "continuation") else "r") + str(b.id),
        b.id,
        role,
        chapter,
        section,
        tape.text[a:z],
        a,
        z,
        kind,
        _snippet(tape.text, a, z, inline_marker(b)),
    )
    # 上下文中的准确偏移，同句多次出现同号时也能点对当前一处。
    left = tape.text[max(0, a - 34) : a]
    token.snippet_at = (1 if a > 34 else 0) + len(
        _SPACE.sub(" ", left.replace("\ufffc", inline_marker(b))).lstrip()
    )
    # 预览保留原文的语言、括号和分项后缀。只写回 a:z 之间的编号。
    if label := _TEXT_PREFIX.search(_fold(left)):
        token.prefix = _SPACE.sub(" ", left[label.start() :])
    tail = tape.text[z : z + 12]
    if role == "equation":
        prefix = re.search(r"(?:第\s*)?[\[(]\s*$", _fold(left))
        postfix = re.match(r"[A-Za-z]?\s*[])]\s*式(?!样)", _fold(tail))
        if prefix and postfix and not token.prefix:
            token.prefix = left[prefix.start() :]
            token.suffix = tail[: postfix.end()]
        elif (
            (ordinal := re.search(r"第\s*$", left))
            and (post := re.match(r"\s*式", tail))
            and not token.prefix
        ):
            token.prefix = left[ordinal.start() :]
            token.suffix = tail[: post.end()]
        elif left.rstrip().endswith(("（", "(", "[", "【")):
            if not token.prefix:
                token.prefix = "式" + left.rstrip()[-1]
            if ending := re.match(r"[A-Za-z]?\s*[\])]", _fold(tail)):
                token.suffix = tail[: ending.end()]
        elif not token.prefix and (ending := re.match(r"\s*[\])]", _fold(tail))):
            token.suffix = tail[: ending.end()]
    elif role != "counter" and (
        ending := re.match(r"\s*\([A-Za-z\d]{1,3}\)|[A-Za-z](?![A-Za-z0-9])", _fold(tail))
    ):
        token.prefix = token.prefix or LABELS[role]
        token.suffix = tail[: ending.end()]
    if kind not in ("target", "continuation"):
        token.code += f".{a}"
    if b.skipped:
        token.issue = "此段已标记为保留原样。"
    elif tape.broken:
        token.issue = "段内字段不完整，原样保留。"
    elif b.locked and b.role != "equation" and b.table < 0:
        token.issue = "段落包含受保护的结构。"
    return token


def _target(b, tape, chapter, section, table_formula):
    t = _fold(tape.text)
    role = b.role
    cont = False
    sub = ""
    if role in ("figcap", "tabcap"):
        parsed = parse_caption(t, "题注")
        if not parsed or not parsed.match or parsed.role != role:
            return None
        m = parsed.match
        a, z = m.span("id")
        cont = (
            "续" in m["label"]
            or "续" in m["number"]
            or re.match(r"\s*\(?续(?:表)?\)?(?:\s|$)", m["title"]) is not None
        )
        if m["sub"]:
            sub = m["sub"].lower()
        elif q := re.match(r"\s*\(([a-z\d]{1,3})\)", t[z:], re.I):
            sub = q[1].lower()
    elif (role == "equation" or table_formula) and b.kind == "paragraph":
        role = "equation"
        outside = t.replace("\ufffc", " ")
        if not table_formula and b.math_kind not in ("numbered", "display", "text") and not b.assets:
            return None
        if table_formula and not math_no(outside.strip()):
            return None
        m = _EQTEXT.search(outside)
        if not m and b.math_kind == "numbered":
            m = re.fullmatch(r"\s*(?P<num>" + _NUM + r")\s*", outside)
        if not m:
            return None
        a, z = m.span("num")
        sub = (m.groupdict().get("sub") or "").lower()
    else:
        return None
    a, z = _trim(tape.text, a, z)
    target = _token(b, tape, role, chapter, section, a, z, "continuation" if cont else "target")
    target.sub = sub
    safe_caption = (
        role in ("figcap", "tabcap")
        and b.assets
        and not sub
        and b.inline_safe
        and not b.locked
        and tape.plain(a, z)
        and all(
            a.kind in ("math", "symbol") and a.mixed and not a.ask and not a.floating and not a.fixed
            for a in b.assets
        )
    )
    if b.has_ole or (b.assets and not safe_caption):
        target.image_formula = role == "equation" and any(a.kind == "math" for a in b.assets)
        target.issue = (
            "图片公式保留原号，仅当与当前待分配的编号一致时占用该号。"
            if target.image_formula
            else "图像公式、嵌入对象及其编号保留原样。"
        )
    elif b.assets and _SPLIT_NUMBER.match(t, z):
        target.issue = "图形位于编号内部，无法安全分离，请在 Word 中核实。"
    elif b.numbered:
        target.issue = "已有 Word 多级列表编号，避免叠加新编号。"
    elif not tape.plain(a, z):
        seq, style = tape.number_field(a, z)
        if seq is None:
            target.issue = "编号涉及复杂域、锁定域、修订或书签边界，仅可保留。"
        elif cont:
            target.issue = "续题中的动态序列需在 Word 中核对。"
        else:
            target.seq = seq.name
            target.owner = seq.head
            target.seq_value = tape.text[seq.a : seq.z]
            if reset := re.search(r"\\([rs])\s+(\d+)", seq.instruction, re.I):
                target.counter = reset[1].lower() + reset[2]
            target.style = tape.text[style.a : style.z] if style else ""
    elif len(target.old) > 35:
        target.issue = "原编号过长，请在 Word 中核对。"
    if b.assets and not target.issue:
        target.cautious = "题注含行内图片，请确认只改文字编号，保留图形。"
    if role in ("tabcap", "figcap") and sub and m["sub"]:
        target.cautious = "编号后紧跟字母，可能是分项。请确认按组计数并保留字母。"
    if role == "equation" and sub:
        target.cautious = "同号的子公式沿用同一组序号，保留字母后缀。请确认。"
    if b.math_kind == "text":
        target.cautious = "纯文本末尾可能是数学项或编号，请确认。"
    return target


def _unit(t, a, z, role):
    # 图1a 里的 a 也可能表示安培。保留为待确认项，带空格的单位仍跳过。
    if role in ("figcap", "tabcap") and re.match(r"[a-zA-Z](?![a-zA-Z0-9])", t[z : z + 2]):
        return False
    if role == "equation" and t[a - 1 : a] in ("(", "[") and re.match(r"[A-Za-z][])]", t[z : z + 2]):
        return False
    return _UNITS.match(t[z : z + 60])


def _mentioned(t, definition=None, keys=()):
    """仅返回数字区间。只给带标签的引用强证据，连写与裸括号必须人工复核。"""
    occupied = set()
    equations = set()
    for m in _HIT.finditer(t):
        a, z = m.span("num")
        role = _family(m["label"])
        if a in occupied:
            continue
        before = t[max(0, m.start() - 100) : m.start()]
        tail = t[z : z + 64]
        if _CODE.search(before):
            continue
        if (
            _FALSE_PREFIX.search(t[max(0, m.start() - 8) : m.start() + 1])
            or _unit(t, a, z, role)
            or _BAD_SUFFIX.match(tail)
        ):
            continue
        if m["label"] in ("式", "方程") and before.endswith(
            (
                "方",
                "形",
                "格",
                "模",
                "样",
                "公",
                "正",
                "数",
                "算",
                "公理",
                "表",
                "中",
                "等效模",
                "定",
                "样",
                "公文",
            )
        ):
            continue
        if role == "equation" and t[a - 1 : a] not in ("(", "[") and tail[:1] in ("=", "+", "×", "/"):
            continue
        if m["label"][0].isascii() and before[-1:].isalpha() and before[-1:].isascii():
            continue
        if re.fullmatch(_ROMAN, m["num"], re.I) and (
            not m["num"].isupper() or m["num"] in ("V", "I") and tail.startswith(("=", "+", "-", "("))
        ):
            continue
        if re.match(r"(?i)^(?:[a-z]*\d+[a-z]*|[一二三四五六七八九十]+)", m["num"]) and re.match(
            r"(?i)^(?:\.docx?|\.pdf|\.png|\.xlsx?|\.csv|\.svg|[/_\\@#])", tail
        ):
            continue
        reason = ""
        if re.match(rf"^[{_CN}]", m["num"]) and not before.endswith(
            ("如", "见", "照", "据", "由", "阅", "按", "查", "引", "比", "看", "和", "、", "与", "用", "对")
        ):
            reason = "中文数字也可能是句子的一部分，请确认。"
        if re.search(r"[-–—]\d", m["num"]) and re.match(r"\s*(?:幅|张|项)", tail):
            continue
        if re.match(r"\s*(?:[+*=]|[/]\d)", tail):
            reason = "附近有运算符，请确认引用范围。"
        if (
            tail[:1].isascii()
            and tail[:1].isalpha()
            and not (role == "equation" and re.match(r"[a-zA-Z][])]", tail))
        ):
            reason = reason or "编号后紧跟字母，可能属于分项或型号，请确认。"
        if m["num"][0].isascii() and m["num"][0].isalpha() and m["num"][1:2].isdigit():
            reason = reason or "含字母编号，请核对附录或分图。"
        if re.match(r"\s*:\s*\d", tail):
            if re.search(r"(?:本|按|制|绘|地图|比例尺?|比例制)\s*$", before):
                continue
            reason = "后面是数字比例或题名，请核实编号范围。"
        occupied.add(a)
        if role == "equation":
            equations.add(a)
        yield role, a, z, reason
        end = z
        while end < len(t):
            if role in ("figcap", "tabcap") and (
                part := re.match(r"\s*\([A-Za-z]\)|[A-Za-z](?![A-Za-z0-9])", t[end : end + 12])
            ):
                end += part.end()
            if role == "equation" and re.match(r"[A-Za-z][])]", t[end : end + 2]):
                end += 1
            if t[end : end + 1] in (")", "]"):
                end += 1
            pair = _NEXT.match(t, end)
            if not pair:
                break
            if pair["open"] == "[" and "[" not in m[0]:
                # 「见表1，[3]指出…」中的方括号通常是参考文献，不延续表号。
                break
            a, z = pair.span("num")
            # “图1、A04 校准曲线”里的 A04 是题名起始代号。题名内显式的“见图2”另行匹配。
            if (
                definition
                and definition.role in ("figcap", "tabcap")
                and m.start("num") == definition.a
                and pair["sep"] == "、"
                and re.fullmatch(r"[A-Za-z]\d+", pair["num"])
                and t[z : z + 1].isspace()
                and (role, canonical(pair["num"])) not in keys
            ):
                break
            if _unit(t, a, z, role) or _BAD_SUFFIX.match(t[z : z + 60]) or t[z : z + 1] == "=":
                break
            if (
                len(pair["num"]) > 12
                or len(pair["num"]) == 4
                and pair["num"].isdigit()
                and int(pair["num"]) >= 1900
            ):
                break
            if a not in occupied:
                yield role, a, z, "省略了标签的连续引用，请确认。"
                occupied.add(a)
                if role == "equation":
                    equations.add(a)
            end = z
    for m in _POSTFIX.finditer(t):
        a, z = m.span("num")
        if a not in occupied and not _CODE.search(t[max(0, m.start() - 100) : m.start()]):
            occupied.add(a)
            yield "equation", a, z, "后置的「式」也可能表示次序，请确认引用的公式。"
    preceding = -1
    for m in _PAREN.finditer(t):
        a, z = m.span("num")
        if a in occupied:
            preceding = m.end() if a in equations else -1
            continue
        if (m["br"], m["end"]) not in (("(", ")"), ("[", "]")):
            continue
        before = t[max(0, m.start() - 50) : m.start()]
        after = t[m.end() : m.end() + 28].lstrip()
        if _CODE.search(before) or _NOT_MATH.search(before):
            continue
        if re.match(r"^式(?!样|子)", after):
            preceding = m.end()
            yield "equation", a, z, "后置的「式」可能指公式或推导步骤，请核对。"
            continue
        if re.search(r"[A-Za-z_]$", before):
            # A(1) 等紧贴字母的形式常用于数组或函数。带标签的式号和 REF 已单独处理。
            continue
        between = t[preceding : m.start()] if 0 <= preceding <= m.start() < preceding + 16 else None
        derived = between is not None and _DERIVATION.fullmatch(between)
        if m["br"] == "[":
            # 「参见[3]」优先视为文献。明确的数学推导上下文仍可由作者指定。
            if not (
                derived
                or re.search(r"(?:代入|联立|联解|带入)\s*$", before)
                or (between is not None and re.fullmatch(r"\s*(?:和|与|、|至|~|–|—)\s*", between))
            ):
                continue
        if (
            _NEAR.search(before)
            or _PAREN_RANGE.search(before)
            or (before.strip() and _PREDICATE.match(after))
            or derived
        ):
            preceding = m.end()
            yield "equation", a, z, "括号前未写「式」，可能是公式、列表或注释。"


def _linked_span(t, field, target):
    value = t[field.a : field.z]
    for m in _HIT.finditer(value):
        if _family(m["label"]) == target.role:
            return field.a + m.start("num"), field.a + m.end("num")
    if m := re.match(r"^\s*(?:[\[(]\s*)?(?P<num>" + _NUM + r")(?=\s|$|[)\].:、])", value):
        return field.a + m.start("num"), field.a + m.end("num")
    return None


def _refs(b, tape, chapter, section, marks, definition, keys):
    t = _fold(tape.text)
    spans = []
    for f in tape.fields:
        if f.z < 0:
            continue
        key = _FIELD_START.match(f.instruction)
        key = key[1].casefold() if key else ""
        target = marks.get(key)
        if target is None:
            continue
        if f.a == f.z:
            continue
        span = _linked_span(t, f, target)
        if not span:
            continue
        a, z = span
        token = _token(b, tape, target.role, chapter, section, a, z, "word")
        token.pinned = target.code
        token.owner = f
        if f.a == a and re.search(r"[\d一二三四五六七八九十]\s*[-.–—]\s*$", t[max(0, a - 12) : a]):
            token.issue = "域外已有手打章号，不能再叠加章号。请在 Word 复核。"
        elif f.blocked or f.kind != "ref" or not tape.plain(a, z, f):
            token.issue = "交叉引用域被锁定、嵌套或带有特殊开关。"
        if definition and definition.a <= a < definition.z:
            continue
        spans.append((a, z))
        yield token
    for role, a, z, why in _mentioned(t, definition, keys):
        if definition and a < definition.z and z > definition.a:
            continue
        if any(a < right and z > left for left, right in spans):
            continue
        pieces = tape.parts(a, z)
        owners = {u.owner for u in pieces if u.owner}
        if any(
            re.match(r"^\s*(?:PAGEREF|STYLEREF|SEQ|TOC|NOTEREF|PAGE|LISTNUM|DATE)\b", f.instruction, re.I)
            for f in owners
        ):
            continue
        token = _token(b, tape, role, chapter, section, a, z, "manual")
        token.cautious = why
        if b.assets and _SPLIT_NUMBER.match(t, z):
            token.issue = "图形位于编号内部，无法安全分离，请在 Word 中核实。"
        leading = t[max(0, a - 40) : a]
        left = re.sub(rf"{_LABEL}\s*(?:第\s*)?[\[(]?\s*$", "", leading, flags=re.I)
        if hint := _EXPLICIT.search(left):
            token.explicit_chapter = str(_ordinal(hint[1]) or "")
        elif hint := re.search(rf"(?:chapter|chap\.)\s+({_N}|{_ROMAN})[\s,:]*$", left, re.I) or re.match(
            rf"^\s*[])]?\s+(?:in|of|from)\s+(?:chapter|chap\.)\s+({_N}|{_ROMAN})(?=\W|$)", t[z : z + 48], re.I
        ):
            token.explicit_chapter = str(_ordinal(hint[1]) or _roman_chapter(hint[1]) or "")
        if re.match(r"\s*[-–—]\s*(?:\d+|\w+\s*\d+)", t[z : z + 32]) and not why:
            token.cautious = "可能是编号区间，请核对。"
        links = {p.link for p in pieces if p.link}
        if len(links) == 1:
            target = marks.get(next(iter(links)))
            if target and target.role == role:
                token.kind = "word"
                token.pinned = target.code
            else:
                token.issue = "内部链接没有唯一的对应书签。"
        if owners or not tape.plain(a, z):
            token.issue = "域结果、外部链接或特殊文字没有可安全修改的位置。"
        if b.role in ("locked", "code", "toc", "ref") or b.locked and b.table >= 0:
            token.issue = "此处为受保护的段落或单元格。"
        if b.role in ("tabcap", "figcap") and not definition:
            token.issue = "题注编号无法可靠分离。"
        if b.role in ("h1", "h2", "h3", "h4", "h5", "h6", "h7", "h8", "h9", "title"):
            token.cautious = "该处位于标题中，请确认是否引用图表或公式。"
        yield token


def _range_refs(b, tape, t, keys):
    """区分「图2-1」和「图1–3」。缺少完整旧号时，两个端点都必须可核验并分别确认。"""
    if t.kind != "manual" or t.issue or t.pinned or len(t.old) > 48:
        yield t
        return
    original = _fold(t.old)
    splits = []
    # 保留连接符和空格在原来的 run 中。没有可信的拆分方式时仍以整号核对。
    for m in re.finditer(r"\s*[-‐‑–—−﹣]\s*", original):
        a, z = m.span()
        if (t.role, canonical(original[:a])) in keys and (t.role, canonical(original[z:])) in keys:
            splits.append((a, z))
    if not splits:
        yield t
        return
    if (t.role, t.key) in keys or len(splits) > 1:
        t.cautious = "既可能是分章编号，也可能是引用区间。请按完整编号确认，或保留原文。"
        yield t
        return
    a, z = splits[0]
    for part, start, end in (("起点", t.a, t.a + a), ("终点", t.a + z, t.z)):
        token = _token(b, tape, t.role, t.chapter, t.section, start, end, "manual")
        token.cautious = f"可能是引用区间的{part}，请核对。若原意是单个编号，请两处都保留。"
        token.explicit_chapter = t.explicit_chapter
        yield token


def catalog(analysis, *, edit=False):
    """只在显式预览或已确认时运行。预览返回的记录不保留 XML 树。"""
    data = Catalog()
    current = ""
    section = 0
    marks = {}
    seen = set()
    duplicates = set()
    partial = {}
    linked = set()
    records = []
    eq_tables = {b.id for b in analysis.blocks if b.kind == "table" and b.role == "equation"}
    last_sub = {}
    for b, p in zip(analysis.blocks, analysis.nodes):
        if b.kind != "paragraph":
            if b.kind == "group" and b.role != "toc":
                data.ignored += 1
            continue
        if b.role in ("h1", "appendix") and b.table < 0:
            section += 1
            current = _chapter(b)
            data.chapters[section] = (current, b.display[:76])
        if b.role in ("toc", "blank", "code", "ref", "reference"):
            continue
        table_eq = b.table in eq_tables
        if not (b.fields or b.cross_reference or b.role in TYPES or table_eq or _POSSIBLE.search(b.text)):
            continue
        tape = Tape(p)
        target = _target(b, tape, current, section, table_eq)
        if target:
            if table_eq and analysis.blocks[b.table].skipped:
                target.issue = "整张公式表已标记为保留。"
            if target.sub:
                key = (section, target.key)
                previous = last_sub.get(target.role)
                if previous and previous[0] == key and target.sub not in previous[2]:
                    target.parent = previous[1]
                    previous[2].add(target.sub)
                else:
                    last_sub[target.role] = (key, target.code, {target.sub})
            else:
                last_sub.pop(target.role, None)
            data.targets.append(target)
        elif b.role in ("figcap", "tabcap"):
            data.ignored += 1
        for name, a, z in tape.marks:
            if name in seen:
                duplicates.add(name)
            seen.add(name)
            if target and a <= target.a and target.z <= z:
                marks[name] = target
            elif target and a < target.z and z > target.a:
                partial[name] = target
        for f in tape.fields:
            if m := _FIELD_START.match(f.instruction):
                linked.add(m[1].casefold())
        records.append((b, tape, current, section, target))
    if any(t.seq for t in data.targets):
        positions, data.sequences = sequence_slots(analysis.nodes[0].getroottree().getroot())
        names = {t.seq for t in data.targets if t.seq}
        # 共用计数器的段落可能在编号范围之外。只有用户看过原句并明确同意，
        # 才允许给安全的独立 SEQ 写入自身当前值作为计数起点。
        for b, tape, current, section, target in records:
            if target or b.skipped or b.locked or b.table >= 0 or b.role not in ("body", "other"):
                continue
            for f in tape.fields:
                if (
                    f.kind != "seq"
                    or f.name not in names
                    or f.blocked
                    or f.head not in positions
                    or tape.direct_child(f) is None
                    or not tape.plain(f.a, f.z, f)
                ):
                    continue
                value = tape.text[f.a : f.z]
                if not re.fullmatch(r"[1-9]\d{0,5}", value) or re.search(r"\\s\s+\d+", f.instruction, re.I):
                    continue
                extra = _token(b, tape, "counter", current, section, f.a, f.z, "counter")
                extra.seq = f.name
                extra.seq_value = value
                extra.seq_position = positions[f.head]
                if re.search(r"\\r\s+\d+", f.instruction, re.I):
                    extra.counter = "r" + value
                data.extras[f.name, extra.seq_position] = extra
                if edit:
                    data.tapes[b.id] = tape
        for t in data.targets:
            if t.seq:
                t.seq_position = positions.get(t.owner, 0)
                t.owner = None
                if not t.seq_position:
                    t.issue = "序号域计数顺序不明，请在 Word 核对。"
    for key in duplicates:
        marks.pop(key, None)
    for key in linked.intersection(partial):
        partial[key].issue = "交叉引用只覆盖了编号的一部分，请在 Word 核对。"
    keys = {(t.role, t.key) for t in data.targets if t.kind == "target"}
    for b, tape, current, section, target in records:
        refs = [
            part
            for t in _refs(b, tape, current, section, marks, target, keys)
            for part in _range_refs(b, tape, t, keys)
        ]
        # 章节线索可能在节选之外，核对整段。正文以外的引用只逐条确认。
        if (
            refs
            and current.isdecimal()
            and b.role == "body"
            and b.table < 0
            and not (b.locked or b.skipped or b.numbered or b.assets or b.has_ole)
            and not _CROSS_CHAPTER.search(b.text)
        ):
            data.local_blocks.add(b.id)
        if edit and (target or refs):
            data.tapes[b.id] = tape
        for r in refs:
            if not edit:
                r.owner = None
            data.refs.append(r)
    data.finalize()
    return data


def preview_catalog(source, result, progress=None):
    """从同一个只读副本读编号，使用用户已确认的语义类别。"""
    from .analysis import analyze
    from .docxio import read_package, digest

    if source.before_key and digest(source.snapshot) != source.before_key:
        raise DocumentError("原稿快照已变化，请重新打开。")
    if progress:
        progress(12, "读取题注与书签")
    pkg = read_package(source.snapshot)
    cache = source.plan
    a = cache.for_numbering(pkg, source.before_key, result.blocks) if cache else None
    if a is None:
        a = analyze(pkg)
        if len(a.blocks) != len(result.blocks) or any(
            x.id != y.id or x.kind != y.kind or x.text != y.text for x, y in zip(a.blocks, result.blocks)
        ):
            raise DocumentError("当前预览与文档结构不匹配，请刷新排版。")
        a.blocks = result.blocks
    if progress:
        progress(53, "匹配手打编号与交叉引用")
    return catalog(a)


def settings(mode="chapter", join="-", roles=TYPES, start=0, answers=None, stamp=""):
    if (
        mode not in ("chapter", "continuous")
        or join not in ("-", ".")
        or not isinstance(roles, (list, tuple))
        or not roles
        or any(x not in TYPES for x in roles)
        or type(start) != int
        or not 0 <= start <= 9999
        or not isinstance(stamp, str)
        or not re.fullmatch(r"(?:[0-9a-f]{64})?", stamp)
    ):
        raise ValueError("编号设置无效。")
    if answers is None:
        answers = {}
    if not isinstance(answers, dict) or any(
        not isinstance(k, str)
        or not re.fullmatch(r"[trq]\d{1,8}(?:[.]\d{1,9})?", k)
        or not isinstance(v, str)
        or not re.fullmatch(r"keep|apply|t\d{1,8}", v)
        for k, v in answers.items()
    ):
        raise ValueError("编号核对记录无效。")
    return dict(
        mode=mode,
        join=join,
        roles=[x for x in TYPES if x in roles],
        start=start,
        answers=dict(answers),
        stamp=stamp,
    )


@dataclass(slots=True)
class Row:
    token: Token
    new: str
    why: str
    target: str = ""
    pending: bool = False
    kept: bool = False
    reset: bool = False
    options: tuple = ()
    suggestion: str = ""

    @property
    def changed(self):
        return (
            not self.pending
            and not self.kept
            and (self.new != self.token.old or self.token.kind == "counter" and self.reset)
        )

    @property
    def after(self):
        if self.token.kind == "counter":
            return "保持 " + self.token.old
        t = self.token
        return t.render(self.new)


@dataclass
class Plan:
    rows: list
    options: dict
    targets: dict
    ignored: int = 0

    @property
    def pending(self):
        return [r for r in self.rows if r.pending]

    @property
    def changed(self):
        return [r for r in self.rows if r.changed]

    def stats(self):
        counts = Counter(r.token.kind for r in self.rows if r.changed)
        return dict(
            renumbered=counts["target"] + counts["continuation"],
            manual_refs=counts["manual"],
            word_refs=counts["word"],
            numbers_kept=sum(r.kept for r in self.rows),
            seq_preserved=counts["counter"],
            numbers_ignored=self.ignored,
        )


class StaleNumbering(ValueError):
    pass


def _guard_sequences(data, rows, answers):
    """不同用途的 SEQ 可共用一个 Word 计数器，必要时阻止连带改号。"""
    if not data.sequences:
        return []
    chosen = {(r.token.seq, r.token.seq_position): r for r in rows if r.token.seq and not r.kept}
    actions = []
    held = {}
    for (name, position), r in chosen.items():
        t = r.token
        if position >= data.sequences.get(name, 0) or (name, position + 1) in chosen:
            continue
        if int(re.split(r"[.\-]", r.new)[-1]) == int(t.seq_value):
            continue
        other = data.extras.get((name, position + 1))
        if other and other.counter:
            continue
        code = "q" + str(t.block)
        decision = answers.get(code)
        if other:
            item = replace(other, code=code, role=t.role)
            why = f"这里和第 {t.block + 1} 项共用 Word 序列。为防刷新时变号，可以将此处 SEQ 计数起点设为当前值 {item.old}。原文不变。"
            action = Row(item, item.old, why, pending=decision != "apply", reset=True)
        else:
            # 受保护段落、未选中的题注和非标准开关不允许被重写。
            item = replace(t, kind="counter", code=code, issue="同组序号需要保护。")
            why = "后面有未选中或受保护的同序列域。改号会影响它，请保留整组原编号，在 Word 中分开序列。"
            action = Row(item, item.old, why, pending=True, kept=True)
        if decision == "keep":
            held[name] = code
        actions.append(action)
    if held:
        for r in rows:
            if r.token.seq in held:
                r.new = r.token.old
                r.kept = True
                r.pending = r.reset = False
                r.why = "已保留同一 Word 序列内的原编号。"
        actions = [a for a in actions if a.token.seq not in held or held[a.token.seq] == a.token.code]
        for a in actions:
            if a.token.seq in held:
                a.kept = True
                a.pending = a.reset = False
                a.why = "已整组保留。恢复自动判断可重新选择。"
    return actions


def make_plan(data, options=None):
    opts = settings(**(options or {}))
    if opts["stamp"] and opts["stamp"] != data.stamp:
        raise StaleNumbering("章节、题注或引用位置已改变，请重新预览编号。")
    opts["stamp"] = data.stamp
    roles = opts["roles"]
    answers = opts["answers"]
    start = opts["start"]
    by_chapter = opts["mode"] == "chapter"
    by_key = defaultdict(list)
    families = defaultdict(list)
    counters = Counter()
    targets = {}
    rows = []
    seq_last = {}
    for t in data.targets:
        if t.role not in roles or t.kind == "continuation":
            continue
        if t.parent and t.parent in targets:
            parent = targets[t.parent]
            v = Row(
                t,
                parent.new,
                "同一组沿用首项编号。",
                target=t.parent,
                pending=parent.pending,
                kept=parent.kept,
            )
            if t.issue or t.seq:
                v = Row(
                    t,
                    t.old,
                    t.issue or "含域的分项请在 Word 核对。",
                    pending=answers.get(t.code) != "keep",
                    kept=True,
                )
            elif parent.pending:
                v.why = "请先确认同组首项。"
            elif parent.kept:
                v.why = "同组首项已保留。"
            targets[t.code] = v
            rows.append(v)
            continue
        n = str(start + max(0, t.section - 1)) if start else t.chapter
        group = n if by_chapter else ""
        pos = counters[t.role, group] + 1
        prefix = (n + opts["join"]) if by_chapter and n else ""
        new = prefix + str(pos)
        # 受保护的图片公式可有独立底稿号。仅当它恰好占用当前序号时才向后计数。
        # 仍将它纳入引用匹配和重号冲突检查，避免无声覆盖原号。
        if not t.image_formula or canonical(new) == t.key:
            counters[t.role, group] = pos
        issue = t.issue
        note = t.cautious
        if not issue and by_chapter and not n:
            issue = "没有可靠的章号。可设置首章号、改为全文连续，或保留此项。"
        if t.style and t.style != group:
            issue = "编号中含自动章节域，不能用当前章号或连续编号覆盖。"
        if t.seq and t.sub:
            issue = "分图使用了自动序号域，请在 Word 内核对。"
        by_key[t.role, t.key].append(t.code)
        families[t.role].append(t.code)
        if issue or answers.get(t.code) == "keep":
            row = Row(
                t,
                t.old,
                issue or "已选择保留原编号。",
                kept=True,
                pending=bool(issue and answers.get(t.code) != "keep"),
            )
            if t.seq:
                seq_last[t.seq] = None
        else:
            reason = note or ("按章重新计数。" if by_chapter else "按全文出现顺序计数。")
            if t.seq:
                reason += " 保留 SEQ 域。"
            reset = bool(t.seq and seq_last.get(t.seq, (0, 0)) != (pos - 1, t.seq_position - 1))
            if t.seq:
                seq_last[t.seq] = (pos, t.seq_position)
            row = Row(t, new, reason, reset=reset, pending=bool(note and answers.get(t.code) != "apply"))
        targets[t.code] = row
        rows.append(row)

    guards = _guard_sequences(data, rows, answers)
    # 不让手动保留的旧编号与新编号静默重号。保留项不占用二次编号。
    used = defaultdict(list)
    for r in rows:
        if not r.token.parent:
            used[r.token.role, canonical(r.new)].append(r)
    for group in used.values():
        if len(group) > 1 and any(r.changed for r in group):
            for r in group:
                if r.changed:
                    r.why = "与保留的编号冲突。请调整编号方式、取消保留或排除这一类。"
                    r.pending = True

    all_candidates = {k: tuple(v) for k, v in families.items()}
    family_members = {k: frozenset(v) for k, v in families.items()} if answers else {}
    # 出现重号时只提供可逐句勾选的本章建议。章内也重号、标题、区间、分项和受保护的内容不参与。
    local = {}
    chapter_counts = Counter(n for n, _ in data.chapters.values())
    for (role, old), codes in by_key.items():
        if len(codes) < 2:
            continue
        for code in codes:
            subject = targets[code]
            c = subject.token
            key = (role, old, c.section)
            if key in local or subject.pending or subject.kept or c.sub or c.cautious or not c.section:
                local[key] = ""
            else:
                local[key] = code
    for t in data.targets + data.refs:
        if t.role not in roles or t.kind == "target":
            continue
        old = t.key
        ids = by_key.get((t.role, old), [])
        recommended = ids
        if t.kind == "continuation":
            earlier = [
                i for i in ids if targets[i].token.block < t.block and targets[i].token.section == t.section
            ]
            if earlier:
                recommended = earlier
        if t.explicit_chapter:
            recommended = [i for i in ids if targets[i].token.chapter == t.explicit_chapter]
        if t.pinned and t.pinned in targets:
            recommended = [t.pinned]
        choice = answers.get(t.code)
        possible = all_candidates.get(t.role, ())
        issue = t.issue
        if t.kind == "word" and not t.pinned:
            issue = issue or "原交叉引用无法定位。"
        if t.kind == "word" and t.pinned:
            possible = (t.pinned,)
            if not issue:
                choice = None
                recommended = [t.pinned]
        if t.kind == "continuation":
            possible = tuple(i for i in possible if targets[i].token.block < t.block)
            recommended = [i for i in recommended if i in possible]
        selected = next(iter(recommended), None) if len(recommended) == 1 else None
        explicit = bool(
            choice
            and choice in targets
            and choice in (family_members[t.role] if t.kind == "manual" else possible)
        )
        if explicit:
            selected = choice
        note = "" if t.kind == "word" and t.pinned else t.cautious
        if not recommended:
            note = (
                "指定章节中没有匹配的旧号，请确认。"
                if t.explicit_chapter
                else "找不到相同旧号。请指定目标或保留原文。"
            )
        elif len(recommended) > 1:
            note = "有多个同号目标，请按原句选择。"
        if (
            t.kind == "manual"
            and selected
            and not explicit
            and t.role in ("figcap", "tabcap")
            and t.prefix.startswith("附") != targets[selected].token.prefix.startswith("附")
        ):
            note = "附图或附表与正文标签不一致，请核对引用对象。"
        if t.kind == "continuation" and selected and targets[selected].token.section != t.section:
            note = "跨章的续表或续图，请确认原题位置。"
        if issue or choice == "keep":
            v = Row(
                t,
                t.old,
                issue or "已选择保留原文。",
                pending=bool(issue and choice != "keep"),
                kept=True,
                options=() if issue else possible,
            )
        elif (note and not explicit) or not selected:
            v = Row(t, t.old, note or "请选择对应的题注。", pending=True, options=possible)
        else:
            subject = targets[selected]
            desc = {
                "word": "按 Word 书签定位。",
                "manual": "原文指明章节，已匹配该章旧号。" if t.explicit_chapter else "同类旧号唯一。",
                "continuation": "续题沿用原编号。",
            }[t.kind]
            v = Row(
                t,
                subject.new,
                "已指定目标。" if explicit else desc,
                target=selected,
                options=possible,
                kept=subject.kept and subject.new == t.old,
            )
        if (
            v.pending
            and t.kind == "manual"
            and len(ids) > 1
            and not (
                t.cautious
                or t.issue
                or t.pinned
                or t.explicit_chapter
                or (t.suffix and (t.role != "equation" or t.suffix[:1].isalpha()))
            )
            and t.block in data.local_blocks
            and chapter_counts[t.chapter] == 1
            and (suggested := local.get((t.role, old, t.section)))
            and t.prefix.startswith("附") == targets[suggested].token.prefix.startswith("附")
        ):
            v.suggestion = suggested
        if t.kind == "continuation":
            targets[t.code] = v
        rows.append(v)
    rows.extend(guards)
    rows.sort(key=lambda r: (r.token.block, r.token.a))
    return Plan(rows, opts, targets, data.ignored)


_TEXT_PREFIX = re.compile(rf"(?:{_LABEL})\s*+(?:第\s*+)?(?:[\[(]\s*+)?$", re.I)


def _changed_ranges(text, rows):
    """记录去掉空白和标点后的编号位置，不缓存第二份原文或 PDF 内容。"""

    def count(s):
        return sum(c.isalnum() for c in unicodedata.normalize("NFKC", s).lower())

    offset = old = new = 0
    spans = []
    for row in rows:
        if not row.changed:
            continue
        t = row.token
        gap = text[offset : t.a]
        width = count(gap)
        old += width
        new += width
        label = _TEXT_PREFIX.search(_fold(gap[-32:]))
        include = count(label[0]) if label else 0
        start = (old - include, new - include)
        old += count(t.old)
        new += count(row.new)
        spans.append((start[0], old, start[1], new))
        offset = t.z
    return tuple(spans)


def _track_caption_ref(journal, data, plan, row, notes):
    """仅跟踪本次确实一起改号、且原显示完整等于书签的图表 REF。"""
    t = row.token
    f = t.owner
    if not f or t.role not in ("figcap", "tabcap") or t.z != f.z or t.pinned != row.target:
        return
    target = plan.targets[row.target]
    if not target.changed or target.token.old != t.old:
        return
    source = data.tapes[t.block]
    dest = data.tapes[target.token.block]
    label = LABELS[t.role]
    original = source.text[f.a : f.z]
    if (
        source.text[f.a : f.a + 1] != label
        or t.a <= f.a
        or not source.plain(f.a + 1, t.a, f)
        or source.text[f.a + 1 : t.a].strip()
        or not any(
            name == f.name and z == target.token.z and dest.text[a:z] == original for name, a, z in dest.marks
        )
    ):
        return
    links, _ = journal.caption_refs.setdefault(t.block, ({}, notes))
    links[f.head] = (target.token.block, label, row.new, len(notes), t.label)


def sync_caption_refs(analysis, journal, edits):
    """以实际排好的书签为准。只改已批准的 REF 结果内标签和新号间的空白。"""
    bookmarks = {}
    count = 0
    for idx, (links, notes) in journal.caption_refs.items():
        b = analysis.blocks[idx]
        if (
            b.locked
            or b.skipped
            or not any(analysis.blocks[dest].caption_text for dest, *_ in links.values())
        ):
            continue
        tape = Tape(analysis.nodes[idx])
        after = tape.text
        for f in reversed(tape.fields):
            if f.head not in links or f.blocked or f.kind != "ref":
                continue
            dest, label, number, slot, before = links[f.head]
            if not analysis.blocks[dest].caption_text:
                continue
            if dest not in bookmarks:
                cap = Tape(analysis.nodes[dest])
                bookmarks[dest] = {name: cap.text[a:z] for name, a, z in cap.marks} if not cap.broken else {}
            actual = bookmarks[dest].get(f.name, "")
            old = tape.text[f.a : f.z]
            if old == actual or not all(
                v.startswith(label) and v.endswith(number) and not v[1 : -len(number)].strip()
                for v in (actual, old)
            ):
                continue
            start, end = f.a + 1, f.z - len(number)
            parts = tape.parts(f.a, f.z)
            if (
                not tape.plain(start, end, f)
                or not all(p.safe and not p.link and p.owner is f for p in parts)
                or any(c not in " 　" for c in actual[1 : -len(number)])
            ):
                continue
            # 增加空格时留在标签所在的文本节点内，保留各 run 和字段的边界。
            gap = actual[1 : -len(number)]
            for i, piece in enumerate(tape.parts(start, end) if start != end else parts[:1]):
                edits.replace_gap(
                    piece.node,
                    max(0, start - piece.a),
                    min(end, piece.z) - piece.a,
                    gap if not i else "",
                )
            after = after[: f.a] + actual + after[f.z :]
            notes[slot] = before + " → " + actual
            count += 1
        if after != tape.text:
            b.number_note = "  ·  ".join(reversed(notes))
            b.number_text = after.replace("\ufffc", inline_marker(b) if b.formula or b.assets else "").strip()
    if count:
        analysis.stats["ref_gaps"] = count
        analysis.notices.append(f"已按图表题注书签同步 {count} 处 Word 交叉引用的标签间隔。")


def execute(analysis, config):
    """按原始范围逆序改写。从不使用全局字符串替换，也不信任来自偏好文件的替换文字。"""
    data = catalog(analysis, edit=True)
    plan = make_plan(data, config)
    if plan.pending:
        raise DocumentError(f"仍有 {len(plan.pending)} 处编号需要确认。未更改原稿。")
    journal = NumberEdits()
    count = plan.stats()
    grouped = defaultdict(list)
    seqs = {r.token.seq for r in plan.changed if r.token.seq}
    for r in plan.rows:
        if r.token.seq and r.token.kind != "counter" and not r.kept:
            n = re.split(r"[.\-]", r.new)[-1]
            if (
                (r.reset and r.token.counter != "r" + n)
                or (r.token.counter.startswith("r") and r.token.counter != "r" + n)
                or (r.token.counter.startswith("s") and plan.options["mode"] == "continuous")
            ):
                seqs.add(r.token.seq)
    for row in plan.rows:
        if row.changed or (not row.kept and row.token.seq in seqs):
            grouped[row.token.block].append(row)
    for idx, items in grouped.items():
        tape = data.tapes[idx]
        b = analysis.blocks[idx]
        after = tape.text
        notes = []
        changes = []
        edge = len(after)
        for row in reversed(items):
            t = row.token
            if t.z > edge or t.a >= t.z or tape.text[t.a : t.z] != t.old:
                raise DocumentError("两处编号区间重叠，请先核对原稿。")
            edge = t.a
            if t.kind == "counter":
                journal.number(tape, t.a, t.z, t.old, True)
                key = "保护独立序号"
            elif t.kind in ("target", "continuation"):
                journal.number(tape, t.a, t.z, row.new, row.reset)
                key = "重新编号"
            else:
                journal.replace(tape, t.a, t.z, row.new, t.owner)
                key = "交叉引用" if t.kind == "word" else "手打引用"
            after = after[: t.a] + row.new + after[t.z :]
            if row.changed:
                if t.kind == "word":
                    _track_caption_ref(journal, data, plan, row, notes)
                notes.append("保持独立序号 " + t.old if t.kind == "counter" else t.label + " → " + row.after)
                if key not in changes:
                    changes.append(key)
        marker = inline_marker(b) if b.formula or b.assets else ""
        if marker:
            b.number_source = tape.text.replace("\ufffc", marker).strip()
        b.number_text = after.replace("\ufffc", marker).strip()
        b.number_note = "  ·  ".join(reversed(notes)) or "同步 SEQ 计数"
        b.number_changes = tuple(changes) or ("同步序号域",)
        b.number_ranges = _changed_ranges(tape.text, items)
    return journal, count
