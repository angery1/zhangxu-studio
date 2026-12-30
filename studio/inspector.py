"""右侧方案与样式面板。修改只发出局部意图，历史和任务版本由主窗口统一管理。"""

from __future__ import annotations
from dataclasses import replace
from collections import Counter
import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QFontDatabase, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QColorDialog,
    QWidget,
    QFrame,
    QScrollArea,
    QCheckBox,
    QStackedWidget,
    QGridLayout,
    QMenu,
)

from .themes import skin
from .visual import (
    box,
    setname,
    button,
    label,
    line,
    glyph,
    Segment,
    Combo,
    Spin,
    Switch,
    CheckRow,
    icon,
    A,
    MUTE,
    SP,
    ALIGN,
)
from .presets import (
    preset,
    LABELS,
    HEADINGS,
    SIZES,
    ALIGNS,
    BOLD,
    ITALIC,
    COLORS,
    LINE,
    MARGINS,
    TNR,
    pretty_size,
)


from .captions import GAPS, JOINS, example
from .specimens import TypeSample, MarginGuide, TableOption


class Inspector(QWidget):
    edit = pyqtSignal(str, str, object)
    scheme = pyqtSignal(str)
    action = pyqtSignal(str)
    hide_requested = pyqtSignal()
    role_selected = pyqtSignal(str)
    notify = pyqtSignal(str)

    def __init__(self, wizard=False):
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(255)
        self.setMaximumWidth(16777215 if wizard else 420)
        self.profile = preset()
        self.current = "body"
        self.loading = True
        self.local_id = -1
        self.local_values = {}
        self.counts = Counter()
        self.opts, self.style_widgets = {}, {}
        self.fonts = [f for f in QFontDatabase.families() if not f.startswith("@")]
        main = box(self, True)
        self.heading_panel = QWidget()
        header = box(self.heading_panel, True)
        main.addWidget(self.heading_panel)
        self.heading_panel.setVisible(not wizard)
        hd = box(margin=(16, 12, 12, 9), gap=4)
        hd.addWidget(label("排版方案", "title"))
        self.edited = label("•", "accent", "方案已调整，可按 Ctrl+Shift+S 另存")
        self.edited.setFixedHeight(22)
        self.edited.hide()
        hd.addWidget(self.edited)
        hd.addStretch()
        self.library = button(" 方案库", "library", "浏览、比较和应用排版方案  Ctrl+T", "link", 15, A)
        self.library.clicked.connect(lambda: self.action.emit("library"))
        hd.addWidget(self.library)
        self.more = button("", "more", "保存、导入或管理方案", width=25)
        self.more.clicked.connect(self._menu)
        hd.addWidget(self.more)
        self.hide_button = button("", "props", "收起排版面板  Ctrl+2", width=25)
        self.hide_button.clicked.connect(self.hide_requested)
        hd.addWidget(self.hide_button)
        header.addLayout(hd)
        top = box(vertical=True, margin=(16, 0, 16, 12), gap=12)
        layout = box(gap=5)
        self.schemes = setname(Combo(), "scheme")
        self.schemes.setAccessibleName("选择排版方案")
        self.schemes.activated.connect(lambda _: self.scheme.emit(self.schemes.currentData()))
        layout.addWidget(self.schemes, 1)
        self.new_profile = button(" 新模板", "new", "新建排版模板    Ctrl+N", kind="flat", width=72, size=15)
        skin(self.new_profile, "padding:0px;min-height:35px;")
        self.new_profile.clicked.connect(lambda: self.action.emit("wizard"))
        layout.addWidget(self.new_profile)
        self.import_button = button(
            "", "tray", "提取样式    仅读取 Word 样稿中的排版属性", kind="flat", width=35, size=17
        )
        skin(self.import_button, "padding:0px;min-height:35px;")
        self.import_button.clicked.connect(lambda: self.action.emit("learn"))
        layout.addWidget(self.import_button)
        top.addLayout(layout)
        self.styles_button = button(
            " 自定义风格", "library", "收藏、编辑与应用单项风格    Ctrl+J", "flat", 15, A
        )
        self.styles_button.clicked.connect(lambda: self.action.emit("styles"))
        top.addWidget(self.styles_button)
        self.tabs = Segment([("style", "样式"), ("object", "图表公式"), ("layout", "页面")])
        top.addWidget(self.tabs)
        self.tabs.changed.connect(self.show_tab)
        header.addLayout(top)
        header.addWidget(line())
        self.stack = QStackedWidget()
        for fn in (self._typography, self._objects, self._layout):
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setFrameShape(QFrame.Shape.NoFrame)
            w = setname(QWidget(), "panel")
            layout = box(w, True, (16, 13, 16, 15), gap=10)
            fn(layout)
            layout.addStretch(1)
            area.setWidget(w)
            self.stack.addWidget(area)
        main.addWidget(self.stack, 1)
        self.loading = False
        self.load(self.profile)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.heading_panel.isHidden():
            self.import_button.setVisible(self.width() >= 300)
            self.new_profile.setText(" 新模板" if self.width() >= 280 else " 新建")
            self.new_profile.setFixedWidth(72 if self.width() >= 280 else 60)

    def _menu(self):
        m = QMenu(self)
        for key, text in (
            ("wizard", "新建排版模板…     Ctrl+N"),
            ("library", "浏览方案库…     Ctrl+T"),
            ("save", "保存为新方案…"),
            ("reset", "还原当前方案"),
            ("delete", "删除自定义方案…"),
            ("-", ""),
            ("learn", "从 Word 样稿提取样式…"),
            ("import", "导入方案或 v4 模板…"),
            ("export", "导出当前方案…"),
        ):
            if key == "-":
                m.addSeparator()
            else:
                a = m.addAction(text)
                if key == "delete":
                    a.setEnabled(self.schemes.currentData() in self.custom_names)
                a.triggered.connect(lambda _, k=key: self.action.emit(k))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        m.deleteLater()

    def _pair(self, layout, text, control, extra=None):
        row = box(gap=7)
        lab = label(text, "caption")
        lab.setFixedWidth(56 if len(text) >= 4 else 48)
        lab.setBuddy(control)
        row.addWidget(lab)
        control.setAccessibleName(text)
        row.addWidget(control, 1)
        if extra is not None:
            row.addWidget(extra, 1)
        layout.addLayout(row)

    def _heading(self, layout, text, tip=""):
        row = box(gap=4)
        t = label(text, "bold")
        row.addWidget(t)
        if tip:
            i = glyph("info", MUTE, 14)
            i.setToolTip(tip)
            row.addWidget(i)
        row.addStretch()
        layout.addLayout(row)

    def _fontbox(self, key, popular):
        w = Combo(editable=True)
        w.addItems(list(dict.fromkeys(popular + self.fonts)))
        w.lineEdit().setPlaceholderText("留空保留原字体")
        w.lineEdit().setMaxLength(80)
        w.setToolTip("可输入字体名称，或清空以保留原字体。")
        self.style_widgets[key] = w
        w.lineEdit().editingFinished.connect(lambda: self._font_change(key, w.currentText().strip()))
        w.activated.connect(lambda _: self._font_change(key, w.currentText().strip()))
        return w

    def _font_change(self, key, value):
        if self.loading:
            return
        if value and value not in self.fonts and value not in ("宋体", "黑体", TNR, "微软雅黑"):
            self.notify.emit("本机未找到该字体。Word 预览可能使用替代字体。")
        self._style_set(key, value)

    def is_local(self):
        return self.local_id >= 0 and self.scope.value() == "one"

    def active_rule(self):
        r = self.profile.rules[self.current]
        return replace(r, **self.local_values) if self.is_local() else r

    def bind_selection(self, b, local, reset=False):
        usable = (
            b and b.role in self.profile.rules and b.role == self.current and not b.locked and not b.skipped
        )
        idx = b.id if usable else -1
        previous = self.local_id
        self.local_id = idx
        self.local_values = local if usable else {}
        self.sample.set_excerpt(b if usable else None)
        for demo in self.caption_examples.values():
            demo.setVisible(usable is not None and bool(usable))
        self.scope.setVisible(idx >= 0)
        if idx != previous or reset:
            self.scope.set("one" if self.local_values else "all")
        self.scope.buttons["one"].setText("此段已调" if self.local_values else "仅此段")
        self.scope.buttons["all"].setText(
            f"同类 {self.counts.get(self.current, 0):,} 段" if usable else "同类段落"
        )
        self.reset_rule.setText("清除此段调整" if self.is_local() else "还原此类样式")
        if (idx != previous or reset or self.is_local()) and not self.loading:
            self.select(self.current)

    def _scope_change(self, *_):
        self.reset_rule.setText("清除此段调整" if self.is_local() else "还原此类样式")
        self.select(self.current)

    def _style_set(self, name, value):
        if self.loading or getattr(self.active_rule(), name) == value:
            return
        self.edit.emit(self.current, name, value)
        self.sample.show_rule(self.current, self.active_rule())

    def _control(self, name, w):
        self.style_widgets[name] = w
        if isinstance(w, Combo):
            w.activated.connect(lambda _: self._style_set(name, w.currentData()))
        elif isinstance(w, Spin):
            w.valueChanged.connect(
                lambda v: self._style_set(
                    name,
                    None
                    if (name == "indent" and v < 0 or name == "tracking" and v < -0.5)
                    else round(v * 20) / 20
                    if name == "tracking"
                    else v,
                )
            )
        elif isinstance(w, QCheckBox):
            w.clicked.connect(lambda state: self._style_set(name, state))
        return w

    def _typography(self, layout):
        row = box(gap=8)
        self.roles = Combo()
        self.roles.setAccessibleName("当前编辑的段落类别")
        self.roles.activated.connect(lambda _: self.select(self.roles.currentData(), user=True))
        self.role_title = label("启用样式", "bold")
        self.role_title.setVisible(self.heading_panel.isHidden())
        row.addWidget(self.role_title, 1)
        row.addWidget(self.roles, 1)
        self.apply = Switch("启用这类段落的排版", True)
        self.apply.clicked.connect(self._enabled)
        row.addWidget(self.apply)
        layout.addLayout(row)
        self.scope = Segment([("all", "同类段落"), ("one", "仅此段")])
        self.scope.buttons["all"].setToolTip("以下设置作用于全文同类段落")
        self.scope.buttons["one"].setToolTip("只调整当前段落，独立设置不会写入通用方案")
        self.scope.changed.connect(self._scope_change)
        self.scope.hide()
        layout.addWidget(self.scope)
        self.sample = TypeSample()
        layout.addWidget(self.sample)
        self.body = QWidget()
        form = box(self.body, True, gap=9)
        self.caption_fields = {}
        self.caption_examples = {}
        for role, title in (("figcap", "图题"), ("tabcap", "表题")):
            pane = self.caption_fields[role] = QWidget()
            fields = box(pane, True, gap=7)
            demo = self.caption_examples[role] = label("", "accent")
            demo.setWordWrap(True)
            fields.addWidget(demo)
            for key, name, choices in (
                ("label_gap", "标签间距", GAPS),
                ("join", "连接符", JOINS),
                ("title_gap", "题名间距", GAPS),
            ):
                ctrl = self._opt(role + "_" + key, Combo(choices))
                self._pair(fields, name, ctrl)
                ctrl.setAccessibleName(title + name)
                ctrl.setToolTip(
                    {
                        "label_gap": "图或表与编号之间的间隔",
                        "title_gap": "编号与说明文字之间的间隔",
                        "join": "只改已有编号中的分隔符，不增删章号",
                    }[key]
                )
            self._note(fields, "适用于全篇" + title + "。保留编号数值和题名，域与书签中的编号连接符不变。")
            fields.addWidget(line())
            form.addWidget(pane)
        self._pair(
            form, "中文", self._fontbox("cn", ["宋体", "黑体", "楷体", "仿宋", "微软雅黑", "等线", "MiSans"])
        )
        self._pair(
            form, "西文", self._fontbox("en", [TNR, "Arial", "Calibri", "Cambria", "Consolas", "Georgia"])
        )
        self.size = Combo(editable=True)
        for v in SIZES.values():
            self.size.addItem(pretty_size(v), v)
        self.size.setToolTip("可输入字号名或磅值，如 小四、12、10.5")
        skin(self.size, "QComboBox {padding:0 3px 0 7px;} QComboBox::drop-down {width:17px;}")
        self.size.activated.connect(self._size_changed)
        self.size.lineEdit().editingFinished.connect(self._read_size)
        weight = self._control("bold", Combo(BOLD))
        weight.setAccessibleName("字重")
        weight.setToolTip("正文建议保留原字重，以免覆盖局部强调。")
        weight.setSizePolicy(SP.Fixed, SP.Fixed)
        weight.setFixedWidth(72)
        skin(weight, "QComboBox {padding:0 2px 0 8px;} QComboBox::drop-down {width:18px;}")
        size_row = box(gap=7)
        size_row.addWidget(self.size, 1)
        size_row.addWidget(weight)
        w = QWidget()
        w.setLayout(size_row)
        self._pair(form, "字号", w)
        self.color = Combo()
        self.color.activated.connect(self._color_changed)
        self.black_all = button(
            "统一黑字", tip="将所有已启用的文字样式及普通列表统一为黑色，受保护对象除外", kind="type"
        )
        self.black_all.setFixedWidth(72)
        skin(
            self.black_all,
            "QPushButton {background:#F2F3F5; min-height:30px;} QPushButton:hover{background:#DFE5EF;}",
        )
        self.black_all.clicked.connect(lambda: self.action.emit("black"))
        colors = QWidget()
        group = box(colors, gap=5)
        group.addWidget(self.color, 1)
        group.addWidget(self.black_all)
        self._pair(form, "颜色", colors)
        self.color.setAccessibleName("当前类别的字体颜色")
        self.align = Segment(
            [
                ("keep", "", "align_keep", "保留原对齐"),
                *[(k, "", "align_" + k, ALIGNS[k]) for k in ("left", "center", "right", "both")],
            ]
        )
        self.align.changed.connect(lambda k: self._style_set("align", k))
        self._pair(form, "对齐", self.align)
        form.addSpacing(2)
        form.addWidget(line())
        form.addSpacing(1)
        self._heading(form, "段落", "段前、段后可用行或磅。自动编号和悬挂缩进保持原样。")
        self.line_size = self._control("line", Spin(0.1, 240, 0.1, 3))
        self.line_mode = Combo(LINE)
        self.line_mode.activated.connect(self._line_mode)
        self.line_mode.setAccessibleName("行距模式")
        self._pair(form, "行距", self.line_size, self.line_mode)
        for key, text in (("before", "段前"), ("after", "段后")):
            n = self._control(key, Spin(0, 200, 0.5))
            unit = self._control(key + "_unit", Combo({"pt": "磅", "line": "行"}))
            unit.setAccessibleName(text + "单位")
            self._pair(form, text, n, unit)
        self.indent = self._control("indent", Spin(-1, 30, 0.5))
        self.indent.setSpecialValueText("保留原缩进")
        self.indent.setSuffix("  字符")
        self.indent.setToolTip("设置为 -1 可保留原缩进。自动编号和悬挂缩进不重置。")
        self._pair(form, "首行", self.indent)
        self.extra = QWidget()
        options = box(self.extra, True, gap=6)
        self._pair(options, "字形", self._control("italic", Combo(ITALIC)))
        self.tracking = self._control("tracking", Spin(-0.55, 4, 0.05))
        self.tracking.setSpecialValueText("保留原字距")
        self.tracking.setSuffix("  磅")
        self.tracking.setToolTip("负数紧缩，正数加宽。最小刻度 0.05 磅，调至最小值时沿用原始字距。")
        self._pair(options, "字距", self.tracking)
        options.addWidget(self._control("keep_lines", CheckRow("段中不分页")))
        options.addWidget(self._control("next", CheckRow("与下一段同页")))
        options.addWidget(self._control("break_before", CheckRow("段前分页")))
        form.addWidget(self.extra)
        self.advanced = button("更多字形与分页选项", "down", "控制分页和标题位置", kind="type", size=14)
        self.advanced.clicked.connect(self._advanced)
        form.addWidget(self.advanced, 0, ALIGN.AlignLeft)
        self.extra.hide()
        self.reset_rule = button("还原此类样式", "refresh", "将此类样式还原为方案默认值", "link", 14, A)
        self.reset_rule.clicked.connect(lambda: self.action.emit("reset_rule"))
        form.addWidget(self.reset_rule, 0, ALIGN.AlignLeft)
        layout.addWidget(self.body)
        self.disabled_tip = label("这类段落将保留原格式。打开右侧开关即可调整。", "caption")
        self.disabled_tip.setWordWrap(True)
        layout.addWidget(self.disabled_tip)

    def _color_ui(self, value):
        self.color.clear()
        skin(self.color, "QComboBox {padding:0 2px 0 6px;} QComboBox::drop-down {width:17px;}")
        options = COLORS if value in COLORS else {**COLORS, value: "#" + value}
        for code, label_text in options.items():
            if code in ("keep", "auto"):
                self.color.addItem(label_text, code)
                continue
            spot = QPixmap(28, 28)
            spot.fill(Qt.GlobalColor.transparent)
            pen = QPainter(spot)
            pen.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen.setPen(QColor("#D7DBE6"))
            pen.setBrush(QColor("#" + code))
            pen.drawEllipse(3, 3, 21, 21)
            pen.end()
            spot.setDevicePixelRatio(2)
            self.color.addItem(QIcon(spot), label_text, code)
        self.color.addItem("自定义颜色…", "other")
        self.color.choose(value)

    def _color_changed(self, *_):
        val = self.color.currentData()
        if val == "other":
            orig = self.active_rule().color
            c = QColorDialog.getColor(
                QColor("#" + orig if orig not in ("auto", "keep") else "#000000"), self, "选择字体颜色"
            )
            if not c.isValid():
                self._color_ui(orig)
                return
            val = c.name()[1:].upper()
        self._style_set("color", val)
        self._color_ui(val)

    def _advanced(self):
        self.extra.setVisible(self.extra.isHidden())
        self.advanced.setText("更多字形与分页选项" if self.extra.isHidden() else "收起更多选项")
        self.advanced.setIcon(icon("down" if self.extra.isHidden() else "up", size=14))
        if not self.extra.isHidden():
            self.stack.widget(0).ensureWidgetVisible(self.advanced)

    def _size_changed(self, index):
        v = self.size.itemData(index)
        if v is not None:
            self._style_set("size", v)
            self._show_size(v)

    def _show_size(self, size):
        short = pretty_size(size).replace(" · ", " ").replace(" pt", "")
        self.size.setCurrentText(short)
        self.size.lineEdit().setCursorPosition(0)
        self.size.setToolTip(f"{pretty_size(size)}。可输入字号名或磅值。")

    def _read_size(self):
        if self.loading:
            return
        value = self.size.currentText().strip()
        if value in (
            pretty_size(self.active_rule().size),
            pretty_size(self.active_rule().size).replace(" · ", " ").replace(" pt", ""),
        ):
            return
        if value in SIZES:
            n = SIZES[value]
        else:
            match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)?", value, re.I)
            n = float(match[1]) if match else 0
        if 1 <= n <= 200:
            self._style_set("size", round(n * 2) / 2)
        else:
            self.notify.emit("字号应为 1 至 200 磅，支持半磅。")
        self._show_size(self.active_rule().size)

    def _enabled(self, on):
        self.body.setVisible(on)
        self.disabled_tip.setVisible(not on)
        self._style_set("enabled", on)

    def _line_mode(self, *_):
        mode = self.line_mode.currentData()
        self.line_size.setMaximum(240)
        if mode == "auto" and self.line_size.value() > 6:
            self.line_size.setValue(1.5)
        elif mode in ("atLeast", "exact") and self.line_size.value() < 5:
            self.line_size.setValue(round(self.active_rule().size * 1.5, 1))
        self._style_set("line_mode", mode)
        self._line_ui(mode)

    def _line_ui(self, mode):
        self.line_size.setEnabled(mode != "keep")
        self.line_size.setSuffix("  磅" if mode in ("exact", "atLeast") else "")
        self.line_size.setMaximum(12 if mode == "auto" else 240)
        self.line_size.setSingleStep(0.05 if mode == "auto" else 0.5)

    def _opt(self, key, widget, tip=""):
        self.opts[key] = widget
        if tip:
            widget.setToolTip(tip)
        if isinstance(widget, Combo):
            widget.activated.connect(lambda _: self._option(key, widget.currentData()))
        elif isinstance(widget, Spin):
            widget.valueChanged.connect(lambda v: self._option(key, int(v) if key == "skip_first" else v))
        else:
            widget.clicked.connect(lambda on: self._option(key, on))
        return widget

    def _option(self, key, value):
        if not self.loading:
            if key == "space_equations" and value and not self.profile.settings.space_equations:
                self.opts["space_image_equations"].setChecked(False)
            if key == "equation_size" and 0 < value < 1:
                self.opts[key].setValue(1)
                return
            self.edit.emit("options", key, value)
            self._sync_options()

    def _sync_options(self):
        for role, demo in self.caption_examples.items():
            demo.setText(example(role, self.profile.settings))
            demo.setVisible(self.local_id >= 0)
            self.sample.captions[role] = demo.text()
            self.sample.update()
        self.opts["space_image_equations"].setVisible(self.opts["space_equations"].isChecked())
        self.margin_preview.configure(self.opts)
        self.margin_fields.setEnabled(self.opts["margins"].isChecked())
        self.opts["rotate_margins"].setEnabled(self.opts["margins"].isChecked())
        self.opts["keep_table_notes"].setEnabled(self.opts["keep_small"].isChecked())
        self.equation_fields.setEnabled(self.opts["space_equations"].isChecked())
        self.opts["chapter"].setEnabled(
            self.opts["add_figure"].isChecked() or self.opts["add_table"].isChecked()
        )

    def _objects(self, layout):
        aligns = {"keep": "保留原布局", "left": "靠左", "center": "居中", "right": "靠右"}
        self._heading(layout, "图片与题注")
        if not self.heading_panel.isHidden():
            buttons = box(gap=6)
            for role, title in (("figcap", "图题格式"), ("tabcap", "表题格式")):
                cap = button(title, tip="设置空格、连接符、字体与段落", kind="flat")
                cap.clicked.connect(lambda _, key=role: self.select(key, user=True))
                buttons.addWidget(cap, 1)
            layout.addLayout(buttons)
        self._pair(layout, "插图", self._opt("picture_align", Combo(aligns)))
        layout.addWidget(
            self._opt(
                "bind_caption", CheckRow("图片与下方图题同页"), "只处理紧邻的嵌入式图片，保留浮动对象的锚点。"
            )
        )
        layout.addWidget(
            self._opt(
                "fit_objects",
                CheckRow("宽图和宽表适应版心"),
                "按当前分节收窄普通宽表，等比缩小独立内嵌图片和图表。保留原始媒体和嵌入工作簿。",
            )
        )
        self._note(layout, "浮动图、公式布局表和图文混排段落保留原布局。")
        layout.addWidget(line())
        self.equation_section = QWidget()
        eq = box(self.equation_section, True, gap=8)
        self._heading(eq, "独立公式")
        self._pair(eq, "对齐", self._opt("equation_align", Combo(aligns)))
        for key, title, top in (("equation_size", "字号", 96), ("equation_minimum", "最小行距", 200)):
            control = self._opt(key, Spin(0, top, 0.5))
            control.setSpecialValueText("保留原稿")
            control.setSuffix(" 磅")
            self._pair(eq, title, control)
            control.setAccessibleName("独立公式" + title)
        eq.addWidget(
            self._opt(
                "equation_number_right",
                CheckRow("公式居中，编号靠右"),
                "仅处理可分离的 Word 公式和现有编号。按每一节版心设置居中和右对齐制表位。",
            )
        )
        eq.addWidget(self._opt("equation_keep", CheckRow("多行公式段内不分页")))
        eq.addWidget(self._opt("space_equations", CheckRow("统一公式段前后间距")))
        self.equation_fields = QWidget()
        edits = box(self.equation_fields, False, gap=6)
        for key, title in (("equation_before", "段前"), ("equation_after", "段后")):
            edits.addWidget(label(title, "caption"))
            control = self._opt(key, Spin(0, 200, 0.5))
            control.setAccessibleName("独立公式" + title)
            control.setSuffix(" 磅")
            edits.addWidget(control, 1)
        eq.addWidget(self.equation_fields)
        eq.addWidget(self._opt("space_image_equations", CheckRow("段距也用于独立图片公式")))
        self._note(
            eq, "字号用于 Word 原生公式。保留行内公式、编号内容、MathType 和布局表。复杂编号保留原位。"
        )
        layout.addWidget(self.equation_section)
        if not self.heading_panel.isHidden():
            layout.addWidget(line())
        self._heading(layout, "数据表格")
        self._pair(layout, "表格", self._opt("table_align", Combo(aligns)))
        for k, txt, tip in (
            ("three_line", "转换为三线表", "顶、底线 1.5 磅，表头下线 0.75 磅。"),
            ("repeat_header", "跨页重复首行表头", "普通表重复首行。已有两行重复表头时，可收紧横向合并留下的空段。"),
            (
                "keep_small",
                "短表尽量同页",
                "连接估计高度小于半页的简单短表。若紧跟一两段节末表注，也尽量与表格同页。长表照常跨页。",
            ),
            (
                "keep_table_notes",
                "短表带上首段说明",
                "紧跟的首段以同号表格引用或明确表注开头时，尽量同页。跳过长段、跨页符和自定格式。",
            ),
            ("no_split", "尽量避免跨页断行", "相当于关闭允许跨页断行。"),
        ):
            layout.addWidget(self._opt(k, TableOption(txt) if k == "three_line" else CheckRow(txt), tip))
        self._note(layout, "公式布局表受保护。合并表格保留原边框和已有表头范围。")
        layout.addWidget(line())
        self._heading(layout, "补充缺失题注", "仅新增标签和编号，需在 Word 中补全题名。")
        for k, text in (
            ("add_figure", "在独立插图下方加图题"),
            ("add_table", "在数据表上方加表题"),
            ("chapter", "按一级标题分章编号"),
        ):
            layout.addWidget(self._opt(k, CheckRow(text)))
        self._note(layout, "以 SEQ 域插入编号。已有同类题注时只提示核对，避免新旧编号冲突。")

    @staticmethod
    def _note(layout, text):
        l = label(text, "small")
        l.setWordWrap(True)
        l.setSizePolicy(SP.Ignored, SP.Preferred)
        layout.addWidget(l)

    def _layout(self, layout):
        h = box(gap=7)
        h.addWidget(label("统一页边距", "bold"))
        h.addStretch()
        h.addWidget(self._opt("margins", Switch("统一正文各节页边距")))
        layout.addLayout(h)
        self.margin_preview = MarginGuide()
        layout.addWidget(self.margin_preview)
        self.margin_fields = QWidget()
        grid = QGridLayout(self.margin_fields)
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(8)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, (k, txt) in enumerate(zip(MARGINS, ("上", "下", "左", "右"))):
            r, c = i // 2, (i % 2) * 2
            grid.addWidget(label(txt, "caption"), r, c)
            s = self._opt(k, Spin(0, 25, 0.1, 3))
            s.setSuffix(" cm")
            s.setAccessibleName(txt + "页边距")
            grid.addWidget(s, r, c + 1)
            grid.setColumnStretch(c + 1, 1)
        layout.addWidget(self.margin_fields)
        layout.addWidget(
            self._opt(
                "rotate_margins",
                CheckRow("横向页交换长短边的页边距"),
                "横向分节上、下边距分别取竖向的左、右值，左、右取上、下值。",
            )
        )
        self._note(layout, "关闭统一页边距时保留各节原值。纸张大小、方向和页眉页脚不变。")
        layout.addWidget(line())
        self._heading(layout, "目录与引用")
        layout.addWidget(
            self._opt(
                "fit_toc",
                CheckRow("目录页码对齐版心"),
                "对带 PAGEREF 的普通目录条目收窄右制表位，使用 1.25 倍行距。",
            )
        )
        layout.addWidget(
            self._opt(
                "sync_pages",
                CheckRow("导出时同步引用页码"),
                "仅同步最新 Word 分页已确认的文内十进制 PAGEREF 结果。保留书签和域代码。",
            )
        )
        self._note(layout, "需先生成 Word 分页。未确认的页码保持原样。")
        layout.addWidget(line())
        self._heading(layout, "保护范围")
        layout.addWidget(
            self._opt(
                "protect_front", CheckRow("保护摘要或目录前的封面信息"), "独立的文稿标题有专门的样式设置。"
            )
        )
        self._pair(layout, "跳过", self._opt("skip_first", Spin(0, 9999, 1, 0)))
        self.opts["skip_first"].setSuffix("  个文首段落")
        layout.addWidget(self._opt("protect_formula", CheckRow("避免行内公式被固定行距裁切")))
        self._note(layout, "保留公式、域代码、嵌入对象和修订区域。可在全文列表按段保留原样。")
        layout.addWidget(line())
        self._heading(layout, "标题与分页")
        layout.addWidget(self._opt("heading_outline", CheckRow("同步标题的 Word 大纲级别")))
        layout.addWidget(self._opt("widow", CheckRow("避免孤行及末条文献单独跨页")))
        layout.addWidget(self._opt("black_lists", CheckRow("普通列表文字统一用黑色")))
        self._note(layout, "不重建多级列表和目录条目。定稿前请在 Word 中核对目录与交叉引用。")

    def set_schemes(self, names, custom_names=()):
        self.custom_names = set(custom_names)
        self.schemes.clear()
        for name in names:
            self.schemes.addItem(icon("stack", A, 16), name, name)
        self.schemes.choose(self.profile.name)

    def load(self, profile):
        self.profile = profile
        self.loading = True
        self.schemes.choose(profile.name)
        self.schemes.setToolTip(profile.name)
        for key, w in self.opts.items():
            value = getattr(profile.settings, key)
            if isinstance(w, Spin):
                w.setValue(value)
            elif isinstance(w, Combo):
                w.choose(value)
            else:
                w.setChecked(value)
        self._sync_options()
        self._role_list()
        self.select(self.current)
        self.loading = False

    def set_counts(self, blocks, sections=()):
        self.margin_preview.configure(self.opts, sections)
        self.counts = Counter(b.role for b in blocks)
        self._role_list()

    def _role_list(self):
        self.roles.clear()
        keys = [
            "body",
            *HEADINGS,
            "title",
            "abstract_head",
            "abstract",
            "keywords",
            "figcap",
            "tabcap",
            "cell",
            "ref_head",
            "ref",
            "appendix",
        ]
        for k in keys:
            count = self.counts.get(k, 0)
            self.roles.addItem(f"{LABELS[k]}   ·   {count:,} 段", k)
        self.roles.choose(self.current)

    def show_tab(self, key):
        self.tabs.set(key)
        self.stack.setCurrentIndex(["style", "object", "layout"].index(key))

    def select(self, key, user=False, reveal=False):
        if key not in self.profile.rules:
            return
        if self.current != key:
            self.scope.hide()
            self.local_id = -1
            self.local_values = {}
            self.scope.set("all")
            self.reset_rule.setText("还原此类样式")
        self.current = key
        for role, pane in self.caption_fields.items():
            pane.setVisible(role == key)
            pane.setEnabled(not self.is_local())
            pane.setToolTip("切换到同类段落后调整全篇编号格式" if self.is_local() else "")
        self.loading = True
        self.roles.choose(key)
        r = self.active_rule()
        self._color_ui(r.color)
        self.sample.show_rule(key, r)
        self._show_size(r.size)
        self.align.set(r.align)
        self.line_mode.choose(r.line_mode)
        self._line_ui(r.line_mode)
        for name, w in self.style_widgets.items():
            value = getattr(r, name)
            if isinstance(w, Spin):
                w.setValue(w.minimum() if value is None else value)
            elif isinstance(w, Combo):
                w.choose(value)
            else:
                w.setChecked(value)
        self.body.setVisible(r.enabled)
        self.apply.setChecked(r.enabled)
        self.disabled_tip.setVisible(not r.enabled)
        self.loading = False
        if user or reveal:
            self.show_tab("style")
            self.stack.widget(0).verticalScrollBar().setValue(0)
        if user:
            self.role_selected.emit(key)
