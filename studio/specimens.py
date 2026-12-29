"""在内存里画样式与版心示意，文稿摘录不会写入方案或偏好。"""

from __future__ import annotations
import re
from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QFrame

from .presets import Rule, TNR, LABELS, HEADINGS, LINE, COLORS, MARGINS
from .visual import CheckRow, ui_font, SUB, ALIGN, INK


def typeface(cn, en, size, bold=False, italic=False):
    f = ui_font(size, 700 if bold else 400, cn or "宋体")
    f.setFamilies(list(dict.fromkeys([en or TNR, cn or "宋体"])))
    f.setItalic(italic)
    return f


def typeset_text(p, rect, text, font, tone=INK, align=ALIGN.AlignCenter):
    p.setPen(QColor(tone))
    p.setFont(font)
    fm = QFontMetrics(font)
    s = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(0, round(rect.width()) - 2))
    p.drawText(rect, align | ALIGN.AlignVCenter, s)


class TableOption(CheckRow):
    """选中三线表后即刻展示边框示意，无须等 Word 分页。"""

    def __init__(self, text):
        super().__init__(text)
        self.setMinimumHeight(33)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.width() < self.fontMetrics().horizontalAdvance(self.text()) + 100:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() - 60, (self.height() - 23) / 2)
        on = self.isChecked()
        if not on:
            p.setPen(QPen(QColor("#A5ADBB"), 0.9))
            for x in (0, 18, 36, 54):
                p.drawLine(x, 0, x, 23)
            for y in (0, 8, 16, 23):
                p.drawLine(0, y, 54, y)
        else:
            p.setPen(QPen(QColor(INK), 1.6))
            for y in (0, 23):
                p.drawLine(0, y, 54, y)
            p.setPen(QPen(QColor(INK), 0.9))
            p.drawLine(0, 8, 54, 8)
        for y in (4, 12, 19):
            p.setPen(QPen(QColor(SUB if y == 4 else "#C3C7CE"), 1.6))
            for x in (4, 22, 40):
                p.drawLine(x, y, x + 10, y)
        p.end()


class TypeSample(QFrame):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(78)
        self.rule = Rule()
        self.role = "body"
        self.captions = {}
        self.excerpt = ""
        self.setAccessibleName("样式字形预览")

    def show_rule(self, key, rule):
        if key != self.role:
            self.excerpt = ""
        self.rule, self.role = rule, key
        self.update()

    def set_excerpt(self, block):
        text = ""
        if block is not None and self.role == block.role:
            text = (
                (block.caption_text or block.display)[:100]
                if block.role in ("figcap", "tabcap")
                else " ".join(block.display[:100].split())
            )
            if block.heading:
                text = re.sub(r"^\d+(?:\.\d+){0,8}[\s.、]+(?=\S)", "", text)
        self.excerpt = text
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w = self.width()
        r = self.rule
        canvas = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#E6E8ED"), 1))
        p.setBrush(QColor("#FCFDFE"))
        p.drawRoundedRect(canvas, 11, 11)
        if not r.enabled:
            typeset_text(p, canvas, "保留原稿中的" + LABELS[self.role] + "格式", ui_font(13), SUB)
            return
        color = QColor("#" + r.color if r.color not in ("auto", "keep") else "#101114")
        if color.lightnessF() > 0.78:
            p.setBrush(QColor("#444851"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(6, 5, w - 12, 41), 7, 7)
        else:
            p.setPen(QPen(QColor("#DEE5ED"), 0.85, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(12, 37.5), QPointF(w - 12, 37.5))
            p.setPen(QPen(QColor("#B7C4D6"), 1))
            for x in [12, w - 12]:
                p.drawLine(QPointF(x, 32), QPointF(x, 40))
        size = max(16, min(27, round(r.size * 1.65)))
        f = typeface(r.cn, r.en, size, r.bold == "on", r.italic == "on")
        if r.tracking is not None:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, r.tracking * size / r.size)
        sample = (
            self.excerpt
            or self.captions.get(self.role)
            or {
                "figcap": "图 1  测试结果",
                "tabcap": "表 1  采样参数",
                "cell": "采样间隔  10 ms",
                "ref": "[1]  参考文献",
                "title": "科研报告",
                "abstract_head": "摘　要",
                "ref_head": "参考文献",
                "keywords": "关键词  Signal",
                "appendix": "附录 A  参数表",
            }.get(self.role, "研究方法  Aa" if self.role in HEADINGS else "正文示例  Aa 123")
        )
        typeset_text(p, QRectF(16, 3, w - 32, 45), sample, f, color)
        line_text = (
            f"{r.line:g} 倍行距"
            if r.line_mode == "auto"
            else "原行距"
            if r.line_mode == "keep"
            else f"{LINE[r.line_mode]} {r.line:g} 磅"
        )
        meta = f"{r.size:g} 磅   ·   {line_text}   ·   {COLORS.get(r.color, '#' + r.color)}"
        if r.tracking is not None:
            meta = f"{r.size:g} 磅   ·   {line_text}   ·   字距 {r.tracking:+g}"
        typeset_text(p, QRectF(8, 48, w - 16, 21), meta, ui_font(11), SUB)


class MarginGuide(QFrame):
    """按文稿实际纸型计算首个横节和竖节的版心。"""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(142)
        self.setAccessibleName("按原纸张预览版心")
        self.sections = []
        self.sheets = []

    def configure(self, widgets, sections=None):
        if sections is not None:
            self.sections = sections
        on = widgets["margins"].isChecked()
        rotate = widgets["rotate_margins"].isChecked()
        adjusted = tuple(widgets[k].value() for k in MARGINS)
        first = {}
        for row in self.sections:
            w, h, *_ = row
            first.setdefault(w > h, row)
        self.sheets = []
        for row in sorted(first.values(), key=lambda r: r[0] > r[1]):
            w, h, t, b, l, r, g = row
            wide = w > h
            if on:
                t, b, l, r = adjusted
                if rotate and wide:
                    t, b, l, r = l, r, t, b
            self.sheets.append((w, h, t, b, l + g, r))
        self.setVisible(bool(self.sheets))
        self.setToolTip(
            "依据文稿中首个对应方向的分节预览。数值为版心宽 × 高（厘米），含装订线占用。镜像页边距、分栏和页眉页脚请以 Word 分页为准。"
        )
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#F4F6F9"))
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        width = self.width() / max(1, len(self.sheets))
        factor = min([min((width - 16) / w, 86 / h) for w, h, *_ in self.sheets] or [1])
        for i, (w, h, t, b, l, r) in enumerate(self.sheets):
            start = width * i
            cx = start + width / 2
            page = QRectF(cx - w * factor / 2, 52 - h * factor / 2, w * factor, h * factor)
            body = page.adjusted(l * factor, t * factor, -r * factor, -b * factor)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(64, 78, 108, 23))
            p.drawRoundedRect(page.adjusted(-1, 1, 1, 2.5), 3, 3)
            p.setBrush(QColor("white"))
            p.setPen(QPen(QColor("#D8DBE2"), 0.7))
            p.drawRoundedRect(page, 2, 2)
            good = w - l - r > 1 and h - t - b > 1
            if good:
                p.setBrush(QColor("#F1F7FF"))
                p.setPen(QPen(QColor("#4594F0"), 0.85, Qt.PenStyle.DashLine))
                p.drawRect(body)
                p.setPen(Qt.PenStyle.NoPen)
                if body.width() > 10:
                    p.setBrush(QColor("#A3BFDD"))
                    x = body.left() + 3
                    y = body.top() + 4
                    while y < body.bottom() - 3:
                        p.drawRoundedRect(
                            QRectF(x, y, (body.width() - 6) * (0.6 if y > body.bottom() - 6 else 1), 1.3),
                            0.65,
                            0.65,
                        )
                        y += 3.5
                text = f"{w - l - r:.2f} × {h - t - b:.2f} cm"
            else:
                text = "页边距过大"
            typeset_text(
                p, QRectF(start, 98, width, 20), "横向版心" if w > h else "竖向版心", ui_font(12, 550)
            )
            typeset_text(p, QRectF(start, 117, width, 18), text, ui_font(11), SUB if good else "#A04F09")
