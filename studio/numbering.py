"""在导航中显示常用 Word 编号。只读 numbering.xml，不把编号拼回文稿文字。"""

from collections import defaultdict
import re

from .docxio import W, flag, val


def _integer(text, default):
    try:
        return int(text)
    except (TypeError, ValueError):
        return default


def _number(n, fmt):
    if fmt == "decimal":
        return str(n)
    if fmt == "decimalZero":
        return str(n).zfill(2)
    if not 0 < n <= 3999:
        return ""
    if fmt in ("upperLetter", "lowerLetter"):
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if fmt == "upperLetter" else "abcdefghijklmnopqrstuvwxyz"
        return letters[(n - 1) % 26] * ((n - 1) // 26 + 1) if n <= 26 * 6 else ""
    if fmt in ("lowerRoman", "upperRoman"):
        text = ""
        for size, token in (
            (1000, "M"),
            (900, "CM"),
            (500, "D"),
            (400, "CD"),
            (100, "C"),
            (90, "XC"),
            (50, "L"),
            (40, "XL"),
            (10, "X"),
            (9, "IX"),
            (5, "V"),
            (4, "IV"),
            (1, "I"),
        ):
            count, n = divmod(n, size)
            text += token * count
        return text.lower() if fmt == "lowerRoman" else text
    if fmt in ("chineseCounting", "chineseCountingThousand") and n < 100:
        digits = "零一二三四五六七八九"
        tens, ones = divmod(n, 10)
        return ((digits[tens] if tens > 1 else "") + "十" if tens else "") + (digits[ones] if ones else "")
    return ""


class LabelCounter:
    def __init__(self, styles, numbering):
        self.numbers = styles.numbers
        self.start = {}
        self.values = defaultdict(dict)
        if numbering is not None:
            for num in numbering.iterchildren(W + "num"):
                key = num.get(W + "numId")
                for item in num.iterchildren(W + "lvlOverride"):
                    n = _integer(val(item, W + "startOverride"), None)
                    if n is not None:
                        self.start[(key, item.get(W + "ilvl"))] = n

    def take(self, block):
        attrs = block.original
        num = attrs.get("num_id")
        levels = self.numbers.get(num)
        if not levels:
            return ""
        level = attrs.get("num_level")
        if level is None:
            level = next(
                (k for k, v in levels.items() if block.style_id and val(v, W + "pStyle") == block.style_id), "0"
            )
        elem = levels.get(level)
        depth = _integer(level, -1)
        if elem is None or not 0 <= depth <= 8:
            return ""
        state = self.values[num]
        for k in list(state):
            deeper = _integer(k, -1)
            restart = _integer(val(levels.get(k), W + "lvlRestart"), deeper)
            if deeper > depth and restart > 0 and depth < restart:
                state.pop(k)

        def start(k):
            return self.start.get((num, k), _integer(val(levels.get(k), W + "start"), 1))

        state[level] = state.get(level, start(level) - 1) + 1
        legal = flag(elem, W + "isLgl")
        template = val(elem, W + "lvlText", "")
        if not template or len(template) > 130 or not re.search(r"%[1-9]", template):
            return ""
        for number in re.findall(r"%([1-9])", template):
            k = str(int(number) - 1)
            if k not in levels or int(k) > depth:
                return ""
            digits = state.get(k, start(k))
            rendered = _number(digits, "decimal" if legal else val(levels[k], W + "numFmt", "decimal"))
            if not rendered:
                return ""
            template = template.replace("%" + number, rendered)
        return template.strip()

    def assign(self, blocks):
        for b in blocks:
            if b.kind != "paragraph" or not b.numbered or b.role == "toc":
                continue
            label = self.take(b)
            if label and (b.heading or b.role in ("list", "ref")):
                b.list_label = label
