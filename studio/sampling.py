"""从本机合格样稿建立可复用排版方案。"""

from copy import deepcopy
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QWidget, QCheckBox, QScrollArea, QLineEdit

from .analysis import Learned
from .presets import HEADINGS, LABELS, ALIGNS, Profile, from_data
from .stage import line_description
from .visual import A, ALIGN, ElidedLabel, box, button, glyph, label, line, setname


def describe_sample(rule, evidence):
    fields = []
    if "cn" in evidence:
        fields.append(rule.cn)
    if "en" in evidence:
        fields.append(rule.en)
    if "size" in evidence:
        fields.append(f"{rule.size:g} 磅")
    if "bold" in evidence and rule.bold == "on":
        fields.append("加粗")
    if "italic" in evidence and rule.italic == "on":
        fields.append("斜体")
    typography = fields
    fields = []
    if "align" in evidence:
        fields.append(ALIGNS[rule.align])
    if "line" in evidence:
        fields.append(line_description({"line_mode": rule.line_mode, "line": rule.line}))
    if "indent" in evidence and rule.indent:
        fields.append(f"首行 {rule.indent:g} 字符")
    for k, t in (("before", "段前"), ("after", "段后")):
        if k in evidence:
            unit = "行" if getattr(rule, k + "_unit") == "line" else "磅"
            fields.append(f"{t} {getattr(rule, k):g} {unit}")
    if "color" in evidence and rule.color not in ("auto", "keep"):
        fields.append("#" + rule.color)
    if "next" in evidence and rule.next:
        fields.append("与下段同页")
    if "break_before" in evidence and rule.break_before:
        fields.append("段前分页")
    return ("  ·  ".join(typography) or "沿用当前方案的字体", "  ·  ".join(fields) or "沿用当前方案的段落属性")


class SampleDialog(QDialog):
    """每类可单独选择。对未选中的类型默认不应用规则。"""

    def __init__(self, parent, sample: Learned, base: Profile, suggested: str):
        super().__init__(parent)
        self.setWindowTitle("从 Word 样稿提取样式")
        self.setMinimumSize(595, 438)
        self.resize(min(735, parent.width() - 44), min(660, max(475, parent.height() - 45)))
        self.sample, self.base = sample, base
        self.checks = {}
        layout = box(self, True, 21, 11)
        title = box(gap=9)
        title.addWidget(glyph("tray", A, 21))
        title.addWidget(label("从样稿建立方案", "title"))
        title.addStretch()
        title.addWidget(label(f"{sum(sample.counts.values())} 段取样", "dimPill"))
        layout.addLayout(title)
        note = label("按同类段落中最常见的格式取样。勾选希望应用的类别，未识别的属性沿用当前方案。", "caption")
        note.setWordWrap(True)
        layout.addWidget(note)
        row = box(gap=12)
        row.addWidget(label("方案名称", "captionDark"))
        self.name = QLineEdit()
        self.name.setAccessibleName("新方案名称")
        self.name.setMaxLength(50)
        self.name.setText(suggested[:50])
        self.name.setCursorPosition(0)
        row.addWidget(self.name, 1)
        layout.addLayout(row)
        commands = box(gap=6)
        self.counter = label("", "bold")
        commands.addWidget(self.counter)
        commands.addStretch()
        for k, t in (("all", "全选"), ("headings", "仅标题"), ("none", "清空")):
            act = button(t, kind="link")
            act.clicked.connect(lambda _, key=k: self._filter(key))
            act.setEnabled(k != "headings" or bool(set(HEADINGS) & sample.counts.keys()))
            commands.addWidget(act)
        layout.addLayout(commands)
        zone = QScrollArea()
        zone.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        zone.setWidgetResizable(True)
        inner = setname(QWidget(), "panel")
        rows = box(inner, True)
        rows.addWidget(line())
        for role, count in sample.counts.items():
            row = box(margin=(5, 6, 9, 6), gap=8)
            include = QCheckBox(LABELS[role])
            include.setFixedWidth(118)
            include.setChecked(True)
            self.checks[role] = include
            row.addWidget(include)
            face, paragraph = describe_sample(sample.profile.rules[role], sample.evidence[role])
            value = face + "\n" + paragraph
            group = box(vertical=True, gap=1)
            fmt = ElidedLabel(face, "regular")
            fmt.setToolTip(value)
            include.setToolTip(value)
            group.addWidget(fmt)
            spacing = ElidedLabel(paragraph, "small")
            spacing.setToolTip(value)
            group.addWidget(spacing)
            include.toggled.connect(spacing.setEnabled)
            row.addLayout(group, 1)
            n = label(f"{count} 段", "small")
            n.setMinimumWidth(55)
            n.setAlignment(ALIGN.AlignRight | ALIGN.AlignVCenter)
            row.addWidget(n)
            include.toggled.connect(fmt.setEnabled)
            include.toggled.connect(self._validate)
            rows.addLayout(row)
            rows.addWidget(line())
        rows.addStretch()
        zone.setWidget(inner)
        self.scroll = zone
        layout.addWidget(zone, 1)
        self.margins = QCheckBox()
        if sample.margins:
            vals = "   ".join(
                f"{name} {sample.margins[key]:g}"
                for key, name in (("top", "上"), ("bottom", "下"), ("left", "左"), ("right", "右"))
            )
            more = "   ·   横向页换边" if sample.rotate_margins else ""
            self.margins.setText(f"采用样稿页边距（厘米）    {vals}" + more)
        else:
            self.margins.setText("样稿各节页边距有差异或信息不完整，保留原稿页边距")
            self.margins.setEnabled(False)
        self.margins.toggled.connect(self._validate)
        layout.addWidget(self.margins)
        self.keep = QCheckBox("其他类别继续使用当前方案的样式")
        self.keep.setToolTip("不勾选时，未取样和未选中的类别将保留目标文稿的原有格式。")
        layout.addWidget(self.keep)
        self.black = QCheckBox("将选中类别的文字统一为黑色")
        self.black.setToolTip("忽略样稿的字体颜色。插图、公式等受保护对象保持原样。")
        layout.addWidget(self.black)
        layout.addWidget(line())
        foot = box(gap=9)
        foot.addWidget(glyph("shield", "#168467", 16))
        foot.addWidget(ElidedLabel("仅保存格式，不记录样稿路径、文件名和正文。", "caption"), 1)
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.apply = button("保存并应用", kind="primary")
        self.apply.clicked.connect(self.accept)
        self.apply.setDefault(True)
        foot.addWidget(self.apply)
        layout.addLayout(foot)
        self.name.textChanged.connect(self._validate)
        self._validate()

    def _filter(self, key):
        for role, check in self.checks.items():
            check.setChecked(key == "all" or key == "headings" and role in HEADINGS)

    def _validate(self, *_):
        n = sum(c.isChecked() for c in self.checks.values())
        self.counter.setText(f"选用 {n} / {len(self.checks)} 类")
        self.apply.setEnabled(bool(self.name.text().strip() and (n or self.margins.isChecked())))

    def selected_profile(self):
        p = deepcopy(self.sample.profile)
        p.name = self.name.text().strip()
        for key in p.rules:
            if key not in self.checks or not self.checks[key].isChecked():
                p.rules[key] = deepcopy(self.base.rules[key])
                if not self.keep.isChecked():
                    p.rules[key].enabled = False
            elif self.black.isChecked():
                p.rules[key].color = "000000"
        p.settings.margins = self.margins.isChecked()
        p.settings.rotate_margins = p.settings.margins and self.sample.rotate_margins
        if p.settings.margins:
            for k, n in self.sample.margins.items():
                setattr(p.settings, k, n)
        # 取样不应意外触发旧模板的边框改写、插入题注等额外操作。
        if not self.keep.isChecked():
            p.settings.table_align = p.settings.picture_align = "keep"
            p.settings.three_line = p.settings.repeat_header = p.settings.no_split = False
        return from_data(p.data())
