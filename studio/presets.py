"""版式方案。单位原样保存，Word 磅、倍数、字符缩进彼此分开。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
from math import isfinite
from pathlib import Path
import re

from .captions import GAPS, JOINS

ZH = "一二三四五六七八九"
HEADINGS = {f"h{i}": f"{c}级标题" for i, c in enumerate(ZH, 1)}
LABELS = {
    "title": "文稿标题",
    **HEADINGS,
    "abstract_head": "摘要标题",
    "abstract": "摘要正文",
    "keywords": "关键词",
    "body": "正文",
    "figcap": "图片题注",
    "tabcap": "表格题注",
    "cell": "表格文字",
    "ref_head": "参考文献标题",
    "ref": "参考文献",
    "appendix": "附录标题",
    "equation": "独立公式",
    "picture": "插图",
    "symbol": "图片符号",
    "table": "表格",
    "list": "列表",
    "toc": "目录",
    "cover": "封面信息",
    "code": "代码",
    "locked": "受保护内容",
    "other": "待判定",
    "blank": "空段",
    "keep": "保留原样",
}
SIZES = dict(
    zip(
        "初号 小初 一号 小一 二号 小二 三号 小三 四号 小四 五号 小五 六号 小六 七号 八号".split(),
        (42, 36, 26, 24, 22, 18, 16, 15, 14, 12, 10.5, 9, 7.5, 6.5, 5.5, 5),
    )
)
ALIGNS = {"left": "左对齐", "center": "居中", "right": "右对齐", "both": "两端对齐", "keep": "保留"}
LINE = {"auto": "倍", "exact": "固定值", "atLeast": "最小值", "keep": "保留"}
BOLD = {"keep": "保留", "on": "加粗", "off": "常规"}
ITALIC = {"keep": "保留原样", "on": "斜体", "off": "直立"}
COLORS = {"keep": "保留原色", "000000": "黑色", "203557": "深蓝", "424958": "深灰", "auto": "自动"}
MARGINS = ("top", "bottom", "left", "right")
DEFAULT = "科研论文"
ENGINEERING = "工程报告"
LIGHT = "仅规范标题"
MANUAL = "按需排版"
ENGINEERING_MATH = "工程图表与公式"
BUILTINS = (DEFAULT, ENGINEERING, LIGHT, MANUAL, ENGINEERING_MATH)
DESCRIPTIONS = {
    DEFAULT: "黑白学术版式，区分标题层级、图表题注和参考文献。保留原有分节与页边距。",
    ENGINEERING: "黑字，正文小四宋体，前三层标题四号黑体，题注居中。横向分节自动调换页边距。",
    ENGINEERING_MATH: "黑字工程稿。图1、表2-1 后留一格，保留原编号。独立 Word 公式小四、居中，可分离的编号靠右。",
    LIGHT: "只规范一至九级标题的字体、间距与大纲级别，不改动正文和图表。",
    MANUAL: "从原稿开始。选中要调整的类别，再打开样式开关，适合已有严格规范的文稿。",
}
TNR = "Times New Roman"


@dataclass(slots=True)
class Rule:
    cn: str = "宋体"
    en: str = TNR
    size: float = 12
    bold: str = "keep"
    italic: str = "keep"
    color: str = "keep"
    align: str = "both"
    before: float = 0
    after: float = 0
    before_unit: str = "pt"
    after_unit: str = "pt"
    line: float = 1.5
    line_mode: str = "auto"
    # None means preserve. Hanging indent and list/numbering indents are never reset automatically.
    indent: float | None = 2
    tracking: float | None = None
    next: bool = False
    keep_lines: bool = False
    break_before: bool = False
    enabled: bool = True


@dataclass(slots=True)
class Options:
    margins: bool = False
    rotate_margins: bool = False
    black_lists: bool = False
    top: float = 2.54
    bottom: float = 2.54
    left: float = 3.17
    right: float = 3.17
    table_align: str = "keep"
    three_line: bool = False
    repeat_header: bool = False
    no_split: bool = False
    keep_small: bool = False
    keep_table_notes: bool = False
    fit_objects: bool = False
    fit_toc: bool = False
    sync_pages: bool = False
    picture_align: str = "keep"
    bind_caption: bool = True
    add_figure: bool = False
    add_table: bool = False
    chapter: bool = False
    figcap_label_gap: str = "keep"
    figcap_title_gap: str = "keep"
    figcap_join: str = "keep"
    tabcap_label_gap: str = "keep"
    tabcap_title_gap: str = "keep"
    tabcap_join: str = "keep"
    heading_outline: bool = True
    protect_front: bool = True
    protect_formula: bool = True
    space_equations: bool = False
    equation_before: float = 6
    equation_after: float = 6
    equation_align: str = "keep"
    equation_number_right: bool = False
    equation_keep: bool = False
    equation_minimum: float = 0
    equation_size: float = 0
    space_image_equations: bool = True
    skip_first: int = 0
    widow: bool = True


@dataclass
class Profile:
    name: str
    rules: dict[str, Rule] = field(default_factory=dict)
    settings: Options = field(default_factory=Options)

    def data(self):
        data = asdict(self)
        # 关闭时沿用旧模板内容和对应的排版预览缓存键。
        if not self.settings.keep_table_notes:
            data["settings"].pop("keep_table_notes")
        return {"schema": 5, **data}


def _engineering():
    # Word 的自动行距以 1/240 行计，保存三位小数可还原为整数刻度 578 和 415。
    text = Rule(color="000000", size=12, line=1.5, align="both", indent=2)
    heading = replace(
        text, cn="黑体", size=14, bold="on", italic="off", indent=0, next=True, keep_lines=True, line=1.729
    )
    first = replace(heading, line=2.408, before=0.5, after=0.5, before_unit="line", after_unit="line")
    # 四级之后延续小四宋体加粗，依靠大纲和原编号表示层级。
    sub = replace(heading, size=12, cn="宋体", line=1.5)
    cap = replace(
        text,
        cn="黑体",
        line=30,
        line_mode="exact",
        align="center",
        indent=0,
        bold="off",
        italic="off",
        keep_lines=True,
    )
    rules = {
        "title": replace(heading, align="center", size=18, line=1.5, after=12),
        **{k: replace(first if k == "h1" else heading if k in ("h2", "h3") else sub) for k in HEADINGS},
        "body": text,
        "abstract_head": replace(heading, align="center"),
        "abstract": replace(text),
        "keywords": replace(text, indent=0),
        "figcap": cap,
        "tabcap": replace(cap, next=True),
        "cell": replace(text, align="center", indent=0, en="宋体"),
        "ref_head": replace(heading),
        "ref": replace(text, size=10.5, line=1.25, indent=None, keep_lines=True),
        "appendix": replace(first),
    }
    return Profile(
        ENGINEERING,
        rules,
        Options(
            margins=True,
            left=3.175,
            right=3.175,
            rotate_margins=True,
            black_lists=True,
            keep_small=True,
            fit_objects=True,
            fit_toc=True,
            sync_pages=True,
            picture_align="center",
            table_align="center",
        ),
    )


def preset(name=DEFAULT):
    if name == ENGINEERING_MATH:
        p = _engineering()
        p.name = name
        p.settings = replace(
            p.settings,
            figcap_label_gap="none",
            tabcap_label_gap="none",
            figcap_title_gap="one",
            tabcap_title_gap="one",
            chapter=True,
            equation_align="center",
            equation_size=12,
            equation_minimum=16,
            equation_number_right=True,
            equation_keep=True,
            space_equations=True,
            space_image_equations=False,
        )
        return p
    if name == ENGINEERING:
        return _engineering()
    base = Rule(color="000000")
    h = Rule(
        cn="黑体",
        size=16,
        bold="on",
        italic="off",
        color="000000",
        align="center",
        before=16,
        after=10,
        indent=0,
        line=1.25,
        next=True,
        keep_lines=True,
    )
    cap = Rule(
        size=10.5,
        align="center",
        before=5,
        after=6,
        indent=0,
        line=1.15,
        bold="off",
        italic="off",
        color="000000",
    )
    rules = {
        "title": replace(h, size=18, before=6, after=14),
        **{
            k: replace(
                h,
                size=(16, 14, 12, 12, 12, 12, 10.5, 10.5, 10.5)[i],
                align="center" if not i else "left",
                before=(16, 12, 10, 8, 6, 6, 6, 6, 6)[i],
                after=10 if not i else 6,
                cn="黑体" if i < 3 else "宋体",
            )
            for i, k in enumerate(HEADINGS)
        },
        "body": base,
        "abstract_head": replace(h, size=14),
        "abstract": replace(base, size=10.5, line=1.3),
        "keywords": replace(base, size=10.5, indent=0, line=1.3, before=4),
        "figcap": cap,
        "tabcap": replace(cap, next=True),
        "cell": replace(base, size=10.5, align="keep", before=2, after=2, line=1.1, indent=0),
        "ref_head": replace(h),
        "ref": replace(
            base, size=10.5, align="left", indent=None, line=1.2, before=0, after=3, keep_lines=True
        ),
        "appendix": replace(h, align="left"),
    }
    if name in (LIGHT, MANUAL):
        for key, rule in rules.items():
            rule.enabled = name == LIGHT and key in HEADINGS
    return Profile(name, rules, Options(bind_caption=name not in (LIGHT, MANUAL)))


def _number(value, low, high, key):
    try:
        n = float(value)
        if not isfinite(n) or not low <= n <= high:
            raise ValueError()
        return n
    except (TypeError, ValueError):
        raise ValueError(f"模板中 {key} 应在 {low:g} 到 {high:g} 之间。") from None


def _string(s, label, limit=80):
    if not isinstance(s, str) or re.search(r"[\x00-\x1f]", s) or len(s) > limit:
        raise ValueError(f"{label} 的内容有误或超过 {limit} 个字符。")
    return s.strip()


def _bool(s, key):
    if not isinstance(s, bool):
        raise ValueError(f"模板中 {key} 应为 true 或 false。")
    return s


def _enum(val, legal, key):
    if not isinstance(val, str) or val not in legal:
        raise ValueError(f"模板中 {key} 的取值无效。")
    return val


def from_data(d: dict) -> Profile:
    if not isinstance(d, dict) or d.get("schema") != 5 or not isinstance(d.get("rules"), dict):
        raise ValueError("无法识别模板版本或样式表。")
    p = preset()
    p.name = _string(d.get("name"), "模板名", 56)
    if not p.name:
        raise ValueError("模板名不能为空。")
    known = set(d["rules"]) & set(p.rules)
    if not known:
        raise ValueError("模板中没有可用的排版规则。")
    for key, rule in p.rules.items():
        # 早期 v5 JSON 未指定的属性沿用原文稿，不继承后续版本的新增排版动作。
        rule.keep_lines = False
        rule.color = "keep"
        values = d["rules"].get(key, {"enabled": False})
        if not isinstance(values, dict):
            raise ValueError("模板的样式项应为对象。")
        for k, v in values.items():
            if k in ("cn", "en"):
                setattr(rule, k, _string(v, "字体"))
            elif k in ("before", "after"):
                setattr(rule, k, _number(v, 0, 200, k))
            elif k == "size":
                rule.size = round(_number(v, 1, 200, "字号") * 2) / 2
            elif k == "tracking":
                rule.tracking = None if v is None else round(_number(v, -0.5, 4, "字距") * 20) / 20
            elif k == "indent":
                rule.indent = None if v is None else _number(v, 0, 30, "缩进")
            elif k == "line":
                rule.line = _number(v, 0.1, 240, "行距")
            elif k in ("before_unit", "after_unit"):
                setattr(rule, k, _enum(v, ("pt", "line"), k))
            elif k in ("enabled", "next", "keep_lines", "break_before"):
                setattr(rule, k, _bool(v, k))
            elif k in ("line_mode", "align", "bold", "italic"):
                setattr(rule, k, _enum(v, dict(line_mode=LINE, align=ALIGNS, bold=BOLD, italic=ITALIC)[k], k))
            elif k == "color":
                if not isinstance(v, str) or v not in COLORS and not re.fullmatch(r"[0-9A-Fa-f]{6}", v):
                    raise ValueError("字体颜色应为六位十六进制颜色值。")
                rule.color = v
        if rule.line_mode == "auto" and rule.line > 12:
            raise ValueError(f"{LABELS[key]} 的倍数行距过大，请检查单位。")
    settings = d.get("settings", {})
    if not isinstance(settings, dict):
        raise ValueError("模板页面设置有误。")
    for k, v in settings.items():
        if k in MARGINS:
            setattr(p.settings, k, _number(v, 0, 25, k))
        elif k in ("equation_before", "equation_after"):
            setattr(p.settings, k, _number(v, 0, 200, k))
        elif k == "equation_minimum":
            p.settings.equation_minimum = _number(v, 0, 200, k)
        elif k == "equation_size":
            size = _number(v, 0, 96, k)
            if 0 < size < 1:
                raise ValueError("独立公式字号应为 0（保留）或 1 到 96 磅。")
            p.settings.equation_size = round(size * 2) / 2
        elif k in ("figcap_label_gap", "figcap_title_gap", "tabcap_label_gap", "tabcap_title_gap"):
            setattr(p.settings, k, _enum(v, GAPS, k))
        elif k in ("figcap_join", "tabcap_join"):
            setattr(p.settings, k, _enum(v, JOINS, k))
        elif k in ("table_align", "picture_align", "equation_align"):
            setattr(p.settings, k, _enum(v, ("keep", "left", "center", "right"), k))
        elif k == "skip_first":
            p.settings.skip_first = int(_number(v, 0, 9999, k))
        elif hasattr(p.settings, k) and isinstance(getattr(p.settings, k), bool):
            setattr(p.settings, k, _bool(v, k))
    return p


def legacy(name, d):
    p = preset()
    p.name = name
    old = {**HEADINGS, "body": "正文", "figcap": "图片标题", "tabcap": "表格标题", "cell": "表格文本"}
    found = False
    for key, r in p.rules.items():
        values = d.get(old.get(key))
        if not isinstance(values, dict) or not values:
            r.enabled = False
            continue
        found = True
        r.enabled = values.get("apply", True)
        r.color = "keep"
        r.keep_lines = False
        r.cn = values.get("chinese_font", "")
        r.en = values.get("english_font", "")
        for attr in ("cn", "en"):
            if str(getattr(r, attr)).startswith("+"):
                setattr(r, attr, "")
        size = values.get("font_size", 12)
        r.size = SIZES.get(str(size), size)
        r.bold = "on" if values.get("bold") else "off"
        r.align = "center" if values.get("centered") else "left"
        r.indent = None
        for space in ("before", "after"):
            setattr(r, space, values.get("space_" + space, 0))
            setattr(r, space + "_unit", "line" if values.get("space_" + space + "_unit") == "行" else "pt")
        r.line = values.get("line_spacing", 1.5)
        r.line_mode = "exact" if values.get("line_spacing_unit") == "磅" else "auto"
    if not found:
        raise ValueError("没有找到 v4 样式或章序模板。")
    page = d.get("page_settings", {})
    opts = d.get("processing_options", {})
    p.settings.margins = page.get("apply_margins", False)
    for k in MARGINS:
        if "margin_" + k in page:
            setattr(p.settings, k, page["margin_" + k])
    align = opts.get("table_alignment")
    if align in ("left", "right", "center"):
        p.settings.table_align = align
    p.settings.three_line = opts.get("convert_to_three_line_table", False)
    # v4 的重排浮动图片和新增题注可能改变正文或对象，迁移后只保留明确的版式选项。
    return from_data(p.data())


def read_templates(path: Path):
    if path.stat().st_size > 4_000_000:
        raise ValueError("模板文件超过 4 MB，请检查文件类型。")
    d = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(d, dict):
        raise ValueError("模板不是有效的 JSON 对象。")
    if "schema" in d:
        return [from_data(d)]
    if "正文" in d or "一级标题" in d:
        return [legacy("旧版配置", d)]
    entries = d.get("templates", d)
    if not isinstance(entries, dict) or not entries:
        raise ValueError("模板文件里没有可用方案。")
    return [
        from_data(o) if "schema" in o else legacy(k, o) for k, o in entries.items() if isinstance(o, dict)
    ]


def pretty_size(size):
    return next((f"{n} · {size:g} pt" for n, v in SIZES.items() if v == size), f"{size:g} pt")


def describe(r: Rule):
    line = (
        f"{r.line:g} 倍"
        if r.line_mode == "auto"
        else ("原行距" if r.line_mode == "keep" else f"{LINE[r.line_mode]} {r.line:g} 磅")
    )
    return f"{r.cn or '原字体'} · {r.size:g} 磅 · {ALIGNS[r.align]} · {line}"
