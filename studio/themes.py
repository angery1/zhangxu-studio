"""工作台外观。仅映射界面色，不接触排版规则和 PDF 像素。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re


@dataclass(frozen=True, slots=True)
class Theme:
    name: str
    detail: str
    paper: str
    aside: str
    canvas: str
    control: str
    line: str
    ink: str
    muted: str
    quiet: str
    accent: str
    action: str
    tint: str
    dark: bool = False


THEMES = {
    "porcelain": Theme(
        "瓷白",
        "钴蓝",
        "#FFFFFF",
        "#F7F8FA",
        "#EBEDF0",
        "#F1F2F4",
        "#E5E6EB",
        "#1D1D20",
        "#606570",
        "#777F8C",
        "#086ADB",
        "#086ADB",
        "#DFECFF",
    ),
    "pine": Theme(
        "青松",
        "松石绿",
        "#FCFEFD",
        "#F0F7F4",
        "#DFEAE6",
        "#E8F2EE",
        "#D4E4DC",
        "#132F29",
        "#47645D",
        "#607A73",
        "#006958",
        "#047562",
        "#D2EFE5",
    ),
    "sand": Theme(
        "暖砂",
        "赤陶棕",
        "#FFFCF7",
        "#F9F3E9",
        "#EDE5D9",
        "#F4ECDF",
        "#E6DACC",
        "#332921",
        "#68594C",
        "#866E5C",
        "#96431D",
        "#A24C24",
        "#F9E3D1",
    ),
    "iris": Theme(
        "鸢尾",
        "雾紫",
        "#FEFDFF",
        "#F6F4FB",
        "#EAE7F2",
        "#EFEDF7",
        "#E0DBED",
        "#272036",
        "#5E5674",
        "#776F85",
        "#6842B8",
        "#6F4BC0",
        "#E8DFFA",
    ),
    "ocean": Theme(
        "深海",
        "夜蓝",
        "#1B2230",
        "#171D29",
        "#0F1520",
        "#293345",
        "#354157",
        "#F0F5FC",
        "#B7C4D7",
        "#98A9C2",
        "#84BCFF",
        "#2666C3",
        "#243F63",
        True,
    ),
    "graphite": Theme(
        "石墨",
        "薄荷绿",
        "#212424",
        "#191D1D",
        "#101414",
        "#303636",
        "#414949",
        "#F0F5F4",
        "#BCC9C8",
        "#96AAA7",
        "#72E2C2",
        "#127562",
        "#1B483F",
        True,
    ),
}
DEFAULT = "porcelain"
_current = DEFAULT


def valid_theme(key):
    return key if isinstance(key, str) and key in THEMES else DEFAULT


def current():
    return THEMES[_current]


@lru_cache(maxsize=512)
def mix(a, b, n):
    aa = bytes.fromhex(a[1:])
    bb = bytes.fromhex(b[1:])
    return "#" + bytes(round((x * (100 - n) + y * n) / 100) for x, y in zip(aa, bb)).hex().upper()


@lru_cache(maxsize=1536)
def _tone(key, value, role):
    if key == DEFAULT:
        return value
    t = THEMES[key]
    c = value.upper()
    if c in ("#FFF", "WHITE"):
        c = "#FFFFFF"
    if c == "#FFFFFF":
        return t.paper if role == "bg" else "#FFFFFF"
    if len(c) != 7 or not c.startswith("#"):
        return value
    r, g, b = bytes.fromhex(c[1:])
    bright = (r * 3 + g * 6 + b) / 10
    blue = b - r > 24 and b - g > 12 or b - r >= 12 and b - g >= 5 and b >= 240
    green = g - r > 16 and g > b + 3
    amber = r - g > 10 and r - b > 21 and g >= b
    if role == "line":
        if blue and bright < 216:
            return mix(t.accent, t.paper, 22 if bright < 145 else 56)
        if amber and bright < 210:
            return "#BB804D" if t.dark else "#C88846"
        if bright < 159:
            return mix(t.line, t.muted, 45)
        return t.line
    if role == "bg":
        if c == "#EBEDF0":
            return t.canvas
        if t.dark and c in ("#F0F1F3", "#E8EAEF", "#DFE2E7"):
            return mix(t.paper, t.control, 61)
        if c in ("#F7F8FA", "#F7F8F9", "#F8F9FB", "#F9FAFB"):
            return t.aside
        if c in ("#F5F6F8", "#F5F7F9", "#F6F7FA", "#F6F7F9"):
            return mix(t.paper, t.control, 67)
        if blue:
            if c == "#9DBFE7":
                return mix(t.action, t.paper, 49)
            if bright > 182:
                if bright >= 239:
                    return mix(t.tint, t.paper, 33)
                if bright < 212:
                    return mix(t.tint, t.accent, 16)
                return t.tint
            if bright > 147:
                return mix(t.action, t.paper, 23)
            if bright < 84:
                return mix(t.action, "#050F23", 15)
            if c in ("#1483F5", "#0F80EF"):
                return mix(t.action, "#FFFFFF", 10)
            return t.action
        if green:
            if bright > 172:
                return "#183D35" if t.dark else "#DFF5EA"
            return "#08775B"
        if amber:
            return ("#493627" if t.dark else "#FFF2DE") if bright >= 165 else "#995514"
        if bright > 247:
            return mix(t.paper, t.control, 32)
        if bright >= 237:
            return t.control
        if bright >= 226:
            return mix(t.control, t.line, 70)
        if bright >= 190:
            return mix(t.line, t.muted, 23)
        if bright >= 109:
            return mix(t.muted, t.line, 43)
        return mix(t.paper, t.control, 45) if t.dark else value
    if blue and (bright < 140 or b - r > 68):
        return t.accent
    if green:
        return "#6BDFB5" if t.dark else "#097457"
    if amber:
        if r - g > 88 and g - b < 30:
            return "#FFAB99" if t.dark else "#AD372E"
        return "#FFC37E" if t.dark else "#8D4A0E"
    if bright < 52:
        return t.ink
    if bright < 88:
        return mix(t.ink, t.muted, 52)
    if bright < 118:
        return t.muted
    if bright < 153:
        return t.quiet
    if bright < 185:
        return mix(t.quiet, t.line, 41)
    return t.line


def tone(value, role="text"):
    if _current == DEFAULT or not isinstance(value, str):
        return value
    return _tone(_current, value, role)


_PROP = re.compile(
    r"(?P<key>(?:selection-)?(?:background(?:-color)?|color)|border(?:-(?:left|right|top|bottom|color))?)\s*:(?P<value>[^;{}]+)"
)
_COLOR = re.compile(r"#[a-f\d]{6}\b|#fff\b|\bwhite\b", re.I)


def theme_css(text):
    if _current == DEFAULT:
        return text

    def sub(match):
        k = match["key"]
        role = "line" if k.startswith("border") else "bg" if "background" in k else "text"
        return k + ":" + _COLOR.sub(lambda m: tone(m[0], role), match["value"])

    text = _PROP.sub(sub, text)
    if current().dark:
        text = text.replace("@ASSETS@/down.svg", "@ASSETS@/down-light.svg")
        text += (
            (
                " QPushButton#primary:disabled,QPushButton#primaryArrow:disabled {background:"
                + current().control
                + ";border-color:"
                + current().line
                + ";color:"
                + current().quiet
                + ";}"
            )
            if "QPushButton#primary:disabled" in text
            else ""
        )
        text = text.replace("rgba(60,68,80,49)", "rgba(216,228,240,75)").replace(
            "rgba(255,255,255,105)", "rgba(255,255,255,20)"
        )
    return text


def skin(widget, text):
    """保存未变换的局部 QSS，预览和撤销都从初始颜色计算。"""
    if getattr(widget, "_studio_sheet", None) == text:
        return
    widget._studio_sheet = text
    widget.setStyleSheet(theme_css(text))


def apply_theme(app, key=DEFAULT, *, force=False):
    """只在用户主动切换时重绘已有控件，滚动或输入时没有定时器和全局事件过滤器。"""
    global _current
    from PyQt6.QtGui import QPalette, QColor
    from PyQt6.QtWidgets import QAbstractButton
    from PyQt6 import sip
    from . import visual
    from .sheet import _edges

    key = valid_theme(key)
    if _current == key and app.property("studioTheme") == key and not force:
        return
    _current = key
    app.setProperty("studioTheme", key)
    pal = app.palette()
    t = current()
    for k, v in {
        "Window": t.paper,
        "WindowText": t.ink,
        "Base": t.paper,
        "Text": t.ink,
        "ButtonText": t.ink,
        "Button": t.paper,
        "AlternateBase": t.aside,
        "Highlight": t.action,
        "HighlightedText": "#FFFFFF",
        "ToolTipBase": t.paper,
        "ToolTipText": t.ink,
        "PlaceholderText": t.quiet,
        "Link": t.accent,
        "LinkVisited": t.accent,
        "Mid": t.line,
        "Light": t.control,
        "Dark": t.quiet,
    }.items():
        pal.setColor(getattr(QPalette.ColorRole, k), QColor(v))
    for k in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, k, QColor(t.quiet))
    previous = visual._icon_specs.copy()
    visual._icon_specs.clear()
    visual.icon.cache_clear()
    visual.pixmap.cache_clear()
    _edges.cache_clear()
    app.setPalette(pal)
    app.setStyleSheet(
        theme_css(visual.STYLE).replace("@FONT@", visual.FAMILY).replace("@ASSETS@", visual.ASSETS.as_posix())
    )
    for w in app.allWidgets():
        if sip.isdeleted(w):
            continue
        if text := getattr(w, "_studio_sheet", None):
            w.setStyleSheet(theme_css(text))
        if args := getattr(w, "_studio_glyph", None):
            w.setPixmap(visual.pixmap(*args))
        if isinstance(w, QAbstractButton) and (args := previous.get(w.icon().cacheKey())):
            w.setIcon(visual.icon(*args))
        if getattr(w, "_studio_canvas", False):
            p = w.palette()
            p.setColor(QPalette.ColorRole.Window, QColor(t.canvas))
            w.setPalette(p)
    for w in app.topLevelWidgets():
        w.update()
