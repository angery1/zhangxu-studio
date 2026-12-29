"""图表题注的结构分析。保留原文偏移，后续仅排版明确的间隔和连接符。"""

from __future__ import annotations

from dataclasses import dataclass
import re

# 全角字符等长转换，不能对完整原稿做 NFKC 后把偏移直接用于原 XML。
_TRANSLATE = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
_TRANSLATE.update({ord("　"): " ", ord("【"): "[", ord("】"): "]", ord("圖"): "图"})
_DIGITS = r"[0-9]{1,6}"
_CN = r"[一二三四五六七八九十百零〇两]{1,8}"
_JOIN = r"[-.·–—‐‑−﹣]"
_ID = (
    rf"(?:[A-Z]\s*{_JOIN}?\s*)?(?:{_DIGITS}|{_CN})(?:\s*{_JOIN}\s*(?:{_DIGITS}|{_CN})){{0,5}}"
    r"|[IVXLCDM]{1,10}(?![A-Za-z])|[Ⅰ-Ⅻⅰ-ⅻ]{1,3}"
)
_PATTERN = re.compile(
    r"^\s*(?P<label>(?:附|续)?图表|(?:附|续)?[图表]|fig(?:ure)?\.?|tab(?:le)?\.?)"
    rf"(?P<gap>\s*)(?P<number>(?P<op>[\[(])?\s*(?P<id>{_ID})(?(op)\s*[\])])"
    r"(?:(?P<sub>[a-z](?=\s|$|[,.:、，。；及和与或所中给表显]))|\s*\([a-zA-Z\d]{1,3}\))?(?:\s*\(续(?:表)?\))?)"
    r"(?P<punct>[.:、]?)(?P<space>\s*)(?P<title>.*)$",
    re.I | re.S,
)
_FIELD = re.compile(r'\bSEQ\s+"?(图表|附图|附表|图|表|fig(?:ure)?|tab(?:le)?)(?=章|["\\\s.]|$)', re.I)
_STYLE = re.compile(r"题注|图注|表注|图题|表题|图片标题|表格标题|caption|figure title|table title", re.I)
_REFERENCE = re.compile(
    r"^(?:[，,。;；!?！？]|[~～至到–—-]\s*(?:[图表]?\s*)?\d|[、和与及或]\s*(?:[图表]|\d)|"
    r"中(?:的|可|为|所|有|给|显|列|各|每|所有|标|采|示|画|黑|红|蓝|包含|统计了|采用|，|,|[a-zA-Z\d])|中$|为(?!例)|"
    r"是|可见|可以看|给出|展示了?|显[示出]|所(?:示|列|给|描|展|反)|列出|说明了|描述了|反映|表明|表示|"
    r"对比了|的|分别|记录了|从|见[图表]|绘制了|可知|呈现|对应于|汇总了|见下|可得|"
    r"(?:结果|数据|内容|曲线)(?:表明|显示|说明|可以|可知|可见|给出)|"
    r"(?:shows?|presents?|illustrates?|gives?|demonstrates?|displays?|depicts?|lists?|compares?|is|are|"
    r"summarizes?|indicates?|provides?|contains?|describes?|and|through|to)\b)",
    re.I,
)
_NUMBER_SEP = re.compile(
    rf"(?<=[A-Z0-9一二三四五六七八九十百零〇两])\s*{_JOIN}\s*(?=[0-9一二三四五六七八九十百零〇两])", re.I
)

GAPS = {"keep": "沿用原稿", "none": "无空格", "one": "半角一格", "two": "半角两格", "wide": "全角一格"}
SPACE = {"none": "", "one": " ", "two": "  ", "wide": "　"}
JOINS = {"keep": "沿用原稿", "-": "短横线  1-2", ".": "圆点  1.2", "—": "长横线  1—2"}


@dataclass(frozen=True, slots=True)
class Caption:
    role: str
    reason: str
    match: re.Match | None = None
    question: str = ""


def _role(label):
    return "tabcap" if re.match(r"^(?:附|续)?表|tab", label, re.I) else "figcap"


def parse_caption(text, style="", seq="", nearby=False, *, reference=False):
    """只有已经具备标签 / 样式 / SEQ 证据的段落才会成为题注候选。"""
    field = _FIELD.search(seq) if seq else None
    styled = bool(_STYLE.search(style))
    if not (field or styled or text.lstrip()[:1] in "图圖表附续fFtTＦｆＴｔ"):
        return None
    if reference and not field:
        return None
    raw = text.translate(_TRANSLATE)
    match = _PATTERN.match(raw)
    if match and match["op"]:
        if not raw[match.end("id") :].lstrip().startswith(")" if match["op"] == "(" else "]"):
            match = None
    if match:
        role = _role(match["label"])
        tail = match["title"].strip()
        # “图1中继节点布局”“图1 中心频率”都是名词词组。“图1中的…”属于引用。
        if not field and not styled:
            if match["sub"] and re.match(r"^(?:及|和|与|或|、|,)(?:[图表]|[a-z]\b)", tail, re.I):
                return None
            if _REFERENCE.match(tail) or (match["punct"] == "、" and re.match(r"(?:[图表]|\d)", tail)):
                return None
            if re.search(r"(?:所示|可知|可见|见下表|见下图)[。.]?$", tail) or len(tail) > 150:
                return None
            if not nearby and (len(tail) > 88 or re.search(r"[。；！?]|[.]\s*$", tail)):
                return None
            if not match["gap"] and not match["space"] and not match["punct"] and re.match("[a-zA-Z]", tail):
                if match["label"][0].isascii() or match["id"][0] in "IVXLCDM":
                    return None
        name = (
            ("表题" if role == "tabcap" else "图题")
            + "编号 "
            + text[match.start("label") : match.end("number")].strip()
        )
        why = "Word SEQ 域 · " if field else "题注样式 · " if styled else ""
        ask = ""
        if field and _role(field[1]) != role:
            ask = "序号域与文字标签不一致，请确认是图题还是表题。"
        elif not (field or styled) and re.search(r"[。；！？!;?]$", tail):
            ask = "这段紧邻图表，但句尾像正文。请确认题注或正文。"
        return Caption(role, why + name, match, ask)
    if field:
        return Caption(_role(field[1]), "Word SEQ 题注域")
    if styled and (text or seq):
        if re.match(r"^(?:附|续)?表|^tab", raw.lstrip(), re.I) or re.search(
            "表注|表题|表格标题|table", style, re.I
        ):
            return Caption("tabcap", "表格题注样式")
        if re.match(r"^(?:附|续)?图|^fig", raw.lstrip(), re.I) or re.search(
            "图注|图题|图片标题|figure", style, re.I
        ):
            return Caption("figcap", "图片题注样式")
        if nearby in ("tabcap", "figcap"):
            return Caption(nearby, "题注样式和相邻对象")
        return Caption("figcap", "无明确图表标签的题注样式", question="请确认这段是图题、表题还是正文。")
    return None


def caption(text, style="", seq="", nearby=False):
    found = parse_caption(text, style, seq, nearby)
    return found.role if found else ""


def edits_for(text, role, opts):
    """只生成原始字面编号的局部调整。编号数字、题名、标点、前后留白不参与。"""
    hit = parse_caption(text, "题注")
    if not hit or hit.role != role or not hit.match:
        return []
    m = hit.match
    edits = []
    for part, option in (("gap", "label_gap"), ("space", "title_gap")):
        mode = getattr(opts, role + "_" + option)
        if mode == "keep" or (part == "space" and not m["title"].strip()):
            continue
        # 英文标签与题名至少留一个空格，避免 Figure1Title。
        gap = SPACE[mode]
        if not gap and m["label"][0].isascii():
            gap = " "
        if text[slice(*m.span(part))] != gap:
            edits.append((*m.span(part), gap))
    join = getattr(opts, role + "_join")
    if join != "keep":
        for token in _NUMBER_SEP.finditer(m["id"]):
            a, z = m.start("id") + token.start(), m.start("id") + token.end()
            if text[a:z] != join:
                edits.append((a, z, join))
    return sorted(edits, reverse=True)


def example(role, opts):
    label, title = ("表", "各频段测量结果") if role == "tabcap" else ("图", "接收端结构")
    join = getattr(opts, role + "_join")
    a = SPACE.get(getattr(opts, role + "_label_gap"), " ")
    b = SPACE.get(getattr(opts, role + "_title_gap"), " ")
    return f"{label}{a}2{'-' if join == 'keep' else join}1{b}{title}"
