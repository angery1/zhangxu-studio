"""原生数学段落、编号与行内文字的边界。文档图片的判断留给 media。"""

from __future__ import annotations

import re
import unicodedata
from .docxio import M, W

_NUM = r"(?:[A-Za-z一二三四五六七八九十\d]{1,8}\s*[.·－\-–—−]\s*){0,5}\d{1,6}[a-zA-Z]?"
EQ_NO = re.compile(
    rf"^(?:(?:式|公式|Eq(?:uation)?\.?)\s*)?(?:[（(]\s*{_NUM}\s*[）)]|[\[【]\s*{_NUM}\s*[\]】])$", re.I
)
SEQ_MATH = re.compile(r'\bSEQ\s+"?(?:公式|式|方程|Equation|Eq|MTEquation)(?=章|[\s"\\.]|$)', re.I)
EQ_FIELD = re.compile(r"^\s*EQ\s+\\[a-z]", re.I)
EQ_STYLE = re.compile(
    r"^(?:equation|math display|display math|公式|数学公式|独立公式|公式正文|公式段落)\s*\d*$", re.I
)
_LETTERS = r"A-Za-zΑ-Ωα-ω"
_OPS = r"+*/^√∑∏∫×÷±−·∞≤≥≠≈∈∇∂∥"
_EXPR = re.compile(
    rf"^(?=.{{3,144}}$)(?=.*[{_LETTERS}])(?=.*(?:=|≈|≤|≥|≡|≠|∝))"
    rf"[{_LETTERS}0-9\s{_OPS},:_.=<>≡∝|(){{}}\[\]′'!-]+$"
)
_SUFFIX = re.compile(r"\s+([（(【\[].{1,28}?[)）】\]])\s*$")


def math_no(text):
    return bool(EQ_NO.fullmatch(text.strip()))


def expression(text):
    """纯文本候选只提请确认，不猜测中文说明、URL、单位参数表或程序语句。"""
    t = unicodedata.normalize("NFKC", text).strip()
    if not 3 <= len(t) <= 178 or "://" in t or "==" in t:
        return False
    tail = _SUFFIX.search(t)
    if tail and math_no(tail[1]):
        t = t[: tail.start()].strip()
    if not _EXPR.fullmatch(t):
        return False
    parts = re.split("[=≈≤≥≡≠∝]", t, maxsplit=1)
    if not all(x.strip() for x in parts) or re.search(r"[a-zA-Z]{5,}", t):
        return False
    # “f = 1.1 GHz”“n = 3”也可能是参数清单，单独的等号不是充分条件。
    return bool(re.search(rf"[{_OPS}]|[-]\s*[{_LETTERS}\d]|\w\s*[(]|[A-Za-zΑ-Ωα-ω]{{2,}}\d", t))


def display_kind(text, fields, display):
    """数学标记外只剩编号或句末符号时才视为独立段。"""
    tail = text.strip()
    if math_no(tail) or (SEQ_MATH.search(fields) and re.fullmatch(_NUM, tail)):
        return "numbered"
    if not tail or re.fullmatch(r"[.,;，。；:：、…!?！？\s]*", tail):
        return "display"
    if display and re.fullmatch(_NUM, tail):
        return "numbered"
    return "inline"


def field_outside(p):
    """区分正文中的 EQ 域和占整段的老式公式。忽略简单域及嵌套域的结果。"""
    depth = 0
    outside = []
    for child in p:
        if child.tag == W + "fldSimple":
            continue
        for item in child.iter(W + "fldChar", W + "t"):
            if item.tag == W + "fldChar":
                kind = item.get(W + "fldCharType")
                if kind == "begin":
                    depth += 1
                elif kind == "end":
                    depth = max(depth - 1, 0)
            elif not depth and item.text:
                outside.append(item.text)
    return "".join(outside)


def math_table(rows, cells, pictures=0):
    """排除含一列序号、少量行内变量的普通数据表。"""
    if not rows or any(len(row) > 3 for row in cells):
        return False
    has_math = has_number = False
    for row in cells:
        row_math = False
        row_number = False
        for cell in row:
            content = "".join(t.text or "" for t in cell.iter(W + "t")).strip()
            math = cell.find(".//" + M + "oMath") is not None or any(
                re.search("Equation|MathType|DSMT", o.get("ProgID", ""), re.I)
                for o in cell.iter()
                if o.get("ProgID")
            )
            if content and math_no(content):
                row_number = True
            elif (
                content
                and not (math and display_kind(content, "", False) != "inline")
                and not expression(content)
            ):
                return False
            if math or (content and expression(content)):
                row_math = True
        if not (row_math or row_number):
            return False
        has_math |= row_math
        has_number |= row_number
    return has_math or (has_number and len(rows) == 1 and bool(pictures))
