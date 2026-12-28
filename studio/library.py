"""方案库。预览使用通用示例和真实规则，不读取当前稿件的段落。"""

from PyQt6.QtCore import Qt, QRect, QSize
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QListWidget,
    QListWidgetItem,
    QFrame,
    QScrollArea,
    QWidget,
)
from .presets import (
    LABELS,
    HEADINGS,
    BUILTINS,
    DEFAULT,
    ENGINEERING,
    MANUAL,
    ALIGNS,
    LINE,
    COLORS,
    DESCRIPTIONS,
    pretty_size,
)
from .visual import A, SUB, SP, Segment, box, label, button, line, setname, glyph, icon, ui_font
from .navigation import draw_text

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
        p.setPen(QPen(QColor("#E9ECF2"), 1))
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
            int(max(14, min(23, round(rule.size * 1.31)))), 700 if rule.bold == "on" else 400, rule.cn or "宋体"
        )
        face.setItalic(rule.italic == "on")
        draw_text(p, QRect(left, 0, w - left - right - 8, 59), SAMPLES[self.key], 15, color.name(), font=face)
        draw_text(p, QRect(w - right, 8, right - 10, 21), self.desc[0], 12, "#343E52", 500)
        draw_text(p, QRect(w - right, 29, right - 10, 21), self.desc[1], 12, SUB)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()


class ProfileLibrary(QDialog):
    def __init__(self, parent, cfg, current):
        super().__init__(parent)
        self.setWindowTitle("方案库")
        self.setMinimumSize(707, 461)
        self.resize(min(872, parent.width() - 42), min(673, parent.height() - 44))
        self.cfg = cfg
        self.current = current
        self.pick = ""
        layout = box(self, True)
        hd = box(margin=(21, 14, 19, 13), gap=9)
        hd.addWidget(glyph("library", A, 20))
        hd.addWidget(label("排版方案库", "title"))
        hd.addWidget(label("选择后预览，应用后可撤销", "caption"))
        hd.addStretch()
        self.learn = button(" 从样稿提取样式", "tray", "从合格的 DOCX 采集排版规则", "flat", 16)
        self.learn.clicked.connect(self._learn)
        hd.addWidget(self.learn)
        layout.addLayout(hd)
        layout.addWidget(line())
        body = box()
        side = setname(QFrame(), "profileSide")
        side.setStyleSheet("QFrame#profileSide{background:#F8F9FC;border-right:1px solid #E1E5ED;}")
        side.setFixedWidth(225 if self.width() > 790 else 200)
        column = box(side, True, (12, 16, 12, 12), 11)
        self.groups = Segment([("builtin", "内置"), ("my", "我的"), ("old", "旧版")])
        self.groups.changed.connect(self.filter)
        column.addWidget(self.groups)
        self.names = QListWidget()
        self.names.setFrameShape(QFrame.Shape.NoFrame)
        self.names.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.names.setAccessibleName("可用方案")
        self.names.setStyleSheet("""
        QListWidget{background:transparent;border:0;font-size:14px;outline:0;}
        QListWidget::item{border-radius:8px;padding:0 8px;border:1px solid transparent;}
        QListWidget::item:hover{background:#EDEFF6;}
        QListWidget::item:selected{background:white;border-color:#C9CDF8;color:#4449BA;font-weight:600;}
        """)
        self.names.setSpacing(2)
        self.names.currentItemChanged.connect(self._preview)
        self.names.itemDoubleClicked.connect(lambda *_: self._apply())
        column.addWidget(self.names, 1)
        note = label("当前使用", "small")
        column.addWidget(note)
        self.current_text = label(current.name, "accent")
        self.current_text.setSizePolicy(SP.Ignored, SP.Preferred)
        self.current_text.setWordWrap(True)
        column.addWidget(self.current_text)
        body.addWidget(side)
        preview = box(vertical=True, margin=(18, 15, 18, 12), gap=8)
        bar = box(gap=8)
        self.title = label("", "count")
        self.title.setSizePolicy(SP.Ignored, SP.Preferred)
        bar.addWidget(self.title, 1)
        self.tag = label("", "dimPill")
        bar.addWidget(self.tag)
        preview.addLayout(bar)
        self.description = label("", "caption")
        self.description.setWordWrap(True)
        self.description.setSizePolicy(SP.Ignored, SP.Preferred)
        preview.addWidget(self.description)
        preview.addWidget(line())
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.panel.setFrameShape(QFrame.Shape.NoFrame)
        self.panel.setStyleSheet("QScrollArea {background:white;border:none;}")
        preview.addWidget(self.panel, 1)
        self.page = label("", "small")
        self.page.setWordWrap(True)
        self.page.setSizePolicy(SP.Ignored, SP.Preferred)
        preview.addWidget(self.page)
        body.addLayout(preview, 1)
        layout.addLayout(body, 1)
        layout.addWidget(line())
        foot = box(margin=(19, 12, 19, 14), gap=9)
        foot.addWidget(label("示意文字仅展示字形，悬停可查看详细数值。", "small"))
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
            row.setSizeHint(QSize(125, 43))
            row.setData(Qt.ItemDataRole.UserRole, name)
            row.setToolTip(name)
            self.names.addItem(row)
        if data:
            self.names.setCurrentRow(data.index(self.current.name) if self.current.name in data else 0)
        else:
            self._preview(None)

    def _preview(self, item, *_):
        name = item.data(Qt.ItemDataRole.UserRole) if item else ""
        self.apply.setEnabled(bool(name))
        self.panel.setVisible(bool(name))
        if not name:
            self.title.setText("还没有保存的方案")
            self.description.setText("调整好样式后，按 Ctrl + Shift + S 保存。也可以从一份排版合格的文稿中提取。")
            self.tag.hide()
            self.page.clear()
            return
        p = self.cfg.profiles[name]
        self.title.setText(name)
        self.title.setToolTip(name)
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
        limits = (
            f"页边距（厘米）  上 {s.top:g}   下 {s.bottom:g}   左 {s.left:g}   右 {s.right:g}"
            if s.margins
            else "页边距沿用原稿"
        )
        if name == ENGINEERING:
            limits += "。四至九级采用小四宋体加粗，可按项目要求调整。"
        self.page.setText(limits)
        self.apply.setText("恢复方案默认值" if name == self.current.name and self.current != p else "应用方案")

    def _apply(self):
        if self.names.currentItem():
            self.pick = self.names.currentItem().data(Qt.ItemDataRole.UserRole)
            self.accept()

    def _learn(self):
        self.pick = None
        self.accept()
