"""窗口视觉规范和矢量符号。没有浏览器进程、图标字体与联网资源。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import Qt, QSize, QRectF, pyqtSignal, QByteArray, QVariantAnimation, QEasingCurve
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QFont, QColor, QFontDatabase
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QPushButton,
    QLabel,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QAbstractSpinBox,
    QSizePolicy,
    QStyleFactory,
    QApplication,
    QAbstractButton,
    QCheckBox,
)

from .themes import tone, apply_theme, current, mix

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "resources"
A = "#086ADB"
INK = "#1D1D20"
SUB = "#606570"
MUTE = "#858B96"
EDGE = "#E5E6EB"
SURFACE = "#FFFFFF"
TINT = "#DFECFF"
GREEN = "#108365"
ORANGE = "#995514"
CANVAS = "#EBEDF0"
FAMILY = "Microsoft YaHei UI"
ALIGN = Qt.AlignmentFlag
SP = QSizePolicy.Policy

# Stroke paths are drawn on a 24-unit grid and rasterised at the device scale.
PATHS = {
    "numbers": "M9 3 5 21M19 3l-4 18M3 9h18M2 15h18",
    "palette": "M12 3a9 9 0 1 0 0 18h1.2c2 0 2.5-1.9 1.3-3.3-1.1-1.3-.2-3.2 1.5-3.2h2.4A2.6 2.6 0 0 0 21 12a9 9 0 0 0-9-9ZM6.4 11a.7.7 0 1 0 1.4 0a.7.7 0 1 0-1.4 0M10.3 7.6a.7.7 0 1 0 1.4 0a.7.7 0 1 0-1.4 0M15.3 9a.7.7 0 1 0 1.4 0a.7.7 0 1 0-1.4 0",
    "download": "M12 3V15 M7 10L12 15L17 10 M4 15V19Q4 21 6 21H18Q20 21 20 19V15",
    "read": "M12 6Q7 2 2 5V19Q7 16 12 20Q17 16 22 19V5Q17 2 12 6V20 M5.3 9Q7.2 8 9 9 M15 9Q17 8 18.7 9",
    "library": "M3 3H10V10H3Z M14 3H21V10H14Z M3 14H10V21H3Z M14 14H21V21H14Z",
    "spark": "M10 3L12.3 10L19 12L12.3 14L10 21L7.8 14L1.5 12L7.8 10Z M18 2V8 M15 5H21 M19 17V21M17 19H21",
    "pendot": "M4 17L12 4L20 17M7 12H17M3 21H21",
    "folder": "M2.5 8V5.5Q2.5 4 4 4H9L11.7 7H19Q21 7 21 9V10 M3 18.5L2.5 10H21.5L19.8 18Q19.5 20 17.5 20H5Q3.4 20 3 18.5Z",
    "file": "M13 2.5H6A2 2 0 0 0 4 4.5V19.5A2 2 0 0 0 6 21.5H18A2 2 0 0 0 20 19.5V9Z M13 3V9H19 M8 13H16M8 17H14",
    "word": "M12 2.5H6Q4 2.5 4 4.5V19.5Q4 21.5 6 21.5H18Q20 21.5 20 19.5V9L14 2.5H12 M14 3V9H19 M7.5 11.5L9.7 17.5L12 12L14.4 17.5L16.6 11.5",
    "new": "M12 5V19M5 12H19",
    "plus": "M12 5V19M5 12H19",
    "minus": "M5 12H19",
    "export": "M12 15V3 M7 8L12 3L17 8 M4 13V18Q4 20 6 20H18Q20 20 20 18V13",
    "save": "M5 3H16L21 8V19Q21 21 19 21H5Q3 21 3 19V5Q3 3 5 3Z M8 3V10H16V3M7.5 21V14H16.5V21",
    "down": "M6.5 9.5L12 15L17.5 9.5",
    "right": "M9 6L15 12L9 18",
    "left": "M15 6L9 12L15 18",
    "up": "M6.5 14.5L12 9L17.5 14.5",
    "first": "M6 5V19 M17 6L11 12L17 18",
    "last": "M18 5V19 M7 6L13 12L7 18",
    "undo": "M3.5 10L9 4.5 M3.5 10L9 15.5 M4 10H14Q20.5 10 20.5 16V19",
    "redo": "M20.5 10L15 4.5M20.5 10L15 15.5M20 10H10Q3.5 10 3.5 16V19",
    "search": "M17 10.5A6.8 6.8 0 1 1 3.4 10.5A6.8 6.8 0 1 1 17 10.5 M15.5 15.5L21 21",
    "sidebar": "M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4Z M9 4V20",
    "props": "M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4Z M15 4V20",
    "list": "M8 5H21M8 12H21M8 19H21M3 5H3.5M3 12H3.5M3 19H3.5",
    "tree": "M4 4V18Q4 19 6 19H10M4 5H8 M4 12H10M12 5H20M14 12H20M14 19H20",
    "compare": "M4 4H20Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 4 4Z M12 4V20 M6.5 8H8.5M6.5 12H8.5 M15.5 8H17.5 M15.5 12H17.5",
    "image": "M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4Z M3 16L8 11L13 16L16 13L21 18 M17.5 8.5A1.5 1.5 0 1 1 14.5 8.5A1.5 1.5 0 1 1 17.5 8.5",
    "table": "M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4Z M3 10H21M3 15H21M10 10V20",
    "formula": "M16 4Q13 2.5 11.5 5L8.5 18.5Q7 22 4 20M5 10H14 M14 13L20 20 M20 13L14 20",
    "lock": "M7 10V7A5 5 0 0 1 17 7V10M6 10H18Q20 10 20 12V19Q20 21 18 21H6Q4 21 4 19V12Q4 10 6 10ZM12 14V17",
    "shield": "M12 2L20 5V11C20 16 16 20 12 22C8 20 4 16 4 11V5Z M8.5 11.5L11 14L16 9",
    "check": "M4 12L9 17L20 6",
    "close": "M6 6L18 18M18 6L6 18",
    "alert": "M12 2.5L22 20H2Z M12 9V13M12 16.5V16.7",
    "info": "M21.5 12A9.5 9.5 0 1 1 2.5 12A9.5 9.5 0 1 1 21.5 12 M12 11V16 M12 7.5V7.7",
    "help": "M21.5 12A9.5 9.5 0 1 1 2.5 12A9.5 9.5 0 1 1 21.5 12 M9 9C9.5 5 15 6 15 9Q15 11 12 12.5V13.3 M12 16.8V17",
    "more": "M5 12H5.15M12 12H12.15M19 12H19.15",
    "refresh": "M20 10A8.3 8.3 0 0 0 5 7L3.5 9M3.5 4V9H8.5M4 14A8.3 8.3 0 0 0 19 17L20.5 15M20.5 20V15H15.5",
    "fit": "M3 9V4H8M16 4H21V9M21 15V20H16M8 20H3V15M8.5 8.5H15.5V15.5H8.5Z",
    "expand": "M3 10V4H9M15 4H21V10M21 14V20H15M9 20H3V14",
    "link": "M10 13.5C11.5 15 14 15 15.5 13.5L20 9C24 5 18 0 14.5 3.5L12 6M14 10.5C12.5 9 10 9 8.5 10.5L4 15C0 19 6 24 9.5 20.5L12 18",
    "unlink": "M12 6L14 4C18 0 24 5 20 9L17 12M12 18L10 20C6 24 0 19 4 15L7 12M3 3L21 21",
    "eye": "M2 12C7 3 17 3 22 12C17 21 7 21 2 12Z M15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12",
    "tune": "M3 6H8M12 6H21 M3 12H14M18 12H21 M3 18H5M9 18H21 M12 6A2 2 0 1 1 8 6A2 2 0 1 1 12 6M18 12A2 2 0 1 1 14 12A2 2 0 1 1 18 12M9 18A2 2 0 1 1 5 18A2 2 0 1 1 9 18",
    "align_left": "M3 5H21M3 10H14M3 15H21M3 20H13",
    "align_center": "M3 5H21M6 10H18M3 15H21M7 20H17",
    "align_right": "M3 5H21M10 10H21M3 15H21M11 20H21",
    "align_both": "M3 5H21M3 10H21M3 15H21M3 20H21",
    "align_keep": "M4 5H20 M4 10H13M4 15H11M4 20H10 M15 13L12 16L15 19M12 16H19Q21 16 21 14V11",
    "stack": "M3 7L12 2.5L21 7L12 11.5Z M3 12L12 16.5L21 12M3 17L12 21.5L21 17",
    "book": "M4 3H18Q20 3 20 5V21L12 16L4 21Z",
    "edit": "M4 16L16 4Q18 2 20 4Q22 6 20 8L8 20L3 21Z M14 6L18 10",
    "history": "M3 11A9 9 0 1 1 5 18M3 5V11H9 M12 7V12L15 14",
    "copy": "M8 8H21V21H8Z M16 5V3H3V16H5",
    "home": "M3 10L12 3L21 10V20H15V14H9V20H3Z",
    "text": "M5 7V4H19V7M12 4V20M8 20H16",
    "changes": "M4 6H20M4 12H11M4 18H10M14 16L17 19L22 13",
    "tray": "M3 11V18Q3 20 5 20H19Q21 20 21 18V11M12 3V15M7 10L12 15L17 10",
    "arrow": "M4 12H20M14 6L20 12L14 18",
    "pin": "M20 11C20 16 12 22 12 22C12 22 4 16 4 11A8 8 0 0 1 20 11Z M15 11A3 3 0 1 1 9 11A3 3 0 1 1 15 11",
}
LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs>
  <linearGradient id="tile" x1="0.22" y1="0" x2="0.72" y2="1">
    <stop stop-color="#73DDFF"/><stop offset=".42" stop-color="#168DFF"/><stop offset="1" stop-color="#064CDB"/>
  </linearGradient>
  <linearGradient id="fold" x1="0.27" y1="1" x2=".7" y2="0">
    <stop stop-color="white"/><stop offset=".48" stop-color="#CAEDFF"/><stop offset="1" stop-color="#60B6FA"/>
  </linearGradient>
  <linearGradient id="sheet" x1="0" y1="0" x2=".85" y2="1">
    <stop stop-color="#007DDF"/><stop offset="1" stop-color="#072AC8"/>
  </linearGradient>
</defs>
<path d="M32 0C48 0 54 .6 59 6S64 18 64 32 64 53 59 58 49 64 32 64 10 63.8 5 58 0 46 0 32 0 11 5 6 16 0 32 0Z" fill="url(#tile)"/>
<path d="M49 15L63 29V39Q63 63 43 63H30L13 48Z" fill="url(#sheet)" opacity=".34"/>
<path d="M11 45L38 17L51 15V21L23 49H14Q11 49 11 45Z" fill="url(#fold)"/>
<path d="M13 22L18 15Q19 13 22 13H48Q52 13 52 17L51 21Q49 20 47 20L13 23Z" fill="white"/>
<path d="M11 45Q12 43 16 43L52 40L46 49Q45 51 42 51H16Q10 51 11 45Z" fill="white"/>
</svg>"""


def svg_bytes(name, color=SUB, stroke=1.8):
    if name == "logo":
        return LOGO.encode()
    d = PATHS[name]
    stroke = 3 if name == "more" else stroke
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{d}" '
        f'fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round"/></svg>'
    ).encode()


@lru_cache(maxsize=170)
def pixmap(name, color=SUB, size=18, scale=2):
    renderer = QSvgRenderer(QByteArray(svg_bytes(name, tone(color))))
    pix = QPixmap(size * scale, size * scale)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pix.setDevicePixelRatio(scale)
    return pix


_icon_specs = {}


@lru_cache(maxsize=120)
def icon(name, color=SUB, size=18):
    v = QIcon(pixmap(name, color, size))
    if name != "logo":
        v.addPixmap(pixmap(name, A, size), QIcon.Mode.Normal, QIcon.State.On)
        v.addPixmap(pixmap(name, "#B8BCC4", size), QIcon.Mode.Disabled)
    _icon_specs[v.cacheKey()] = (name, color, size)
    return v


def ui_font(px=14, weight=400, face=None):
    f = QFont(face or FAMILY)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias)
    f.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    return f


def setname(w, name):
    w.setObjectName(name)
    return w


def line(vertical=False):
    w = setname(QFrame(), "divider")
    if vertical:
        w.setFixedWidth(1)
        w.setFixedHeight(20)
    else:
        w.setFixedHeight(1)
    return w


def box(parent=None, vertical=False, margin=0, gap=0):
    layout = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    return layout


def label(text="", kind="regular", tip=None):
    w = setname(QLabel(text), kind)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if tip:
        w.setToolTip(tip)
    return w


def set_glyph(w, name, color=SUB, size=18):
    w._studio_glyph = (name, color, size)
    w.setPixmap(pixmap(name, color, size))


def glyph(name, color=SUB, size=18):
    w = QLabel()
    set_glyph(w, name, color, size)
    w.setFixedSize(size, size)
    return w


def button(text="", name="", tip="", kind="ghost", size=17, color=None, width=0):
    w = setname(QPushButton(text), kind)
    if name:
        w.setIcon(icon(name, color or ("#FFFFFF" if kind in ("primary", "primaryArrow") else SUB), size))
        w.setIconSize(QSize(size, size))
    if tip:
        w.setToolTip(tip)
        w.setAccessibleName(tip.split("  ")[0])
    if width or not text:
        w.setFixedWidth(width or 32)
    w.setAutoDefault(False)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    return w


def desktop_app(argv=None):
    """仅影响工作台控件。PDF 与 Word 仍由各自的排版引擎绘制。"""
    import os

    args = list(argv or ["ZhangXu"])
    if os.name == "nt" and not os.getenv("QT_QPA_PLATFORM") and "-platform" not in args:
        args[1:1] = ["-platform", "windows:fontengine=freetype"]
    return QApplication(args)


def motion_allowed():
    app = QApplication.instance()
    return bool(app and not app.property("reduceMotion") and not app.property("systemReduceMotion"))


def animation(parent, ms, update, ease=QEasingCurve.Type.OutCubic):
    anim = QVariantAnimation(parent)
    anim.setDuration(ms)
    anim.setEasingCurve(ease)
    anim.valueChanged.connect(update)
    return anim


class Segment(QFrame):
    changed = pyqtSignal(str)

    def __init__(self, entries, active=None, kind="segment", fill=True):
        super().__init__()
        self.setObjectName(kind)
        self.group = QButtonGroup(self)
        self._slide = animation(self, 160, lambda _: self.update())
        self._selected = None
        self.buttons = {}
        layout = box(self, margin=3, gap=1)
        for key, text, *extra in entries:
            ico = extra[0] if extra else ""
            tip = extra[1] if len(extra) > 1 else text
            b = button(text, ico, tip, "choice", 16)
            b.setCheckable(True)
            b.setMinimumWidth(0)
            if fill:
                b.setMaximumWidth(16777215)
                b.setSizePolicy(SP.Ignored, SP.Fixed)
            self.buttons[key] = b
            self.group.addButton(b)
            layout.addWidget(b, 1 if fill else 0)
            b.toggled.connect(lambda checked, widget=b: self._selected_changed(widget) if checked else None)
            b.clicked.connect(lambda _, val=key: self.changed.emit(val))
        self.set(active or entries[0][0])
        self.setFixedHeight(34)

    def _selected_changed(self, b):
        old, self._selected = self._selected, b
        start = (
            self._slide.currentValue()
            if self._slide.state() == self._slide.State.Running
            else (old.geometry() if old is not None else b.geometry())
        )
        self._slide.stop()
        if old is not None and self.isVisible() and motion_allowed():
            self._slide.setStartValue(start)
            self._slide.setEndValue(b.geometry())
            self._slide.start()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._slide.stop()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._selected is None:
            return
        rect = self._selected.geometry()
        if self._slide.state() == self._slide.State.Running:
            rect = self._slide.currentValue()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(28, 36, 49, 14))
        p.drawRoundedRect(r.adjusted(-0.6, 0.7, 0.6, 2), 8, 8)
        p.setBrush(QColor(28, 36, 49, 8))
        p.drawRoundedRect(r.adjusted(-1, -0.5, 1, 1.5), 8, 8)
        p.setPen(QColor(tone("#F9FAFC", "line")))
        p.setBrush(QColor(mix(current().control, current().quiet, 26) if current().dark else current().paper))
        p.drawRoundedRect(r, 7, 7)

    def set(self, key):
        if key in self.buttons:
            self.buttons[key].setChecked(True)

    def value(self):
        return next((k for k, b in self.buttons.items() if b.isChecked()), "")


class CheckRow(QCheckBox):
    """整行可点，避免短标签右侧的可见空白成为无响应区。"""

    def __init__(self, text=""):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)


class Switch(QAbstractButton):
    def __init__(self, name, checked=False):
        super().__init__()
        self.setFixedSize(34, 22)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setChecked(checked)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self._position = float(checked)
        self._slide = animation(self, 155, self._move)
        self.toggled.connect(self._toggle)

    def _move(self, fraction):
        self._position = fraction
        self.update()

    def _toggle(self, on):
        self._slide.stop()
        if self.isVisible() and motion_allowed():
            self._slide.setStartValue(self._position)
            self._slide.setEndValue(float(on))
            self._slide.start()
        else:
            self._move(float(on))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if self.hasFocus():
            p.setBrush(QColor(tone("#C5DEFF", "bg")))
            p.drawRoundedRect(QRectF(0, 0, 34, 22), 11, 11)
        p.setBrush(QColor(current().action if self.isChecked() else tone("#BFC3CB", "bg")))
        p.drawRoundedRect(QRectF(1, 2, 32, 18), 9, 9)
        p.setBrush(QColor(0, 0, 0, 27))
        p.drawEllipse(QRectF(2.3 + self._position * 14, 4.4, 15.4, 15.4))
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(2.5 + self._position * 14, 3.5, 15, 15))


class Combo(QComboBox):
    def __init__(self, items=(), editable=False):
        super().__init__()
        self.setSizePolicy(SP.Ignored, SP.Fixed)
        self.setMinimumWidth(40)
        self.setMaxVisibleItems(14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if isinstance(items, dict):
            for val, text in items.items():
                self.addItem(text, val)
        else:
            self.addItems(items)
        self.setEditable(editable)
        if editable:
            self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def showPopup(self):
        self.view().setMinimumWidth(min(360, max(self.width(), self.view().sizeHintForColumn(0) + 40)))
        super().showPopup()

    def wheelEvent(self, event):
        event.ignore()

    def choose(self, value):
        i = self.findData(value)
        if i >= 0:
            self.setCurrentIndex(i)
        else:
            self.setCurrentText(str(value))


class Spin(QDoubleSpinBox):
    def __init__(self, lo, hi, step=1, decimals=2):
        super().__init__()
        self.setRange(lo, hi)
        self.setDecimals(decimals)
        self.setSingleStep(step)
        self.setKeyboardTracking(False)
        self.setSizePolicy(SP.Ignored, SP.Fixed)
        self.setMinimumWidth(36)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def textFromValue(self, value):
        return f"{value:g}"

    def wheelEvent(self, event):
        if self.hasFocus() and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return super().wheelEvent(event)
        event.ignore()


class ElidedLabel(QLabel):
    def __init__(self, text="", kind="regular", middle=False):
        super().__init__()
        self.setObjectName(kind)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.middle = middle
        self.setSizePolicy(SP.Ignored, SP.Preferred)
        self.full_text = ""
        self.setText(text)

    def setText(self, text):
        self.full_text = text or ""
        self.setToolTip(self.full_text)
        self._update()

    def _update(self):
        mode = Qt.TextElideMode.ElideMiddle if self.middle else Qt.TextElideMode.ElideRight
        super().setText(self.fontMetrics().elidedText(self.full_text, mode, self.contentsRect().width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update()


def init_ui(app: QApplication):
    global FAMILY
    from PyQt6.QtCore import QTranslator, QLibraryInfo

    import sys

    if sys.platform == "win32":
        import ctypes

        enabled = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            app.setProperty("systemReduceMotion", not enabled.value)
    app.translator = QTranslator(app)
    if app.translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(app.translator)
    app.setStyle(QStyleFactory.create("Fusion"))
    fonts = QFontDatabase.families()
    FAMILY = next(
        (x for x in ("MiSans", "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC") if x in fonts),
        "Segoe UI",
    )
    app.setFont(ui_font(14))
    app.setWindowIcon(icon("logo", size=48))
    apply_theme(app, force=True)


STYLE = """
* {font-family:"@FONT@";font-size:14px;color:#202125;outline:none;selection-background-color:#086ADB;selection-color:white;}
QMainWindow,QDialog,QFrame#panel,QWidget#panel,QWidget#top,QWidget#bottom {background:white;}
QFrame#divider {background:#E5E6EB;border:none;}
QWidget#left {background:#F7F8FA;}
QWidget#canvas,QWidget#canvasBar,QWidget#pageBar {background:#EBEDF0;}
QFrame#strip {background:#F7F8FA;border-top:1px solid #E3E5E8;}
QFrame#well {background:#F5F6F8;border:0;border-radius:12px;}
QFrame#note {background:#EEF6FF;border:0;border-radius:11px;}
QFrame#warning {background:#FFF6E7;border:0;border-radius:11px;}
QLabel {background:transparent;border:0;padding:0;}
QLabel#brand {color:#141517;font-size:17px;font-weight:650;}
QLabel#document {font-size:15px;font-weight:600;color:#1C1D1E;}
QLabel#title {font-size:16px;font-weight:650;color:#1D1D1F;}
QLabel#bold {font-size:14px;font-weight:600;}
QLabel#caption {font-size:13px;color:#626771;}
QLabel#captionDark {font-size:13px;color:#39404A;font-weight:550;}
QLabel#small {font-size:12px;color:#686E77;}
QLabel#tiny {font-size:11px;color:#707580;}
QLabel#success {font-size:13px;color:#0E735B;font-weight:550;}
QLabel#accent {font-size:13px;color:#0566CE;font-weight:550;}
QLabel#amber {font-size:13px;color:#91501B;}
QLabel#pill {font-size:12px;font-weight:500;color:#005FC6;background:#E9F3FF;padding:2px 8px;border-radius:8px;}
QLabel#goodPill {font-size:12px;font-weight:550;color:#126C54;background:#E3F6EE;padding:3px 7px;border-radius:7px;}
QLabel#dimPill {font-size:12px;color:#545963;background:#F1F2F4;padding:3px 7px;border-radius:7px;}
QLabel#count {font-size:19px;font-weight:600;}
QPushButton {background:transparent;border:1px solid transparent;border-radius:9px;padding:0 8px;min-height:30px;font-size:13px;font-weight:500;}
QPushButton:disabled {color:#A1A6AE;}
QPushButton:hover {background:#E3E6EB;color:#1B1F24;}
QPushButton:pressed {background:#D4D9DF;}
QPushButton:focus {border-color:#81B4F9;}
QPushButton:checked {background:#D7E7FC;color:#035FC4;}
QPushButton:checked:hover {background:#CDDEF5;}
QPushButton#ghost {padding:0 3px;min-height:29px;}
QPushButton#type {padding:0 6px;min-height:26px;font-size:12px;color:#515861;}
QPushButton#link {color:#0766CA;padding:0 5px;font-size:13px;min-height:26px;font-weight:500;}
QPushButton#link:hover {background:#E4EFFF;}
QPushButton#flat,QPushButton#open,QPushButton#openMore {background:#F1F2F4;min-height:32px;padding:0 12px;}
QPushButton#flat:hover,QPushButton#open:hover,QPushButton#openMore:hover {background:#E4E6EA;}
QPushButton#flat:pressed,QPushButton#open:pressed,QPushButton#openMore:pressed {background:#D9DCE1;}
QPushButton#open {border-top-right-radius:0;border-bottom-right-radius:0;padding:0 9px 0 12px;}
QPushButton#openMore {border-left:1px solid #E4E5E7;padding:0 2px;border-top-left-radius:0;border-bottom-left-radius:0;}
QPushButton#primary,QPushButton#primaryArrow {background:qlineargradient(x1:0,y1:0,x2:0.1,y2:1,stop:0 #1483F5,stop:1 #0769DB);
 color:white;border:1px solid #0472E3;font-size:14px;min-height:34px;padding:0 14px;font-weight:550;border-radius:11px;}
QPushButton#primary:hover,QPushButton#primaryArrow:hover {background:#0F80EF;}
QPushButton#primary:focus,QPushButton#primaryArrow:focus {border-color:#225DB5;}
QPushButton#primary:pressed,QPushButton#primaryArrow:pressed {background:#035AB8;}
QPushButton#primary:disabled,QPushButton#primaryArrow:disabled {background:#9DBFE7;border-color:#9DBFE7;color:white;}
QPushButton#primaryArrow {border-left:1px solid #52A1F6;padding:0 2px;border-top-left-radius:0;border-bottom-left-radius:0;}
QPushButton#primary[split="true"] {border-top-right-radius:0;border-bottom-right-radius:0;padding:0 12px 0 15px;}
QPushButton::menu-indicator {width:0px;height:0px;}
QFrame#segment {background:#F0F1F3;border-radius:10px;}
QWidget#left QFrame#segment {background:#E8EAEF;}
QFrame#stageSegment {background:#DFE2E7;border-radius:10px;}
QPushButton#candidate {background:#FFFFFF; border:1px solid #E1E5EB; border-radius:8px; padding:0 10px; text-align:left; font-size:12px; color:#333946;}
QPushButton#candidate:hover {background:#EFF6FF; border-color:#ADCDF5;}
QPushButton#candidate:checked {background:#E2EFFF; border-color:#087BFF; color:#0457B4;}
QPushButton#choice {font-size:13px;font-weight:500;color:#525862;background:transparent;border-radius:7px;
 padding:0 4px;min-height:26px;max-height:26px;}
QPushButton#choice:hover {background:rgba(255,255,255,105);color:#222528;}
QPushButton#choice:checked {background:transparent;color:#15171A;border:1px solid transparent;font-weight:600;}
QPushButton#choice:focus {border-color:#80ADDD;}
QPushButton#choice:checked:hover {background:transparent;}
QComboBox,QDoubleSpinBox,QLineEdit,QSpinBox {border:1px solid transparent;border-radius:8px;background:#F2F3F5;padding:0 9px;min-height:30px;max-height:30px;font-size:13px;}
QComboBox:hover,QLineEdit:hover,QDoubleSpinBox:hover,QSpinBox:hover {background:#EAECF0;}
QComboBox:focus,QDoubleSpinBox:focus,QLineEdit:focus,QSpinBox:focus {border-color:#3796F9;background:#FFFFFF;}
QComboBox:disabled,QDoubleSpinBox:disabled,QLineEdit:disabled,QSpinBox:disabled {color:#959DA7;background:#F7F8F9;}
QComboBox QLineEdit,QComboBox QLineEdit:hover,QComboBox QLineEdit:focus {background:transparent;border:none;padding:0;min-height:0;}
QComboBox {padding:0 4px 0 10px;}
QComboBox::drop-down {border:none;subcontrol-origin:padding;subcontrol-position:center right;width:23px;}
QComboBox::down-arrow {image:url("@ASSETS@/down.svg");width:14px;height:14px;}
QComboBox#scheme {font-weight:600;color:#085AB5;background:#E8F2FF;min-height:35px;max-height:35px;font-size:14px;border-radius:10px;}
QComboBox#scheme:hover {background:#DFEDFF;}
QComboBox#bare {border:0;background:transparent;font-size:12px;color:#3E4754;padding:0 4px 0 7px;min-height:27px;}
QComboBox#bare:hover {background:#DFE3EA;}
QLineEdit#search {background:#EAECF0;padding:0 5px;}
QLineEdit#search:focus {background:white;}
QComboBox QAbstractItemView {border:1px solid #DBDEE6;background:white;color:#1F2023;selection-background-color:#E6F1FF;selection-color:#005FBF;padding:4px;}
QComboBox QAbstractItemView::item {min-height:29px;padding:2px 6px;}
QCheckBox {background:transparent;spacing:8px;font-size:13px;min-height:24px;}
QCheckBox:disabled {color:#9298A0;}
QCheckBox::indicator {width:14px;height:14px;border-radius:5px;border:1px solid #B4BBC5;background:white;}
QCheckBox::indicator:hover {border-color:#1174DF;}
QCheckBox::indicator:checked {background:#0A76E8;border-color:#0A76E8;image:url("@ASSETS@/check.svg");}
QCheckBox::indicator:disabled {border-color:#C9CED9;background:#E8EBEF;}
QCheckBox:focus, QCheckBox:hover:enabled {color:#075DBD;}
QScrollArea,QListView,QAbstractScrollArea {background:transparent;border:none;}
QScrollBar:vertical {background:transparent;width:9px;margin:0 2px;}
QScrollBar::handle:vertical {background:rgba(60,68,80,49);min-height:32px;border-radius:2px;}
QScrollBar::handle:hover {background:#9DA4AF;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QScrollBar:horizontal {background:transparent;height:9px;margin:2px 0;}
QScrollBar::handle:horizontal {background:rgba(60,68,80,49);min-width:32px;border-radius:2px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QMenu {background:white;border:1px solid #DDE1E7;border-radius:10px;padding:6px;font-size:13px;}
QMenu::item {border-radius:6px;padding:7px 25px 7px 13px;margin:1px;}
QMenu::item:selected {background:#E4F0FF;color:#005BBF;}
QMenu::item:disabled {color:#929AA5;}
QMenu::separator {height:1px;background:#E4E7EB;margin:5px;}
QToolTip {border:1px solid #D7DCE7;border-radius:5px;background:#fff;padding:6px;color:#303640;font-size:12px;}
QProgressBar {background:#E6E7EA;border:0;border-radius:1px;}
QProgressBar::chunk {background:#147EF4;border:0;}
QSplitter::handle {background:#DCDFE4;}
QSplitter::handle:hover {background:#7BB9F9;}
QTextBrowser,QPlainTextEdit,QTextEdit {border:1px solid #E2E5EA;border-radius:9px;padding:9px;background:#FAFBFC;}
"""
