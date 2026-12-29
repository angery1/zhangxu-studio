"""方案库。预览使用通用示例和真实规则，不读取当前稿件的段落。"""

from PyQt6.QtCore import Qt, QRect, QSize, QRectF
from PyQt6.QtPdf import QPdfDocument
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QListWidget,
    QListWidgetItem,
    QFrame,
    QScrollArea,
    QStackedWidget,
    QStyledItemDelegate,
    QStyle,
    QWidget,
)
from .themes import skin, tone
from .presets import (
    LABELS,
    HEADINGS,
    BUILTINS,
    DEFAULT,
    ENGINEERING,
    ENGINEERING_MATH,
    MANUAL,
    LIGHT,
    ALIGNS,
    LINE,
    COLORS,
    DESCRIPTIONS,
    pretty_size,
)
from .visual import A, SUB, SP, Segment, box, label, button, line, setname, glyph, icon, ui_font
from .navigation import draw_text, fill_round
from .visual import ASSETS, ALIGN, INK, TINT, pixmap, ElidedLabel
from .specimens import typeface, typeset_text

SAMPLES = {
    "title": "观测系统设计",
    "body": "各站点按统一时钟采样。",
    "figcap": "图 1  观测区域",
    "tabcap": "表 1  仿真参数",
    "cell": "采样间隔",
    "ref_head": "参考文献",
    "ref": "[1] 期刊论文",
    "abstract_head": "摘要",
    "abstract": "本文给出建模方法。",
    "keywords": "关键词   观测",
    "appendix": "附录 A",
}
for n, text in enumerate(
    ("系统概述", "数据采集", "观测模型", "参数校准", "采样窗口", "误差范围", "信号", "参数", "结果"), 1
):
    SAMPLES["h" + str(n)] = ".".join("1" * n) + "  " + text


def rule_info(rule):
    unit = (
        f"{rule.line:g} 倍"
        if rule.line_mode == "auto"
        else "保留行距"
        if rule.line_mode == "keep"
        else f"{LINE[rule.line_mode]} {rule.line:g} 磅"
    )
    face = f"{rule.cn or '原字体'}  ·  {pretty_size(rule.size).replace(' · ', ' ')}"
    if rule.bold == "on":
        face += "  ·  加粗"
    style = f"{ALIGNS[rule.align]}  ·  {unit}  ·  {COLORS.get(rule.color, '#' + rule.color)}"
    return face, style


class RuleRow(QWidget):
    def __init__(self, key, rule):
        super().__init__()
        self.key, self.rule = key, rule
        self.setFixedHeight(60)
        self.setSizePolicy(SP.Ignored, SP.Fixed)
        self.desc = rule_info(rule)
        space = "  ".join(
            text + f"{getattr(rule, k):g}" + (" 行" if getattr(rule, k + "_unit") == "line" else " 磅")
            for k, text in (("before", "段前"), ("after", "段后"))
        )
        indent = "保留缩进" if rule.indent is None else f"首行 {rule.indent:g} 字符"
        extras = [
            i
            for i, b in [
                ("与下段同页", rule.next),
                ("段中不分页", rule.keep_lines),
                ("段前分页", rule.break_before),
            ]
            if b
        ]
        info = "\n".join(
            [LABELS[key], *self.desc, rule.en or "保留西文", space + "  " + indent, "  ".join(extras)]
        ).strip()
        if not rule.enabled:
            info = LABELS[key] + " · 保留原稿"
        self.setToolTip(info)
        self.setAccessibleName(info)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        p.fillRect(self.rect(), QColor("#F7F8FC" if self.underMouse() else "#FFFFFF"))
        p.setPen(QPen(QColor(tone("#E9ECF2", "line")), 1))
        p.drawLine(8, 59, w - 8, 59)
        rule = self.rule
        left = 90 if w > 435 else 82
        color = QColor("#" + rule.color) if rule.color not in ("auto", "keep") else QColor("#151B2D")
        draw_text(p, QRect(13, 0, left - 12, 59), LABELS[self.key], 12, SUB, 500)
        right = min(238, max(178, int(w * 0.44)))
        if not rule.enabled:
            draw_text(p, QRect(left, 0, w - left - 18, 59), "保留原稿", 13, "#828BA0")
            return
        face = ui_font(
            int(max(14, min(23, round(rule.size * 1.31)))),
            700 if rule.bold == "on" else 400,
            rule.cn or "宋体",
        )
        face.setItalic(rule.italic == "on")
        draw_text(p, QRect(left, 0, w - left - right - 8, 59), SAMPLES[self.key], 15, color.name(), font=face)
        draw_text(p, QRect(w - right, 8, right - 10, 21), self.desc[0], 12, "#343E52", 500)
        draw_text(p, QRect(w - right, 29, right - 10, 21), self.desc[1], 12, SUB)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()


DEMOS = {DEFAULT: "typeset", ENGINEERING: "engineering", LIGHT: "headings", MANUAL: "original"}


class SchemeChoice(QStyledItemDelegate):
    """以文字和符号同时区分方案，离线绘制选择状态。"""

    def paint(self, p, option, index):
        name = index.data(Qt.ItemDataRole.UserRole)
        if not name:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(1, 1, -1, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            fill_round(p, r, TINT if selected else "#EDEFF2", 10)
        symbol, color, bg, note = {
            DEFAULT: ("book", "#146CDB", "#E4EEFF", "学术论文与参考文献"),
            ENGINEERING: ("tune", "#087962", "#DEF4ED", "图表、目录与混合分节"),
            ENGINEERING_MATH: ("formula", "#1963A1", "#DDECFF", "图题、表题与公式编号"),
            LIGHT: ("tree", "#7756B6", "#EFE9FF", "只处理多级标题"),
            MANUAL: ("edit", "#966026", "#FBEDDC", "从原格式开始"),
        }.get(name, ("stack", SUB, "#E9ECF0", "导入的方案" if name.startswith("旧版 · ") else "自定义样式"))
        x = r.x() + 10
        y = r.center().y()
        fill_round(p, QRect(x, y - 17, 34, 34), "#FFFFFF" if selected else bg, 10)
        p.drawPixmap(x + 8, y - 9, pixmap(symbol, color, 18))
        x += 44
        width = r.right() - x - 5
        draw_text(
            p,
            QRect(x, y - 22, width, 24),
            name.removeprefix("旧版 · "),
            14,
            "#055DBF" if selected else INK,
            600,
        )
        draw_text(p, QRect(x, y + 2, width, 20), note, 11, "#395B80" if selected else SUB)
        p.restore()


class SampleSheet(QFrame):
    """只解析应用中随附的通用 Word 样页。只保留当前页面的一张小图。"""

    def __init__(self):
        super().__init__()
        self.setObjectName("well")
        self.setAccessibleName("内置示例分页")
        self.setSizePolicy(SP.Ignored, SP.Expanding)
        self.doc = QPdfDocument(self)
        self.cache = None
        self.key = None
        self.at = 0
        content = box(self, True, (8, 9, 8, 6))
        content.addStretch()
        controls = box(gap=4)
        controls.addStretch()
        self.prev = button("", "left", "上一张内置样页", size=14, width=25)
        self.next = button("", "right", "下一张内置样页", size=14, width=25)
        self.prev.clicked.connect(lambda: self.turn(-1))
        self.next.clicked.connect(lambda: self.turn(1))
        self.position = label("", "small")
        controls.addWidget(self.prev)
        controls.addWidget(self.position)
        controls.addWidget(self.next)
        controls.addStretch()
        content.addLayout(controls)

    def load(self, name):
        self.doc.close()
        self.cache = self.key = None
        self.at = 0
        stem = DEMOS.get(name)
        if not stem or self.doc.load(str(ASSETS / (stem + ".pdf"))) != QPdfDocument.Error.None_:
            return False
        self.turn(0)
        return bool(self.doc.pageCount())

    def turn(self, delta):
        n = self.doc.pageCount()
        if not n:
            return
        self.at = min(n - 1, max(0, self.at + delta))
        self.prev.setEnabled(self.at > 0)
        self.next.setEnabled(self.at + 1 < n)
        self.position.setText(f"样页   {self.at + 1} / {n}")
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.doc.pageCount():
            return
        size = self.doc.pagePointSize(self.at)
        if size.isEmpty():
            return
        scale = min((self.width() - 28) / size.width(), (self.height() - 60) / size.height())
        if scale <= 0:
            return
        w, h = round(size.width() * scale), round(size.height() * scale)
        rect = QRectF(round((self.width() - w) / 2), round((self.height() - 36 - h) / 2), w, h)
        key = (self.at, w, h, self.devicePixelRatioF())
        if self.key != key:
            self.key = key
            dpr = min(3, self.devicePixelRatioF() * 1.55)
            self.cache = self.doc.render(self.at, QSize(max(1, round(w * dpr)), max(1, round(h * dpr))))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for pad, alpha in ((6, 3), (4, 5), (2, 8), (1, 12)):
            p.fillRect(rect.adjusted(-pad, -pad + 1, pad, pad + 2), QColor(21, 39, 64, alpha))
        p.fillRect(rect, QColor("white"))
        p.drawImage(rect, self.cache)


class StyleFact(QWidget):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.rule = None
        self.setSizePolicy(SP.Ignored, SP.Fixed)
        self.setFixedHeight(90)

    def bind(self, profile):
        self.rule = profile.rules[self.key]
        info = " · ".join(rule_info(self.rule)) if self.rule.enabled else "保留原样"
        self.setAccessibleName(LABELS[self.key] + " · " + info)
        self.setToolTip(self.accessibleName())
        self.update()

    def paintEvent(self, event):
        r = self.rule
        if not r:
            return
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("white"))
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        typeset_text(
            p, QRectF(0, 5, self.width(), 19), LABELS[self.key], ui_font(12, 500), SUB, ALIGN.AlignLeft
        )
        if r.enabled:
            ink = "#" + r.color if r.color not in ("auto", "keep") else INK
            font = typeface(
                r.cn, r.en, int(max(16, min(25, r.size * 1.38))), r.bold == "on", r.italic == "on"
            )
            typeset_text(p, QRectF(0, 22, self.width(), 34), SAMPLES[self.key], font, ink, ALIGN.AlignLeft)
            parts = rule_info(r)
            desc = f"{r.cn or '原字体'}  ·  {pretty_size(r.size)}  ·  {parts[1].split('  ·  ')[1]}"
            typeset_text(p, QRectF(0, 55, self.width(), 21), desc, ui_font(12), SUB, ALIGN.AlignLeft)
        else:
            typeset_text(
                p, QRectF(0, 32, self.width(), 30), "沿用原稿", ui_font(16, 500), INK, ALIGN.AlignLeft
            )
        p.setPen(QColor(tone("#EBEDF1", "line")))
        p.drawLine(0, 88, self.width(), 88)


class ProfileLibrary(QDialog):
    def __init__(self, parent, cfg, current):
        super().__init__(parent)
        self.setWindowTitle("方案库")
        self.setMinimumSize(707, 461)
        self.resize(min(954, parent.width() - 42), min(708, parent.height() - 44))
        self.cfg = cfg
        self.current = current
        self.pick = ""
        layout = box(self, True)
        hd = box(margin=(21, 14, 19, 13), gap=9)
        hd.addWidget(glyph("library", A, 20))
        hd.addWidget(label("排版方案库", "title"))
        hd.addWidget(label("单击预览，双击应用", "caption"))
        hd.addStretch()
        self.new = button(" 新建模板", "plus", "按步骤设置页面、标题、正文和图表    Ctrl+N", "flat", 16)
        self.new.clicked.connect(self.accept)
        hd.addWidget(self.new)
        self.learn = button(" 从样稿提取样式", "tray", "从合格的 DOCX 采集排版规则", "flat", 16)
        self.learn.clicked.connect(self._learn)
        hd.addWidget(self.learn)
        layout.addLayout(hd)
        layout.addWidget(line())
        body = box()
        side = setname(QFrame(), "profileSide")
        skin(side, "QFrame#profileSide{background:#F7F8FA;border-right:1px solid #E4E6EA;}")
        side.setFixedWidth(235 if self.width() > 806 else 197)
        column = box(side, True, (12, 16, 12, 12), 11)
        self.groups = Segment([("builtin", "内置"), ("my", "我的"), ("old", "旧版")])
        self.groups.changed.connect(self.filter)
        column.addWidget(self.groups)
        self.names = QListWidget()
        self.names.setFrameShape(QFrame.Shape.NoFrame)
        self.names.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.names.setAccessibleName("可用方案")
        self.names.setItemDelegate(SchemeChoice(self.names))
        self.names.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.names.setSpacing(2)
        self.names.currentItemChanged.connect(self._preview)
        self.names.itemDoubleClicked.connect(lambda *_: self._apply())
        column.addWidget(self.names, 1)
        note = label("当前使用", "small")
        column.addWidget(note)
        self.current_text = ElidedLabel(current.name, "accent")
        column.addWidget(self.current_text)
        body.addWidget(side)
        preview = box(vertical=True, margin=(18, 15, 18, 12), gap=8)
        bar = box(gap=8)
        self.title = ElidedLabel("", "count")
        self.title.setSizePolicy(SP.Ignored, SP.Preferred)
        bar.addWidget(self.title, 1)
        self.tag = label("", "dimPill")
        bar.addWidget(self.tag)
        self.tabs = Segment([("page", "样页"), ("rules", "样式明细")])
        self.tabs.setFixedWidth(158)
        self.tabs.changed.connect(self._view_mode)
        self.tabs.changed.connect(lambda key: setattr(self, "prefer_rules", key == "rules"))
        bar.addWidget(self.tabs)
        preview.addLayout(bar)
        self.description = label("", "caption")
        self.description.setWordWrap(True)
        self.description.setSizePolicy(SP.Ignored, SP.Preferred)
        preview.addWidget(self.description)
        preview.addSpacing(4)
        self.views = QStackedWidget()
        self.overview = QWidget()
        overview = box(self.overview, gap=21)
        self.sheet = SampleSheet()
        overview.addWidget(self.sheet, 11)
        facts = QScrollArea()
        facts.setWidgetResizable(True)
        facts.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        facts.setFrameShape(QFrame.Shape.NoFrame)
        facts.setSizePolicy(SP.Ignored, SP.Preferred)
        paper = setname(QWidget(), "panel")
        column = box(paper, True, (1, 0, 7, 3), gap=0)
        self.facts = []
        for key in ("h1", "body", "h6", "figcap"):
            fact = StyleFact(key)
            column.addWidget(fact)
            self.facts.append(fact)
        self.behaviour = label("", "caption")
        self.behaviour.setSizePolicy(SP.Ignored, SP.Preferred)
        self.behaviour.setWordWrap(True)
        column.addSpacing(13)
        column.addWidget(self.behaviour)
        column.addStretch()
        facts.setWidget(paper)
        overview.addWidget(facts, 10)
        self.views.addWidget(self.overview)
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.panel.setFrameShape(QFrame.Shape.NoFrame)
        skin(self.panel, "QScrollArea {background:white;border:none;}")
        self.views.addWidget(self.panel)
        self.empty = setname(QFrame(), "well")
        empty = box(self.empty, True, margin=16, gap=12)
        empty.addStretch()
        empty.addWidget(glyph("stack", A, 31), 0, ALIGN.AlignCenter)
        empty.addWidget(label("把常用的排版格式存到这里", "bold"), 0, ALIGN.AlignCenter)
        take = button(" 从样稿提取", "tray", kind="link", color=A)
        take.clicked.connect(self._learn)
        empty.addWidget(take, 0, ALIGN.AlignCenter)
        empty.addStretch()
        self.views.addWidget(self.empty)
        preview.addWidget(self.views, 1)
        self.page = label("", "small")
        self.page.setWordWrap(True)
        self.page.setSizePolicy(SP.Ignored, SP.Preferred)
        preview.addWidget(self.page)
        body.addLayout(preview, 1)
        layout.addLayout(body, 1)
        layout.addWidget(line())
        foot = box(margin=(19, 12, 19, 14), gap=9)
        self.hint = ElidedLabel("", "small")
        foot.addWidget(self.hint, 6)
        foot.addStretch()
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.apply = button("应用方案", kind="primary")
        self.apply.setDefault(True)
        self.apply.clicked.connect(self._apply)
        foot.addWidget(self.apply)
        layout.addLayout(foot)
        self.filter("builtin" if current.name in BUILTINS else "my" if current.name in cfg.custom else "old")

    def filter(self, group):
        self.groups.set(group)
        self.names.clear()
        data = {
            "builtin": BUILTINS,
            "my": tuple(self.cfg.custom),
            "old": tuple(name for name in self.cfg.builtins if name not in BUILTINS),
        }[group]
        for name in data:
            symbol = {DEFAULT: "file", ENGINEERING: "tune", MANUAL: "edit"}.get(
                name, "tree" if name in BUILTINS else "stack"
            )
            row = QListWidgetItem(icon(symbol, A, 17), name.removeprefix("旧版 · "))
            row.setSizeHint(QSize(125, 61))
            row.setData(Qt.ItemDataRole.UserRole, name)
            row.setToolTip(name)
            self.names.addItem(row)
        if data:
            self.names.setCurrentRow(data.index(self.current.name) if self.current.name in data else 0)
        else:
            self._preview(None)

    def _view_mode(self, key):
        self.tabs.set(key)
        self.views.setCurrentIndex(0 if key == "page" else 1)
        self.hint.setText(
            "内置示例的 Word 分页，可用箭头翻页。"
            if key == "page"
            else "将鼠标移到样式上可查看间距、缩进和分页设置。"
        )

    def _preview(self, item, *_):
        name = item.data(Qt.ItemDataRole.UserRole) if item else ""
        self.apply.setEnabled(bool(name))
        if not name:
            self.views.setCurrentIndex(2)
            self.hint.setText("样式保存在本机。")
            self.tabs.hide()
            self.title.setText("还没有保存的方案")
            self.description.setText(
                "调整好样式后，按 Ctrl + Shift + S 保存。也可以从一份排版合格的文稿中提取。"
            )
            self.tag.hide()
            self.page.clear()
            return
        p = self.cfg.profiles[name]
        self.title.setText(name)
        self.title.setToolTip(name)
        show_sample = self.sheet.load(name)
        self.tabs.setVisible(show_sample)
        self._view_mode("page" if show_sample and not getattr(self, "prefer_rules", False) else "rules")
        for fact in self.facts:
            fact.bind(p)
        self.tag.setText(f"启用 {sum(r.enabled for r in p.rules.values())} 类")
        self.tag.show()
        self.description.setText(
            DESCRIPTIONS.get(name, "按已保存的样式排版。未启用的类别沿用原稿，逐段调整会保留。")
        )
        page = setname(QWidget(), "panel")
        rows = box(page, True)
        for key in (
            "body",
            "h1",
            "h2",
            "h3",
            "h4",
            "figcap",
            "tabcap",
            "cell",
            "title",
            *list(HEADINGS)[4:],
            "abstract_head",
            "abstract",
            "keywords",
            "ref_head",
            "ref",
            "appendix",
        ):
            rows.addWidget(RuleRow(key, p.rules[key]))
        rows.addStretch()
        self.panel.setWidget(page)
        self.panel.verticalScrollBar().setValue(0)
        s = p.settings
        actions = [
            txt
            for key, txt in (
                ("equation_number_right", "公式居中，编号靠右"),
                ("fit_objects", "宽图表适应版心"),
                ("keep_small", "短表与说明同页" if s.keep_table_notes else "短表尽量同页"),
                ("rotate_margins", "横页交换边距"),
                ("repeat_header", "跨页重复表头"),
                ("sync_pages", "核对引用页码"),
                ("heading_outline", "同步标题大纲"),
            )
            if getattr(s, key)
        ]
        self.behaviour.setText(
            "\n".join("   ·   ".join(actions[i : i + 2]) for i in range(0, min(4, len(actions)), 2))
            if actions
            else "其余内容按原稿保留。"
        )
        limits = (
            f"页边距（厘米）  上 {s.top:g}   下 {s.bottom:g}   左 {s.left:g}   右 {s.right:g}"
            if s.margins
            else "页边距沿用原稿"
        )
        if name == ENGINEERING:
            limits += "。四至九级采用小四宋体加粗，可按项目要求调整。"
        self.page.setText(limits)
        self.page.setToolTip(limits)
        self.behaviour.parentWidget().layout().activate()
        self.apply.setText(
            "恢复方案默认值" if name == self.current.name and self.current != p else "应用方案"
        )

    def _apply(self):
        if self.names.currentItem():
            self.pick = self.names.currentItem().data(Qt.ItemDataRole.UserRole)
            self.accept()

    def _learn(self):
        self.pick = None
        self.accept()
