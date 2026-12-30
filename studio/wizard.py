"""逐步创建独立的模板草稿。预览全用自带短句，只有最后保存才影响当前工作。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import re

from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import QColor, QPainter, QPen, QFontMetricsF, QShortcut, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QWidget,
    QLineEdit,
    QScrollArea,
    QStackedWidget,
    QButtonGroup,
)
from .themes import skin
from .visual import (
    box,
    line,
    label,
    glyph,
    button,
    icon,
    Combo,
    Segment,
    SP,
    setname,
    A,
    GREEN,
    SUB,
    ElidedLabel,
    animation,
    motion_allowed,
    ui_font,
)
from .presets import ENGINEERING, DEFAULT, MANUAL, HEADINGS, LABELS, DESCRIPTIONS, from_data
from .specimens import typeface
from .library import RuleRow, rule_info
from .inspector import Inspector
from .captions import example

STEPS = (
    ("选择起点", "选择一套基础格式", "可以在不同起点间切换，各自的调整会保留到关闭向导。"),
    ("页面与保护", "设置页面范围", "先确定页边距、目录页码和封面保护。纸张方向与分节沿用原稿。"),
    ("正文与文题", "设定阅读节奏", "可输入“小四”或磅值。字号、行距和首行缩进分别设置。"),
    ("分级标题", "逐级设置标题", "选择要调整的级别。保留中文章号和原有的多级编号。"),
    ("图表与公式", "安排图表和公式", "先控制布局，再设置题注和表内文字。浮动锚点与行内符号受保护。"),
    ("摘要与文献", "补齐其他样式", "逐项设置摘要、关键词、参考文献和附录。不需要的类别可关闭。"),
    ("预览与保存", "为模板命名", "保存后可在方案库复用、从工作台导出 JSON。不会包含原文或逐段决定。"),
)
CHOICES = {
    2: [("body", "正文"), ("title", "文稿标题")],
    3: [(k, k[1:], "", v) for k, v in HEADINGS.items()],
    4: [
        ("object", "图表布局"),
        ("math", "公式"),
        ("figcap", "图题"),
        ("tabcap", "表题"),
        ("cell", "表内文字"),
    ],
    5: [
        ("abstract_head", "摘要标题"),
        ("abstract", "摘要正文"),
        ("keywords", "关键词"),
        ("ref_head", "参考文献标题"),
        ("ref", "参考文献"),
        ("appendix", "附录标题"),
    ],
}


def note(text, kind="caption"):
    widget = label(text, kind)
    widget.setWordWrap(True)
    widget.setSizePolicy(SP.Ignored, SP.Preferred)
    return widget


class Sheet(QFrame):
    """同一页示意同步跟随当前规则。明确不冒充 Word 的分页。"""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(224)
        self.setSizePolicy(SP.Expanding, SP.Expanding)
        self.profile = None
        self.active = ""
        self.tint = 0
        self.fade = animation(self, 670, self._frame)
        self.fade.setStartValue(1.0)
        self.fade.setEndValue(0.16)
        self.setAccessibleName("合成样例的版式预览")

    def _frame(self, fraction):
        self.tint = fraction
        self.update()

    def redraw(self, profile, active):
        self.profile, self.active = profile, active
        self.fade.stop()
        self.tint = 0.12
        if active and self.isVisible() and motion_allowed():
            self.fade.start()
        self.update()

    def paintEvent(self, event):
        if not self.profile:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        scale = min((self.width() - 14) / 460, (self.height() - 16) / 632)
        if scale <= 0:
            return
        p.translate((self.width() - scale * 460) / 2, (self.height() - scale * 632) / 2 - 2)
        p.scale(scale, scale)
        p.setPen(Qt.PenStyle.NoPen)
        for offset, opacity in ((7, 5), (4, 9), (2, 10)):
            p.setBrush(QColor(19, 37, 68, opacity))
            p.drawRoundedRect(QRectF(-offset * 0.46, offset * 0.55, 460 + offset, 632 + offset * 0.32), 4, 4)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(0, 0, 460, 632), 2, 2)
        p.setClipRect(QRectF(4, 4, 452, 623))
        options = self.profile.settings
        left, right, top, bottom = [
            min(141, max(9, getattr(options, key) * 20.1)) if options.margins else 49
            for key in ("left", "right", "top", "bottom")
        ]
        width = 460 - left - right
        y = top
        if self.active == "layout":
            p.setPen(QPen(QColor("#8FC1FC"), 1.4, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(left - 6, top - 5, width + 12, 632 - top - bottom + 10))
        p.setClipRect(QRectF(left - 10, top - 6, width + 20, 632 - top - bottom + 13))

        def highlight(start, h):
            p.fillRect(QRectF(left - 6, start, width + 12, h), QColor(42, 137, 253, int(26 + 35 * self.tint)))

        def para(key, txt):
            nonlocal y
            r = self.profile.rules[key]
            fs = max(11, min(35, r.size * 1.27)) if r.enabled else 14
            font = (
                typeface(r.cn, r.en, round(fs), r.bold == "on", r.italic == "on")
                if r.enabled
                else ui_font(14)
            )
            p.setFont(font)
            fm = QFontMetricsF(font)
            h = (
                r.line * fs
                if r.line_mode == "auto"
                else r.line * 1.22
                if r.line_mode in ("exact", "atLeast")
                else fs * 1.3
            )
            h = max(fs * 1.18, min(54, h)) if r.enabled else 22
            delta = lambda k: (
                min(28, getattr(r, k) * (fs if getattr(r, k + "_unit") == "line" else 1.12))
                if r.enabled
                else 0
            )
            y += delta("before")
            indent = min(width * 0.42, max(0, (r.indent or 0) * fs)) if r.enabled else 0
            if key == self.active:
                highlight(y, h)
            color = (
                "#" + r.color
                if r.enabled and r.color not in ("auto", "keep")
                else "#202326"
                if r.enabled
                else "#80868F"
            )
            p.setPen(QColor(color))
            align = {"center": Qt.AlignmentFlag.AlignHCenter, "right": Qt.AlignmentFlag.AlignRight}.get(
                r.align if r.enabled else "", Qt.AlignmentFlag.AlignLeft
            )
            if align != Qt.AlignmentFlag.AlignLeft:
                indent = 0
            rect = QRectF(left + indent, y, width - indent, h)
            p.drawText(
                rect,
                align | Qt.AlignmentFlag.AlignVCenter,
                fm.elidedText(txt, Qt.TextElideMode.ElideRight, max(1, int(rect.width()))),
            )
            y += h + delta("after")

        def chart():
            nonlocal y
            w = min(width, 246)
            x = {"left": left, "right": left + width - w}.get(options.picture_align, left + (width - w) / 2)
            y += 12
            if self.active == "object":
                highlight(y - 5, 86)
            p.setPen(QPen(QColor("#35393C"), 1.3))
            p.drawLine(QPointF(x, y), QPointF(x, y + 69))
            p.drawLine(QPointF(x, y + 69), QPointF(x + w, y + 69))
            for i, v in enumerate((0.26, 0.51, 0.38, 0.68, 0.57, 0.88, 0.71, 0.92)):
                p.fillRect(
                    QRectF(x + w * (i + 0.32) / 8, y + 69 - 66 * v, w * 0.07, 66 * v), QColor("#3B424A")
                )
            y += 78

        def table():
            nonlocal y
            size = width * 0.92
            x = {"left": left, "right": left + width - size}.get(options.table_align, left + width * 0.04)
            for i, txt in enumerate(
                (
                    "区间            样本数            均值",
                    "窗口 A             48                0.021",
                    "窗口 B             50                0.016",
                )
            ):
                p.setPen(QPen(QColor("#20252A"), 1.7 if not i else 0.85))
                if not options.three_line or i < 2:
                    p.drawLine(QPointF(x, y), QPointF(x + size, y))
                start = y
                para("cell", txt)
                if not options.three_line:
                    p.setPen(QPen(QColor("#20252A"), 0.85))
                    for edge in (x, x + size):
                        p.drawLine(QPointF(edge, start), QPointF(edge, y))
            p.setPen(QPen(QColor("#20252A"), 1.7))
            p.drawLine(QPointF(x, y), QPointF(x + size, y))
            y += 12

        para("title", "时差校正与回放分析")
        if self.active in {k[0] for k in CHOICES[5]}:
            para("abstract_head", "摘  要")
            para("abstract", "基于时间序列分析观测窗口内的残差。")
            para("keywords", "关键词　采样时差　位置校正")
            para("ref_head", "参考文献")
            para("ref", "[1]  工程模拟数据集使用说明 [R]. 2026.")
            para("appendix", "附录 A　记录格式")
            table()
        elif self.active in HEADINGS:
            for i, name in enumerate(
                (
                    "试验条件",
                    "采样设置",
                    "记录窗口",
                    "时间间隔",
                    "计算方法",
                    "边界校验",
                    "分组",
                    "基准",
                    "复核",
                ),
                1,
            ):
                para("h" + str(i), ("一、" if i == 1 else ".".join(["1"] * i) + "   ") + name)
                if i == 2:
                    para("body", "每轮按相同间隔采集一组数据。")
        else:
            para("h1", "二、试验条件")
            para("h2", "2.1  采样设置")
            para("body", "保留起始时标与偏差，分别计算均值。")
            if self.active == "math":
                y += options.equation_before if options.space_equations else 2
                height = min(
                    135, max(36, options.equation_minimum * 1.55, (options.equation_size or 12) * 1.75)
                )
                highlight(y, height)
                p.setFont(
                    typeface("宋体", "Cambria Math", min(30, round((options.equation_size or 12) * 1.55)))
                )
                p.setPen(QColor("#18202B"))
                area = QRectF(left, y, width, height)
                align = {"left": Qt.AlignmentFlag.AlignLeft, "right": Qt.AlignmentFlag.AlignRight}.get(
                    options.equation_align, Qt.AlignmentFlag.AlignHCenter
                )
                if options.equation_number_right:
                    p.drawText(area, Qt.AlignmentFlag.AlignCenter, "Δt = tₖ − tₖ₋₁")
                    p.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "(2-1)")
                else:
                    p.drawText(area, align | Qt.AlignmentFlag.AlignVCenter, "Δt = tₖ − tₖ₋₁    (2-1)")
                y += height + (options.equation_after if options.space_equations else 3)
            if self.active not in ("cell", "tabcap"):
                chart()
                para("figcap", example("figcap", options))
            para("tabcap", example("tabcap", options))
            table()
            para("body", "回放结果与输入样本保持一致。")
        p.setClipping(False)
        p.setFont(ui_font(12))
        p.setPen(QColor("#606872"))
        p.drawText(QRectF(0, 597, 460, 20), Qt.AlignmentFlag.AlignCenter, "1")
        p.end()


class TemplateWizard(QDialog):
    def __init__(self, parent, current, cfg):
        super().__init__(parent)
        self.setWindowTitle("新建排版模板")
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.cfg = cfg
        self.profile = None
        self.step = 0
        self.visited = set()
        self.initial = cfg.profiles.copy()
        custom_now = cfg.profiles.get(current.name) != current
        self.base = "" if custom_now else current.name
        if custom_now:
            self.initial[""] = current
        self.drafts = {}
        self.subsets = {k: v[0][0] for k, v in CHOICES.items()}
        self.minor = {}
        self.bases = {}
        self._setup()
        self._start(self.base)
        self.goto(0)
        self.setMinimumSize(752, 490)
        screen = self.screen().availableGeometry()
        self.resize(min(1112, screen.width() - 36), min(772, screen.height() - 53))

    @property
    def draft(self):
        return self.drafts[self.base]

    def _setup(self):
        main = box(self, True)
        area = box()
        main.addLayout(area, 1)
        rail = setname(QFrame(), "left")
        rail.setFixedWidth(173)
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side = box(rail, True, (12, 23, 12, 18), 6)
        name = box(margin=(9, 0, 0, 13), gap=8)
        name.addWidget(glyph("stack", A, 20))
        name.addWidget(label("新建模板", "title"))
        name.addStretch()
        side.addLayout(name)
        self.nav = []
        for i, (title, _, _) in enumerate(STEPS):
            item = button("", tip=title)
            item.setFixedSize(149, 41)
            item.setCheckable(True)
            skin(
                item,
                "QPushButton{padding:0px;min-height:38px;max-height:38px;border:0;background:transparent;border-radius:10px;} QPushButton:hover{background:#E9EDF3;}QPushButton:checked{background:#E1EEFF;}QPushButton:focus{border:1px solid #7DB7F8;}",
            )
            row = box(item, margin=(10, 0, 7, 0), gap=10)
            n = label(str(i + 1))
            n.setFixedSize(22, 22)
            n.setAlignment(Qt.AlignmentFlag.AlignCenter)
            txt = label(title)
            for x in (n, txt):
                x.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(n)
            row.addWidget(txt, 1)
            side.addWidget(item)
            item.clicked.connect(lambda _, idx=i: self.goto(idx))
            self.nav.append((item, n, txt))
        side.addStretch(1)
        self.based_on = ElidedLabel("", "small")
        self.based_on.setContentsMargins(10, 0, 2, 2)
        side.addWidget(self.based_on)
        area.addWidget(rail)
        center = box(vertical=True, margin=(8, 21, 8, 0), gap=10)
        area.addLayout(center, 5)
        heading = box(vertical=True, margin=(16, 0, 16, 2), gap=6)
        self.title = label("", "title")
        skin(self.title, "font-weight:650;font-size:22px;")
        heading.addWidget(self.title)
        self.desc = note("")
        heading.addWidget(self.desc)
        center.addLayout(heading)
        self.tabs = QStackedWidget()
        self.tabs.setFixedHeight(36)
        tabs = box(margin=(15, 0, 15, 0))
        tabs.addWidget(self.tabs, 1)
        center.addLayout(tabs)
        for i, targets in CHOICES.items():
            if i == 5:
                sub = Combo({k: name for k, name in targets})
                sub.setAccessibleName("要编辑的段落类别")
                sub.activated.connect(lambda _: self.pick(self.minor[5].currentData()))
            else:
                sub = Segment(targets)
                sub.changed.connect(self.pick)
            self.minor[i] = sub
            self.tabs.addWidget(sub)
        self.pages = QStackedWidget()
        center.addWidget(self.pages, 1)
        self.start_page = QScrollArea()
        self.start_page.setFrameShape(QFrame.Shape.NoFrame)
        self.start_page.setWidgetResizable(True)
        self.start_page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        start = setname(QWidget(), "panel")
        self.start_page.setWidget(start)
        self.pages.addWidget(self.start_page)
        start_body = box(start, True, (15, 8, 15, 10), 11)
        self.group = QButtonGroup(self)
        for key, subtitle in [
            (ENGINEERING, "小四宋体，分级黑体标题，黑色题注。"),
            (DEFAULT, "摘要、关键词和参考文献分别设置。"),
            (MANUAL, "保留原有格式，只启用想调整的项目。"),
        ]:
            card = button("", tip=key)
            card.setMinimumWidth(0)
            card.setMaximumWidth(16777215)
            card.setSizePolicy(SP.Ignored, SP.Fixed)
            card.setFixedHeight(78)
            card.setCheckable(True)
            skin(
                card,
                "QPushButton{padding:0px;min-height:76px;max-height:76px;background:#F5F6F8;border:1px solid transparent;border-radius:12px;}QPushButton:hover{background:#EFF1F5;}QPushButton:checked{background:#F0F6FF;border:1px solid #408FF6;} QPushButton:focus{border:1px solid #408FF6;}",
            )
            row = box(card, margin=(16, 10, 16, 10), gap=11)
            content = box(vertical=True, gap=3)
            content.addWidget(label(key if key != MANUAL else "从原稿开始", "bold"))
            content.addWidget(ElidedLabel(subtitle, "caption"))
            row.addLayout(content, 1)
            tick = glyph("check", A, 18)
            row.addWidget(tick)
            for child in card.findChildren(QWidget):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.bases[key] = (card, tick)
            self.group.addButton(card)
            card.clicked.connect(lambda _, k=key: self._start(k))
            start_body.addWidget(card)
        start_body.addSpacing(3)
        start_body.addWidget(label("也可以从现有方案开始", "captionDark"))
        self.other = Combo()
        self.other.setAccessibleName("选择一个现有模板作为起点")
        self.other.addItem("选择现有方案…", None)
        for key, profile in self.initial.items():
            self.other.addItem(("当前调整 · " if not key else "") + profile.name, key)
        self.other.activated.connect(lambda _: self._start(self.other.currentData()))
        start_body.addWidget(self.other)
        start_body.addStretch()
        self.editor = Inspector(wizard=True)
        self.editor.edit.connect(self.edit)
        self.editor.action.connect(self.action)
        self.editor.notify.connect(self.feedback)
        self.editor.roles.hide()
        self.math_page = self._math_panel()
        self.pages.addWidget(self.editor)
        self.finish_page = QWidget()
        last = box(self.finish_page, True, (16, 7, 16, 8), 8)
        last.addWidget(label("模板名称", "bold"))
        self.name = QLineEdit()
        self.name.setClearButtonEnabled(True)
        self.name.setMaxLength(50)
        self.name.setAccessibleName("模板名称")
        self.name.setPlaceholderText("例如  ·  课题组工程报告")
        self.name.textChanged.connect(self.validate)
        self.name.returnPressed.connect(self.finish)
        last.addWidget(self.name)
        self.error = note("", "small")
        last.addWidget(self.error)
        self.overview = note("")
        last.addWidget(self.overview)
        last.addWidget(line())
        self.rules = QScrollArea()
        self.rules.setFrameShape(QFrame.Shape.NoFrame)
        self.rules.setWidgetResizable(True)
        self.rules.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        last.addWidget(self.rules, 1)
        self.pages.addWidget(self.finish_page)
        self.preview = setname(QFrame(), "left")
        self.preview.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.preview.setMinimumWidth(286)
        self.preview.setMaximumWidth(416)
        area.addWidget(self.preview, 4)
        right = box(self.preview, True, (21, 24, 21, 19), 10)
        top = box(gap=5)
        top.addWidget(label("样式预览", "bold"))
        top.addStretch()
        top.addWidget(label("合成示例", "small"))
        right.addLayout(top)
        self.sheet = Sheet()
        right.addWidget(self.sheet, 1)
        self.key_title = ElidedLabel("", "bold")
        self.key_info = note("")
        self.key_info.setMinimumHeight(39)
        right.addWidget(self.key_title)
        right.addWidget(self.key_info)
        main.addWidget(line())
        footer = box(margin=(18, 12, 18, 12), gap=10)
        self.cancel = button("取消", tip="放弃这次草稿   Esc", kind="flat")
        self.cancel.clicked.connect(self.reject)
        footer.addWidget(self.cancel)
        self.progress = ElidedLabel("", "caption")
        footer.addWidget(self.progress, 1)
        self.enlarge = button(" 样式预览", "eye", "查看合成样例    Ctrl+P", "link", 16, A)
        self.enlarge.clicked.connect(self.show_sheet)
        footer.addWidget(self.enlarge)
        self.copy = button("复制到下一级", tip="将当前标题样式复制到下一级，可还原", kind="link")
        self.copy.clicked.connect(self.duplicate)
        footer.addWidget(self.copy)
        self.back = button(" 上一步", "left", "上一步    Alt+←", "flat", 15)
        self.back.clicked.connect(lambda: self.goto(self.step - 1))
        footer.addWidget(self.back)
        self.next = button("下一步 ", "right", "下一步    Alt+→", "primary", 16)
        self.next.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.next.setMinimumWidth(116)
        self.next.clicked.connect(self.advance)
        footer.addWidget(self.next)
        main.addLayout(footer)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.show_sheet)
        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self.goto(max(0, self.step - 1)))
        QShortcut(
            QKeySequence("Alt+Right"), self, activated=lambda: self.goto(min(len(STEPS) - 1, self.step + 1))
        )

    def _math_panel(self):
        self.editor.stack.widget(1).widget().layout().removeWidget(self.editor.equation_section)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = setname(QWidget(), "panel")
        contents = box(page, True, margin=(16, 12, 16, 14), gap=12)
        contents.addWidget(self.editor.equation_section)
        contents.addWidget(line())
        contents.addWidget(label("行内公式与图片符号", "bold"))
        contents.addWidget(self.editor.opts["protect_formula"])
        contents.addWidget(
            note("文字中的图片字母与图片公式随段落保留。遇到固定行距时自动改用最小值，避免上下标被截断。")
        )
        contents.addWidget(line())
        contents.addWidget(label("编号与位置", "bold"))
        contents.addWidget(
            note("不会为公式补图题，也不会把行内字母居中。含复杂域、布局表和浮动锚点的公式沿用原有排版。")
        )
        contents.addStretch()
        scroll.setWidget(page)
        self.editor.stack.addWidget(scroll)
        return scroll

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "preview"):
            self.preview.setVisible(self.width() >= 891)
        if hasattr(self, "enlarge"):
            self.enlarge.setVisible(self.width() < 891)

    def show_sheet(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("样式预览  ·  合成示例")
        geometry = self.screen().availableGeometry()
        dialog.resize(min(603, geometry.width() - 75), min(841, geometry.height() - 78))
        layout = box(dialog, True, (22, 18, 22, 17), gap=11)
        sample = Sheet()
        sample.redraw(self.draft, self.active)
        layout.addWidget(sample, 1)
        row = box(gap=12)
        caption = box(vertical=True, gap=4)
        caption.addWidget(label(self.key_title.full_text, "bold"))
        caption.addWidget(note(self.key_info.text()))
        row.addLayout(caption, 1)
        close = button("返回设置", kind="primary")
        close.clicked.connect(dialog.accept)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()
        dialog.deleteLater()

    def _start(self, key):
        if key is None:
            self.other.choose(self.base)
            return
        self.base = key
        if key not in self.drafts:
            self.drafts[key] = deepcopy(self.initial[key])
        self.group.setExclusive(False)
        for k, (btn, tick) in self.bases.items():
            btn.setChecked(k == key)
            tick.setVisible(k == key)
        self.group.setExclusive(True)
        if key in self.bases:
            self.other.setCurrentIndex(0)
        else:
            self.other.choose(key)
        title = self.draft.name
        self.based_on.setText("基于 " + title)
        if not self.name.isModified():
            self.name.setText(self.cfg.unique("我的" + title if key != MANUAL else "自定义模板"))
        self.editor.load(self.draft)
        self.refresh()

    def goto(self, num):
        if not 0 <= num < len(STEPS):
            return
        old = QApplication.focusWidget()
        if old is not None and self.isAncestorOf(old):
            old.clearFocus()
        self.visited.add(self.step)
        self.step = num
        _, title, hint = STEPS[num]
        self.title.setText(title)
        self.desc.setText(hint)
        self.progress.setText(f"第 {num + 1} 步，共 {len(STEPS)} 步")
        for j, (btn, n, txt) in enumerate(self.nav):
            btn.setChecked(num == j)
            visited = j in self.visited and num != j
            if visited:
                n.setPixmap(icon("check", GREEN, 15).pixmap(15, 15))
            else:
                n.setText(str(j + 1))
            color = A if num == j else SUB
            skin(
                n,
                f"background:{A if num == j else '#E2F4EC' if visited else '#E8EBEF'};color:{'white' if num == j else SUB};border-radius:11px;font-size:12px;font-weight:600;",
            )
            skin(txt, f"color:{color};font-weight:{600 if num == j else 400};font-size:13px")
        self.back.setVisible(num > 0)
        last = num == len(STEPS) - 1
        self.next.setText("保存并选用 " if last else "下一步 ")
        self.next.setToolTip("保存到本机方案库并选用" if last else "下一步    Alt+→")
        self.next.setAccessibleName("保存并选用" if last else "下一步")
        self.next.setIcon(icon("check" if last else "right", "#FFFFFF", 16))
        self.next.setEnabled(True)
        self.tabs.setVisible(num in self.minor)
        self.copy.hide()
        if num == 0:
            self.pages.setCurrentWidget(self.start_page)
        elif last:
            self.pages.setCurrentWidget(self.finish_page)
            self._summary()
            self.validate()
            self.name.setFocus()
            self.name.selectAll()
        else:
            self.pages.setCurrentWidget(self.editor)
            if num in self.minor:
                self.tabs.setCurrentWidget(self.minor[num])
                self.pick(self.subsets[num])
            else:
                self.editor.show_tab("layout")
                self.editor.stack.currentWidget().verticalScrollBar().setValue(0)
        self.refresh()

    def pick(self, key):
        if self.step not in self.minor:
            return
        self.subsets[self.step] = key
        sub = self.minor[self.step]
        if isinstance(sub, Combo):
            sub.choose(key)
        else:
            sub.set(key)
        if key in ("math", "object"):
            if key == "math":
                self.editor.stack.setCurrentWidget(self.math_page)
            else:
                self.editor.show_tab("object")
            self.editor.stack.currentWidget().verticalScrollBar().setValue(0)
        else:
            self.editor.select(key, reveal=True)
            self.editor.role_title.setText("启用" + LABELS[key] + "样式")
        self.copy.setVisible(self.step == 3 and key != "h9")
        self.refresh()

    @property
    def active(self):
        return self.subsets.get(self.step, "layout" if self.step == 1 else "")

    def refresh(self):
        p = self.draft
        mode = self.active
        self.sheet.redraw(p, mode)
        o = p.settings
        if mode in p.rules:
            rule = p.rules[mode]
            self.key_title.setText(LABELS[mode])
            self.key_info.setText(
                "\n".join(rule_info(rule)) if rule.enabled else "保留原稿中的字体和段落格式。"
            )
        elif mode == "layout":
            self.key_title.setText("页边距")
            self.key_info.setText(
                f"上 {o.top:g}   下 {o.bottom:g}   左 {o.left:g}   右 {o.right:g} cm"
                if o.margins
                else "保留各分节原有的页边距。"
            )
        elif mode == "object":
            self.key_title.setText("独立图表")
            self.key_info.setText(
                ("宽图和宽表适应版心。" if o.fit_objects else "保留原有尺寸。")
                + ("采用三线表。" if o.three_line else "保留表格边框。")
                + ("短表与说明尽量同页。" if o.keep_small and o.keep_table_notes else "")
            )
        elif mode == "math":
            self.key_title.setText("独立公式")
            details = []
            if o.equation_number_right:
                details.append("公式居中，已有编号靠右")
            if o.equation_size:
                details.append(f"原生公式 {o.equation_size:g} 磅")
            if o.equation_minimum:
                details.append(f"最小行距 {o.equation_minimum:g} 磅")
            if o.space_equations:
                details.append(f"段前 {o.equation_before:g} 磅，段后 {o.equation_after:g} 磅")
            self.key_info.setText(" · ".join(details) or "保留数学内容与原有编号。")
        else:
            self.key_title.setText(p.name if self.step == 0 else "保存到本机方案库")
            self.key_info.setText(
                DESCRIPTIONS.get(p.name, "可在下一步调整这份模板的副本。")
                if self.step == 0
                else "预览仅演示相对字号与布局。最终分页以 Word 为准。"
            )

    def edit(self, scope, k, v):
        owner = self.draft.settings if scope == "options" else self.draft.rules[scope]
        if scope == "options" and k == "space_equations" and v:
            owner.space_image_equations = False
        setattr(owner, k, v)
        self.refresh()

    def action(self, key):
        role = self.editor.current
        if key == "reset_rule":
            self.draft.rules[role] = deepcopy(self.initial[self.base].rules[role])
            self.feedback("已还原" + LABELS[role])
        elif key == "black":
            for rule in self.draft.rules.values():
                rule.color = "000000"
            self.draft.settings.black_lists = True
            self.feedback("所有启用的文字样式已改为黑色")
        self.editor.load(self.draft)
        self.pick(role)

    def feedback(self, s):
        self.progress.setText(s)

    def duplicate(self):
        if self.step != 3 or self.active == "h9":
            return
        nxt = "h" + str(int(self.active[1:]) + 1)
        self.draft.rules[nxt] = replace(self.draft.rules[self.active])
        self.pick(nxt)
        self.feedback("已复制至" + LABELS[nxt] + "，可用“还原此类样式”复原")

    def _summary(self):
        p = self.draft
        active = sum(r.enabled for r in p.rules.values())
        margins = p.settings
        detail = (
            f"页边距（厘米）上 {margins.top:g}、下 {margins.bottom:g}、左 {margins.left:g}、右 {margins.right:g}"
            if margins.margins
            else "沿用原稿页边距"
        )
        self.overview.setText(f"启用 {active} 类样式   ·   " + detail)
        area = setname(QWidget(), "panel")
        rows = box(area, True)
        for k in (
            "body",
            "title",
            *HEADINGS,
            "figcap",
            "tabcap",
            "cell",
            "abstract_head",
            "abstract",
            "keywords",
            "ref_head",
            "ref",
            "appendix",
        ):
            rows.addWidget(RuleRow(k, p.rules[k]))
        rows.addStretch()
        self.rules.setWidget(area)

    def validate(self, *args):
        if self.step != len(STEPS) - 1:
            return False
        name = self.name.text().strip()
        issue = ""
        if not name:
            issue = "请填写模板名称。"
        elif re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith("."):
            issue = "名称含有文件名不可用的字符，请更换。"
        elif name.casefold() in {n.casefold() for n in self.cfg.profiles}:
            issue = "方案库已有同名模板，请换一个名称。"
        self.error.setText(issue or "模板仅保存在本机，不会覆盖已有方案。")
        skin(self.error, "color:" + ("#B55B00" if issue else SUB))
        self.next.setEnabled(not issue)
        return not issue

    def advance(self):
        if self.step == len(STEPS) - 1:
            self.finish()
        else:
            self.goto(self.step + 1)

    def finish(self):
        if not self.validate():
            return
        try:
            self.profile = from_data(replace(self.draft, name=self.name.text().strip()).data())
        except ValueError as exc:
            self.error.setText(str(exc))
            skin(self.error, "color:#B55B00")
            return
        self.accept()


def create_profile(parent, current, cfg):
    dialog = TemplateWizard(parent, current, cfg)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    result = dialog.profile if accepted else None
    dialog.deleteLater()
    return result
