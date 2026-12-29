"""排版前后对照工作区，支持统一翻页、独立滚动和按段查看。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QSize, QRect, QRectF, QPoint, pyqtSignal, QTimer, QElapsedTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QFont
from PyQt6.QtWidgets import (
    QWidget,
    QLabel,
    QStackedWidget,
    QSplitter,
    QListView,
    QStyledItemDelegate,
    QStyle,
    QMenu,
    QSpinBox,
    QFrame,
    QAbstractSpinBox,
)

from .themes import skin, tone
from .visual import set_glyph
from .changes import compute_target, readable_delta, Revision
from .navigation import Blocks, draw_text, fill_round
from .paper import Paper
from .specimens import typeface
from .linking import linked_position
from .presets import LABELS, ALIGNS, LINE
from .visual import (
    box,
    label,
    button,
    ElidedLabel,
    Segment,
    Combo,
    CheckRow,
    glyph,
    icon,
    line,
    setname,
    A,
    SUB,
    INK,
    GREEN,
    ORANGE,
    ALIGN,
    SP,
    animation,
    motion_allowed,
)


def line_description(d):
    if "line" not in d or d.get("line_mode", "auto") == "keep":
        return ""
    mode = d.get("line_mode", "auto")
    x = d["line"]
    return f"{x:g} 倍行距" if mode == "auto" else f"{LINE.get(mode, '')} {x:g} 磅"


def summary(d):
    cn = d.get("cn") or d.get("en")
    names = {
        "simsun": "宋体",
        "simhei": "黑体",
        "kaiti": "楷体",
        "fangsong": "仿宋",
        "microsoft yahei": "微软雅黑",
    }
    parts = [
        names.get((cn or "").lower(), cn),
        f"{d['size']:g} 磅" if d.get("size") else None,
        ALIGNS.get(d.get("align")),
        line_description(d),
        f"字距 {d['tracking']:+g} 磅" if d.get("tracking") is not None else "",
    ]
    return "  ·  ".join(x for x in parts if x) or "沿用原样式"


CATEGORIES = {
    "all": "全部类别",
    "gallery": "图表对照",
    "math": "公式",
    "heading": "标题",
    "text": "正文与摘要",
    "drawing": "插图与题注",
    "structure": "表格结构",
    "cell": "表格文字",
    "toc": "目录",
    "ref": "交叉引用",
    "bibliography": "参考文献",
    "custom": "单独调整",
}


def includes(b, key):
    if key == "all":
        return True
    if key == "heading":
        return b.heading
    if key == "text":
        return b.role in ("body", "abstract", "keywords", "list")
    if key == "gallery":
        return b.role == "table" or b.has_figure
    if key == "drawing":
        return b.role in ("tabcap", "figcap") or b.has_figure
    if key == "structure":
        return b.kind == "table"
    if key == "math":
        return b.contains_formula
    if key == "ref":
        return b.cross_reference and b.role != "toc"
    if key == "bibliography":
        return b.role in ("ref", "ref_head")
    if key == "custom":
        return b.local
    return b.role == key


class ComparisonDelegate(QStyledItemDelegate):
    strength = 0.0
    flashes = frozenset()
    stage = None
    gallery = False

    def sizeHint(self, option, index):
        return QSize(200, 258 if self.gallery else 157)

    def _object(self, p, r, b):
        stage = self.stage
        x, y, w = r.x(), r.y(), r.width()
        cell = w // 2 - 30
        table = b.role == "table"
        images = []
        sizes = []
        for side, view in enumerate(stage.views):
            left = x + side * (w // 2) + 15
            active = not side or stage.fresh
            img = view.object_image(b.id, side) if active else None
            images.append(img)
            name = self._legend(b, side) if img is not None else ("排版后" if side else "原稿")
            draw_text(p, QRect(left, y + 44, cell, 20), name, 12, A if side and b.modified else SUB, 600)
            extra = ""
            if b.figure_sizes:
                a, h = b.figure_sizes[side]
                extra = f"{a * 2.54 / 72:.2f} × {h * 2.54 / 72:.2f} cm"
            elif table and img is not None:
                extra = "表格开头"
            if cell >= 255 and extra:
                draw_text(p, QRect(left + 130, y + 44, cell - 130, 20), extra, 11, SUB, 500, ALIGN.AlignRight)
            if img is None:
                text = "请生成当前分页" if not view.doc or not active else "请在整页核对"
                draw_text(p, QRect(left, y + 80, cell, 116), text, 13, SUB, align=ALIGN.AlignHCenter)
            else:
                # 两侧插图使用相同的每磅显示比例，避免把缩小后的图重新拉满。
                factor = b.figure_sizes[side][0] / img.width() if b.figure_sizes else 1
                sizes.append((side, img.width() * factor, img.height() * factor))
        if sizes:
            scale = min(min(cell / a, 138 / h) for _, a, h in sizes)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for side, a, h in sizes:
                left = x + side * (w // 2) + 15
                area = QRectF(left + (cell - a * scale) / 2, y + 140 - h * scale / 2, a * scale, h * scale)
                p.drawImage(area, images[side])

    def _object_caption(self, b):
        i = b.id + 1 if b.has_figure else b.id - 1
        if 0 <= i < len(self.stage.blocks):
            cap = self.stage.blocks[i]
            if cap.role == ("figcap" if b.has_figure else "tabcap"):
                return cap.display
        return b.display

    def _legend(self, b, side):
        name = "排版后" if side else "原稿"
        if self.stage and (not side or self.stage.fresh):
            paper = self.stage.views[side]
            if paper.doc and (found := paper.anchor.locate(b.id)):
                name += f"  ·  第 {found[0] + 1} 页"
        return name

    def paint(self, p, option, index):
        b = index.data(Qt.ItemDataRole.UserRole)
        if b is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(12, 3, -11, -6)
        x, y, w = r.x(), r.y(), r.width()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        fill_round(p, r, "#FFFFFF", 12)
        if self.strength and b.id in self.flashes:
            p.setBrush(QColor(0, 122, 245, int(42 * self.strength)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r.adjusted(w // 2 + 3, 39, -6, -34), 7, 7)
        if selected or hover:
            p.setPen(QPen(QColor(tone(A if selected else "#C1D4EA")), 1.6 if selected else 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 12, 12)
        status, tint, surface = (
            ("待核对", ORANGE, "#FFF1DE")
            if b.review
            else ("已保留", SUB, "#F2F3F5")
            if b.skipped
            else ("已调整", A, "#E6F1FF")
            if b.modified
            else ("受保护", GREEN, "#E3F6EF")
            if b.locked
            else ("无变化", SUB, "#F2F3F5")
        )
        role = LABELS[b.role]
        gallery = self.gallery and self.stage is not None and includes(b, "gallery")
        if gallery:
            role = "数据表" if b.role == "table" else "原生图表" if b.charts else "插图"
        draw_text(p, QRect(x + 15, y + 4, 46, 30), f"{b.id + 1:03}", 12, SUB, 500)
        draw_text(p, QRect(x + 60, y + 4, 108, 30), role, 14, INK, 600)
        offset = x + 72 + len(role) * 14
        draw_text(
            p,
            QRect(offset, y + 4, x + w - offset - 91, 30),
            self._object_caption(b) if gallery else b.reason,
            12,
            SUB,
        )
        pill = QRect(x + w - 77, y + 9, 61, 21)
        fill_round(p, pill, surface, 10)
        draw_text(p, pill, status, 11, tint, 600, ALIGN.AlignHCenter)
        p.setPen(QPen(QColor(tone("#EAECF0", "line")), 1))
        p.drawLine(x + 15, y + 38, x + w - 15, y + 38)
        p.drawLine(x + w // 2, y + 46, x + w // 2, y + r.height() - 40)
        if gallery:
            self._object(p, r, b)
            desc = b.review or b.outcome or "、".join(b.modified) or "保留原样"
            if b.role == "table":
                desc = b.display + "   ·   " + desc
            draw_text(
                p,
                QRect(x + 15, y + r.height() - 32, w - 30, 25),
                desc,
                12,
                ORANGE if b.review else INK if b.modified else SUB,
            )
            p.restore()
            return
        target = compute_target(b)
        sample = b.display
        if b.role == "toc" and "\t" in b.text:
            sample = b.text.rsplit("\t", 1)[0].strip() or "目录"
        if b.charts and not b.text:
            sample = "Word 图表"
        for i, values in enumerate((b.original, target)):
            left = x + i * (w // 2) + 15
            cell = w // 2 - 30
            pen = A if i and b.modified else SUB
            name = self._legend(b, i)
            draw_text(p, QRect(left, y + 43, cell, 20), name, 12, pen, 600)
            if b.role == "equation" and self.stage and (not i or self.stage.fresh):
                img = self.stage.views[i].formula_image(b.id)
                if img is not None:
                    scale = min(0.56, cell / img.width(), 50 / img.height())
                    extent = img.size() * scale
                    rect = QRectF(
                        left + (cell - extent.width()) / 2,
                        y + 87 - extent.height() / 2,
                        extent.width(),
                        extent.height(),
                    )
                    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    p.drawImage(rect, img)
                    continue
            face = values.get("cn") or "宋体"
            f = typeface(
                face,
                values.get("en"),
                int(min(23, max(13, (values.get("size") or 11) * 1.25))),
                bool(values.get("bold")),
                bool(values.get("italic")),
            )
            if values.get("tracking"):
                f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, values["tracking"] * 1.25)
            align = {"center": ALIGN.AlignHCenter, "right": ALIGN.AlignRight}.get(
                values.get("align"), ALIGN.AlignLeft
            )
            color = values.get("color") or "auto"
            sample_tone = (
                "#" + color if len(color) == 6 and all(c in "0123456789ABCDEFabcdef" for c in color) else INK
            )
            if QColor(sample_tone).lightness() > 216:
                sample_tone = SUB
            draw_text(
                p,
                QRect(left, y + 62, cell, 30),
                b.after_display if i and (b.number_text or b.caption_text) else sample,
                14,
                sample_tone,
                align=align,
                font=f,
            )
            desc = summary(values)
            if b.role in ("picture", "table", "equation"):
                desc = "完整效果见分页" if b.role != "table" else "表格布局见分页"
            draw_text(p, QRect(left, y + 92, cell, 20), desc, 12, pen)
        desc = ("单独调整   ·   " if b.local else "") + (
            b.review
            or b.outcome
            or readable_delta(b.original, target)
            or ("、".join(b.modified) if b.modified else "保留原样")
        )
        if b.role == "equation" and self.stage and self.stage.fresh:
            desc = "双击查看整页   ·   " + desc
        draw_text(
            p,
            QRect(x + 15, y + 114, w - 30, 26),
            desc,
            12,
            ORANGE if b.review else INK if b.modified else SUB,
        )
        p.restore()


class Details(QWidget):
    chosen = pyqtSignal(int)
    reading_changed = pyqtSignal()
    inspect = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.blocks = []
        self.current = -1
        self.recent_ids = frozenset()
        self.layout_ = box(self, True)
        hd = box(margin=(13, 4, 13, 7), gap=8)
        self.filters = Combo(
            {
                "all": "全部内容",
                "changes": "所有改动",
                "recent": "本次改动",
                "review": "需要核对",
                "locked": "保护内容",
            }
        )
        self.filters.setSizePolicy(SP.Fixed, SP.Fixed)
        self.filters.setFixedWidth(116)
        self.filters.setAccessibleName("按改动状态筛选")
        self.filters.activated.connect(self.refresh)
        hd.addWidget(self.filters)
        self.category = Combo(CATEGORIES)
        self.category.setAccessibleName("按内容类别筛选")
        self.category.setSizePolicy(SP.Fixed, SP.Fixed)
        self.category.setFixedWidth(119)
        self.category.activated.connect(self.refresh)
        hd.addWidget(self.category)
        self.hint = ElidedLabel("样式示意   ·   双击单独调整，页码以分页为准", "small")
        hd.addWidget(self.hint, 1)
        self.count = label("", "small")
        hd.addWidget(self.count)
        self.layout_.addLayout(hd)
        self.view = QListView()
        self.view.setAccessibleName("逐段样式对照")
        self.view.setUniformItemSizes(True)
        self.view.setMouseTracking(True)
        self.view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.model = Blocks(self.view)
        self.view.setModel(self.model)
        self.delegate = ComparisonDelegate(self.view)
        self.view.setItemDelegate(self.delegate)
        self.view.selectionModel().currentChanged.connect(self._chosen)
        self.view.activated.connect(lambda idx: self.inspect.emit(idx.data(Qt.ItemDataRole.UserRole).id))
        self.layout_.addWidget(self.view, 1)
        self.empty = label("没有符合条件的段落", "caption")
        self.empty.setAlignment(ALIGN.AlignCenter)
        self.layout_.addWidget(self.empty, 1)
        self.empty.hide()
        self.follow = QTimer(self)
        self.follow.setSingleShot(True)
        self.follow.setInterval(65)
        self.follow.timeout.connect(self.reading_changed)
        self.view.verticalScrollBar().valueChanged.connect(lambda _: self.follow.start())

    def reading(self):
        if not self.view.isVisible():
            return -1
        view = self.view
        idx = view.indexAt(QPoint(view.viewport().width() // 2, min(64, view.viewport().height() // 3)))
        if not idx.isValid() and self.model.rows:
            return self.model.rows[0]
        return self.model.rows[idx.row()] if idx.isValid() else -1

    def _chosen(self, index, _):
        if index.isValid():
            self.current = self.model.rows[index.row()]
            self.chosen.emit(self.current)

    def assign(self, blocks):
        self.blocks = blocks
        self.refresh()

    def refresh(self, *_):
        key = self.filters.currentData()
        category = self.category.currentData()
        ids = [
            b.id
            for b in self.blocks
            if b.visible_content
            and includes(b, category)
            and (
                key == "all"
                or key == "changes"
                and b.modified
                or key == "recent"
                and b.id in self.recent_ids
                or key == "review"
                and b.review
                or key == "locked"
                and b.locked
            )
        ]
        self.delegate.gallery = category == "gallery"
        self.model.assign(self.blocks, ids)
        self.update_hint()
        if category == "math":
            formulas = sum(self.blocks[i].formula for i in ids)
            self.count.setText(f"{len(ids):,} 段 · {formulas:,} 个公式")
        else:
            self.count.setText(f"{len(ids):,} 项")
        self.view.setVisible(bool(ids))
        self.empty.setVisible(not ids)
        self.select(self.current, False)
        self.follow.start()

    def update_hint(self):
        category = self.category.currentData()
        hints = {
            "math": "编号公式取自分页   ·   双击查看整页",
            "gallery": "图题上方与表格开头的节选   ·   双击查看整页",
        }
        if self.delegate.stage and not self.delegate.stage.fresh and category in hints:
            self.hint.setText("分页完成后可对照实际片段   ·   F5 刷新分页")
        else:
            self.hint.setText(hints.get(category, "样式示意   ·   双击查看详情，页码以分页为准"))

    def select(self, idx, force=True):
        self.current = idx
        if idx < 0:
            self.view.clearSelection()
            return
        if idx not in self.model.lookup and force:
            if idx >= len(self.blocks) or not includes(self.blocks[idx], self.category.currentData()):
                self.category.choose("all")
            self.refresh()
            if idx not in self.model.lookup:
                self.filters.choose("all")
                self.refresh()
        if idx not in self.model.lookup:
            return
        pos = self.model.index(self.model.lookup[idx])
        self.view.selectionModel().blockSignals(True)
        self.view.setCurrentIndex(pos)
        self.view.selectionModel().blockSignals(False)
        if force:
            self.view.scrollTo(pos, QListView.ScrollHint.PositionAtCenter)
        self.view.viewport().update()


class PageCounter(QLabel):
    """翻页时短暂突出页码，停止翻页后不重绘整张纸。"""

    def __init__(self):
        super().__init__()
        self.setObjectName("small")
        self.setMargin(0)
        self.setContentsMargins(7, 2, 7, 2)
        self.level = 0.0
        self._fade = animation(self, 470, self._frame)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)

    def _frame(self, level):
        self.level = level
        self.update()

    def set_page(self, text):
        if text == self.text():
            return
        animate = bool(self.text()) and self.isVisible() and motion_allowed()
        self.setText(text)
        self._fade.stop()
        self.level = 1.0 if animate else 0.0
        if animate:
            self._fade.start()

    def paintEvent(self, event):
        if self.level:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill_round(p, self.rect(), QColor(0, 122, 255, int(34 * self.level)), 8)
            p.end()
        super().paintEvent(event)


class CompareStage(QWidget):
    chosen = pyqtSignal(int)
    inspect = pyqtSignal(int)
    request_proof = pyqtSignal()
    cancel_proof = pyqtSignal()
    toggle_left = pyqtSignal()
    toggle_right = pyqtSignal()
    notify = pyqtSignal(str)
    focus_mode = pyqtSignal()
    begin_tour = pyqtSignal()
    dismiss_intro = pyqtSignal()
    jump_requested = pyqtSignal(int)
    position_changed = pyqtSignal()
    indexed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(413)
        self.blocks = []
        self.current = -1
        self.active = 1
        self.layout_mode = "split"
        self.pending_nav = False
        self.engine = "Word"
        self.fresh = False
        self.busy = False
        self.proof_error = ""
        self.stale = False
        self.pending_pages = {}
        self.trail, self.future = [], []
        self._syncing = False
        self.revision = Revision()
        self._pending_flash = frozenset()
        self._pulse = animation(self, 1180, self._pulse_frame)
        self._pulse.setStartValue(1.0)
        self._pulse.setEndValue(0.0)
        self._pulse.finished.connect(self.stop_pulse)
        root = box(self, True)
        self.top = setname(QWidget(), "canvasBar")
        hd = box(self.top, margin=(11, 11, 11, 9), gap=4)
        self.left = button("", "sidebar", "展开文档导航  Ctrl+1", width=29)
        self.left.clicked.connect(self.toggle_left)
        self.left.hide()
        hd.addWidget(self.left)
        self.segment = Segment(
            [
                ("before", "原稿"),
                ("split", "对照", "compare", "并排对照原稿与排版稿"),
                ("after", "排版后"),
                ("details", "逐段", "", "按段落比较样式与改动"),
            ],
            "split",
            "stageSegment",
        )
        self.segment.setMinimumWidth(208)
        self.segment.setMaximumWidth(286)
        self.segment.changed.connect(self.change_mode)
        hd.addWidget(self.segment, 3)
        hd.addStretch(1)
        self.sync = button("", "link", "联动滚动和翻页", width=29, size=16)
        self.sync.setCheckable(True)
        self.sync.setChecked(True)
        self.content_sync = True
        self.sync.setToolTip("按内容联动。点击解除，右键切换按页码联动")
        self.sync.clicked.connect(self._sync)
        self.sync.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sync.customContextMenuRequested.connect(self._link_menu)
        hd.addWidget(self.sync)
        self.marks = button("", "changes", "在排版页左侧标记改动", width=29)
        self.marks.setCheckable(True)
        self.marks.clicked.connect(self._mark)
        hd.addWidget(self.marks)
        self.sep = line(True)
        hd.addWidget(self.sep)
        self.minus = button("", "minus", "缩小  Ctrl+−", width=27, size=15)
        self.minus.clicked.connect(lambda: self.change_zoom(1 / 1.18))
        hd.addWidget(self.minus)
        self.zoom = button("100%", tip="适合整页、适合宽度或指定缩放比例", kind="type", width=57)
        self.zoom.clicked.connect(self._zoom_menu)
        hd.addWidget(self.zoom)
        self.plus = button("", "plus", "放大  Ctrl++", width=27, size=15)
        self.plus.clicked.connect(lambda: self.change_zoom(1.18))
        hd.addWidget(self.plus)
        self.fit = button("", "fit", "适合整页  Ctrl+0", width=28, size=16)
        self.fit.clicked.connect(lambda: self.set_zoom("fit"))
        hd.addWidget(self.fit)
        self.expand = button("", "expand", "专注预览  F11", width=29)
        self.expand.clicked.connect(self.focus_mode)
        hd.addWidget(self.expand)
        self.right = button("", "props", "展开排版面板  Ctrl+2", width=29)
        self.right.clicked.connect(self.toggle_right)
        self.right.hide()
        hd.addWidget(self.right)
        root.addWidget(self.top)
        self._intro_bar(root)
        self.stack = QStackedWidget()
        self.spread = QSplitter(Qt.Orientation.Horizontal)
        self.spread.setChildrenCollapsible(False)
        self.spread.setHandleWidth(1)
        self.panes, self.views, self.titles, self.page_nums = [], [], [], []
        for i, text in enumerate(("原稿", "排版后")):
            pane = QWidget()
            pane.setMinimumWidth(144)
            col = box(pane, True)
            bar = box(margin=(14, 0, 15, 0), gap=5)
            mark = glyph("file" if not i else "check", SUB if not i else GREEN, 15)
            if i:
                self.after_symbol = mark
            bar.addWidget(mark)
            title = label(text, "captionDark" if not i else "success")
            self.titles.append(title)
            bar.addWidget(title)
            bar.addStretch()
            num = PageCounter()
            self.page_nums.append(num)
            bar.addWidget(num)
            col.addLayout(bar)
            view = Paper()
            view.formatted = bool(i)
            view.scrolled.connect(lambda pg, y, x, side=i: self._scroll(side, pg, y, x))
            view.selected.connect(lambda idx, side=i: self._page_click(side, idx))
            view.zoomed.connect(self.change_zoom)
            view.follow.connect(lambda target, spot, side=i: self._follow(side, target, spot))
            view.back.connect(self.go_back)
            view.forward.connect(self.go_forward)
            view.focused.connect(lambda side=i: self._focus(side))
            view.doubleClicked.connect(self._double)
            view.indexed.connect(lambda side=i: self._after_index(side))
            view.setAccessibleName("Word " + text + "预览")
            col.addWidget(view, 1)
            self.views.append(view)
            self.panes.append(pane)
            self.spread.addWidget(pane)
            self.spread.setStretchFactor(i, 1)
        self.spread.setSizes([430, 430])
        self.stack.addWidget(self.spread)
        self.details = Details()
        self.details.delegate.stage = self
        self.details.reading_changed.connect(self.position_changed)
        self.details.chosen.connect(self.chosen)
        self.details.inspect.connect(self._inspect_row)
        self.stack.addWidget(self.details)
        root.addWidget(self.stack, 1)
        self._revision_bar(root)
        self.bottom = setname(QWidget(), "pageBar")
        foot = box(self.bottom, margin=(13, 1, 13, 9), gap=3)
        self.doc_state = ElidedLabel("准备文稿", "small")
        self.status_icon = glyph("check", GREEN, 15)
        foot.addWidget(self.status_icon)
        foot.addSpacing(2)
        foot.addWidget(self.doc_state, 1)
        self.show_when_ready = CheckRow("完成后打开对照")
        self.show_when_ready.setChecked(True)
        self.show_when_ready.setToolTip(
            "取消勾选可留在逐段视图。分页完成后仍可点击上方的原稿、对照或排版后。"
        )
        self.show_when_ready.hide()
        foot.addWidget(self.show_when_ready)
        self.proof_time = QElapsedTimer()
        self._phase_text = ""
        self.proof_tick = QTimer(self)
        self.proof_tick.setTimerType(Qt.TimerType.PreciseTimer)
        self.proof_tick.setSingleShot(True)
        self.proof_tick.timeout.connect(self._proof_clock)
        self.pager = QWidget()
        pg = box(self.pager, gap=2)
        self.prev = button("", "left", "上一页  PgUp", size=16, width=27)
        self.next = button("", "right", "下一页  PgDn", size=16, width=27)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.back_link = button(
            " 返回", "left", "回到点击目录或交叉引用之前的位置  Alt+←", kind="link", size=14
        )
        self.back_link.clicked.connect(self.go_back)
        self.back_link.hide()
        pg.addWidget(self.back_link)
        pg.addWidget(self.prev)
        self.page = QSpinBox()
        self.page.setKeyboardTracking(False)
        self.page.setRange(1, 1)
        self.page.setFixedWidth(44)
        self.page.setAlignment(ALIGN.AlignCenter)
        self.page.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        skin(
            self.page,
            "min-height:25px;max-height:25px;padding:0 3px;background:#FAFAFD;border:1px solid #DDE1E9;",
        )
        self.page.setAccessibleName("跳至页码")
        self.page.valueChanged.connect(lambda n: self.go(n - 1))
        self.page.editingFinished.connect(self._finish_page)
        pg.addWidget(self.page)
        self.total = label("/ 1", "caption")
        pg.addWidget(self.total)
        pg.addWidget(self.next)
        foot.addWidget(self.pager)
        end = box(gap=2)
        end.addStretch()
        self.proof = button("刷新分页", "refresh", "按当前格式生成 Word 分页", "type", 14)
        self.proof.clicked.connect(self._proof_click)
        end.addWidget(self.proof)
        foot.addLayout(end, 1)
        root.addWidget(self.bottom)
        self.pager.setVisible(False)
        self._resize = QTimer(self)
        self._resize.setInterval(45)
        self._resize.setSingleShot(True)
        self._resize.timeout.connect(self._numbers)
        self.spread.splitterMoved.connect(lambda *_: self._resize.start())
        self._tools()

    def _inspect_row(self, idx):
        if (
            self.fresh
            and 0 <= idx < len(self.blocks)
            and (self.blocks[idx].contains_formula or self.details.category.currentData() == "gallery")
        ):
            self.change_mode("split")
            self.jump_requested.emit(idx)
        else:
            self.inspect.emit(idx)

    def _intro_bar(self, root):
        self.intro = QWidget()
        wrapper = box(self.intro, margin=(12, 0, 12, 10))
        card = setname(QFrame(), "lesson")
        skin(card, "QFrame#lesson {background:#F8FBFF;border:1px solid #CEDEF2;border-radius:10px;}")
        row = box(card, margin=(12, 5, 5, 5), gap=8)
        row.addWidget(glyph("read", A, 18))
        row.addWidget(label("用示例学排版", "captionDark"))
        self.intro_note = ElidedLabel("从选择方案到导出，跟着界面走一遍", "small")
        row.addWidget(self.intro_note, 4)
        row.addStretch(1)
        self.practice = button("识别练习", "file", "打开混排示例，练习六级标题和图片公式核对", "link", 15, A)
        row.addWidget(self.practice)
        self.practice_numbers = button("编号练习", "numbers", "第二章的表1如何改成表2-1", "link", 15, A)
        row.addWidget(self.practice_numbers)
        self.start_intro = button("开始引导", "arrow", "查看七步操作教程  Shift+F1", "link", 15, A)
        self.start_intro.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.start_intro.clicked.connect(self.begin_tour)
        row.addWidget(self.start_intro)
        dismiss = button("", "close", "不再显示提示，可从右上角重新打开教程", width=25, size=14)
        dismiss.clicked.connect(self.dismiss_intro)
        row.addWidget(dismiss)
        wrapper.addWidget(card)
        root.addWidget(self.intro)
        self.intro.hide()

    def _revision_bar(self, root):
        self.recent_bar = QWidget()
        pad = box(self.recent_bar, margin=(11, 2, 11, 6))
        card = setname(QFrame(), "revision")
        skin(card, "QFrame#revision{background:#FFFFFF;border:1px solid #C6DDF6;border-radius:10px;}")
        row = box(card, margin=(11, 3, 5, 3), gap=4)
        row.addWidget(glyph("changes", A, 16))
        self.recent_label = ElidedLabel("", "captionDark")
        row.addWidget(self.recent_label, 1)
        self.recent_prev = button("", "left", "本次改动的上一处  Alt+↑", width=24, size=14)
        self.recent_next = button("", "right", "本次改动的下一处  Alt+↓", width=24, size=14)
        self.recent_prev.clicked.connect(lambda: self.step_change(-1))
        self.recent_next.clicked.connect(lambda: self.step_change(1))
        self.recent_count = label("", "accent")
        self.recent_count.setAlignment(ALIGN.AlignCenter)
        row.addWidget(self.recent_prev)
        row.addWidget(self.recent_count)
        row.addWidget(self.recent_next)
        self.recent_detail = button("逐处查看", tip="只查看上一次调整影响的段落", kind="link")
        self.recent_detail.clicked.connect(lambda: self.show_changes("recent"))
        row.addWidget(self.recent_detail)
        close = button("", "close", "隐藏提示。可在逐段中选「本次改动」", width=23, size=14)
        close.clicked.connect(self.recent_bar.hide)
        row.addWidget(close)
        pad.addWidget(card)
        root.addWidget(self.recent_bar)
        self.recent_bar.hide()

    def _refresh_revision(self):
        r = self.revision
        if r.title:
            self.intro.hide()
        self.recent_bar.setVisible(bool(r.title))
        self.recent_label.setText(r.title)
        self.recent_detail.setEnabled(bool(r.ids))
        self.recent_prev.setVisible(bool(r.ids))
        self.recent_next.setVisible(bool(r.ids))
        self._recent_position()

    def _recent_position(self):
        ids = self.revision.ids
        if not ids:
            self.recent_count.setText("页面" if self.revision.page_change else "")
        elif self.current in self.details.recent_ids:
            self.recent_count.setText(f"{ids.index(self.current) + 1} / {len(ids)}")
        else:
            self.recent_count.setText(f"{len(ids)} 处")
        self.recent_count.setToolTip(f"本次改动涉及 {len(ids)} 处，不含受保护的对象")

    def step_change(self, direction):
        ids = self.revision.ids
        if not ids:
            return
        self.recent_bar.show()
        if self.current in self.details.recent_ids:
            index = (ids.index(self.current) + direction) % len(ids)
        else:
            index = 0 if direction > 0 else -1
        self.jump_requested.emit(ids[index])

    def stop_pulse(self):
        self._pulse.stop()
        if not hasattr(self, "details"):
            return
        self._pulse_frame(0.0)
        for view in (*self.views, self.details.delegate):
            view.flashes = frozenset()

    def _flash(self, ids, selection=False):
        self.stop_pulse()
        if not ids or not self.isVisible() or not motion_allowed():
            return
        self.details.delegate.flashes = ids
        if selection:
            self.views[0].flashes = ids
        if self.fresh or selection:
            self.views[1].flashes = ids
        self._pulse.setDuration(720 if selection else 1420)
        self._pulse_frame(1.0)
        self._pulse.start()

    def _pulse_frame(self, value):
        if not hasattr(self, "details"):
            return
        self.details.delegate.strength = value
        if self.stack.currentIndex() == 1:
            self.details.view.viewport().update()
        for view in self.views:
            view.strength = value
            if view.flashes and view.isVisible():
                view.redraw_flash()

    def reset(self):
        self.stop_pulse()
        self.intro.hide()
        self.recent_bar.hide()
        self.revision = Revision()
        self._pending_flash = frozenset()
        self.details.recent_ids = frozenset()
        for view in self.views:
            view.clear()
            view.current = -1
        self.current = -1
        self.details.current = -1
        self.details.view.scrollToTop()
        self.details.filters.choose("all")
        self.details.category.choose("all")
        self.fresh = self.busy = self.stale = False
        self.proof_tick.stop()
        self.show_when_ready.setChecked(True)
        self.proof_error = ""
        self.pending_pages.clear()
        self.layout_mode = "split"
        self.trail.clear()
        self.future.clear()
        self.back_link.hide()
        self.active = 1
        self.stack.setCurrentIndex(1)
        self.segment.set("details")
        self._tools()

    def assign(self, blocks, revision=Revision()):
        self.blocks = blocks
        self.revision = revision
        self.details.recent_ids = frozenset(revision.ids)
        self._pending_flash = self.details.recent_ids
        if not revision.ids and self.details.filters.currentData() == "recent":
            self.details.filters.choose("all")
        self.details.assign(blocks)
        self._refresh_revision()
        if self.stack.currentIndex() == 1:
            self._flash(self.details.recent_ids)
        for v in self.views:
            if v.doc:
                v.bind_blocks(blocks)
        self._numbers()

    def _version_label(self):
        self.details.update_hint()
        self.details.view.viewport().update()
        title = self.titles[1]
        title.setText("上次分页" if self.stale else "排版后")
        skin(title, "color:" + ORANGE + ";" if self.stale else "")
        tip = (
            "当前页仍显示上一次生成的结果。逐段视图可先检查本次修改。" if self.stale else "当前排版副本的分页"
        )
        title.setToolTip(tip)
        self.after_symbol.setToolTip(tip)
        set_glyph(self.after_symbol, "alert" if self.stale else "check", ORANGE if self.stale else GREEN, 15)

    def invalidate(self):
        self.stop_pulse()
        self.fresh = False
        self.stale = bool(self.views[1].num_pages)
        self._version_label()
        self.status("版式已修改，待更新分页", "warning")

    def show_proof(self, before, after, engine="Word", switch=True, *, indexes=None):
        self.engine = engine
        if self.views[1].path != after:
            self.trail.clear()
            self.future.clear()
            self.back_link.hide()
        for i, (view, path) in enumerate(zip(self.views, (before, after))):
            view.load(path, self.blocks, indexes[i] if indexes else None)
        self.fresh, self.stale = True, False
        self.busy = False
        self.proof_error = ""
        self._version_label()
        if switch:
            self.change_mode(self.layout_mode)
        self.status(engine + " 分页", "ok")
        self._numbers()
        if self.current >= 0:
            self.select(self.current, source="load")
        if self.stack.currentIndex() == 0 and self._pending_flash:
            self._flash(self._pending_flash)
            self._pending_flash = frozenset()

    def _proof_clock(self):
        if not self.busy:
            return
        duration, remainder = divmod(self.proof_time.elapsed(), 1000)
        # 以实际耗时对齐下一秒。系统计时提前数毫秒时重试，避免整秒跳过或累积漂移。
        self.proof_tick.start(max(25, 1016 - remainder))
        suffix = f"   ·   {duration} 秒" if duration else ""
        self.doc_state.setText(self._phase_text + suffix)
        self.doc_state.setToolTip(self._phase_text + suffix + "。可继续检索和检查样式。")

    def _proof_toggle(self):
        self.show_when_ready.setVisible(self.busy and self.stack.currentIndex() == 1 and self.width() >= 462)
        key = {"before": "原稿", "split": "对照", "after": "排版后"}.get(self.layout_mode, "对照")
        self.show_when_ready.setText(f"完成后打开{key}")

    def status(self, text, kind="ok", tooltip=""):
        if kind == "loading" and not self.busy:
            self.proof_time.start()
            self.show_when_ready.setChecked(not self.views[0].doc)
        self.busy = kind == "loading"
        self._proof_toggle()
        self._phase_text = text
        if self.busy:
            self._proof_clock()
        else:
            self.proof_tick.stop()
            self.doc_state.setText(text)
        self.doc_state.setToolTip(tooltip or text)
        glyph_name, color = {
            "warning": ("alert", ORANGE),
            "loading": ("refresh", A),
            "ok": ("check", GREEN),
        }.get(kind, ("info", SUB))
        set_glyph(self.status_icon, glyph_name, color, 15)
        self.proof.setText(
            "取消分页"
            if self.busy
            else "查看分页"
            if self.fresh
            else "刷新分页"
            if self.stale
            else "生成分页"
        )
        self.proof.setIcon(icon("close" if self.busy else "refresh", size=14))
        self.proof.setToolTip(
            "取消后将保留逐段预览"
            if self.busy
            else "查看最新分页  F5    ·    强制重新生成  Ctrl+F5"
            if self.fresh
            else "使用本机 Word 或 LibreOffice 生成排版前后预览  F5"
        )

    def _proof_click(self):
        if self.busy:
            self.cancel_proof.emit()
        else:
            self.request_proof.emit()

    def _focus(self, side):
        self.active = side
        self._numbers()

    def _page_click(self, side, idx):
        self.active = side
        self.chosen.emit(idx)

    def change_mode(self, key):
        previous_details = self.stack.currentIndex() == 1
        if key != "details":
            self.layout_mode = key
            if not self.views[0].doc or not self.views[1].doc:
                self.segment.set("details")
                if not self.busy:
                    self.request_proof.emit()
                else:
                    self.show_when_ready.setChecked(True)
                    self._proof_toggle()
                    self.notify.emit("正在生成分页，完成后会自动打开。")
                return
            self.active = 0 if key == "before" else 1
            self.panes[0].setVisible(key != "after")
            self.panes[1].setVisible(key != "before")
            if key == "split":
                self.spread.setSizes([430, 430])
        self.segment.set(key)
        self.stack.setCurrentIndex(1 if key == "details" else 0)
        if key == "details":
            self.details.follow.start()
            if self.busy:
                self.show_when_ready.setChecked(False)
            self.details.select(self.current)
            self._flash(self.details.recent_ids)
        elif previous_details and self.current >= 0:
            self.select(self.current, "load")
        self._tools()
        self._resize.start()

    def _tools(self):
        vis = self.stack.currentIndex() == 0
        compact = self.width() < 609
        tiny = self.width() < 505
        self._proof_toggle()
        self.pager.setVisible(vis and bool(self.views[self.active].num_pages))
        for c in (self.minus, self.plus, self.zoom):
            c.setVisible(vis)
        self.sync.setVisible(vis and self.layout_mode == "split" and not tiny)
        self.marks.setVisible(vis and self.layout_mode != "before" and not compact)
        self.sep.setVisible(vis and not compact)
        self.fit.setVisible(vis and not compact)
        self.expand.setVisible(not tiny)
        self.sync.setText(" 联动" if self.width() >= 748 else "")
        self.sync.setFixedWidth(63 if self.width() >= 748 else 29)
        self.marks.setText(" 标记改动" if self.width() >= 748 else "")
        self.marks.setFixedWidth(86 if self.width() >= 748 else 29)
        self.intro_note.setVisible(self.width() >= 757)
        self.practice_numbers.setVisible(self.width() >= 525)
        self.recent_detail.setVisible(self.width() >= 495)
        self.segment.setMinimumWidth(178 if tiny else 212)
        self.segment.buttons["split"].setIcon(
            icon("compare", size=16) if not compact else type(icon("compare"))()
        )
        if tiny:
            self.segment.buttons["after"].setText("新稿")
        else:
            self.segment.buttons["after"].setText("排版后")
        self._numbers()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize"):
            self._tools()
            self._resize.start()

    def _link_menu(self, point):
        m = QMenu(self)
        for choice, title in ((True, "按内容联动"), (False, "按页码联动"), (None, "独立滚动")):
            a = m.addAction(title)
            a.setCheckable(True)
            a.setChecked(
                (self.sync.isChecked() and choice == self.content_sync)
                or (choice is None and not self.sync.isChecked())
            )
            a.triggered.connect(lambda _, c=choice: self._set_link(c))
        m.exec(self.sync.mapToGlobal(point))
        m.deleteLater()

    def _set_link(self, content):
        if content is not None:
            self.content_sync = content
        self.sync.setChecked(content is not None)
        self._sync(self.sync.isChecked())

    def _sync(self, on):
        self.sync.setIcon(icon("link" if on else "unlink", size=16))
        mode = "按内容" if self.content_sync else "按页码"
        self.sync.setToolTip(
            (mode + "联动。点击解除" if on else "点击开启" + mode + "联动") + "，右键切换联动方式"
        )
        if on:
            self._scroll(self.active, *self.views[self.active].position())

    def _mark(self, on):
        self.views[1]._clear_hover()
        self.views[1].mark = on
        self.views[1].viewport().update()

    def _scroll(self, side, page, y, x):
        if self._syncing:
            return
        self.active = side
        if self.sync.isChecked():
            self._syncing = True
            other = self.views[1 - side]
            if self.content_sync:
                page, y = linked_position(self.views[side], other, page, y)
            other.set_position(page, y, x)
            self._syncing = False
        self._numbers()

    def _numbers(self):
        view = self.views[self.active]
        if not view.num_pages:
            return
        for i, v in enumerate(self.views):
            n = v.current_page()
            landscape = v.num_pages and v.widths[n] > v.heights[n]
            self.page_nums[i].set_page(("横向   " if landscape else "") + f"{n + 1} / {v.num_pages}")
        current = view.current_page() + 1
        self.page.blockSignals(True)
        self.page.setRange(1, view.num_pages)
        if not self.page.hasFocus():
            self.page.setValue(current)
        self.page.blockSignals(False)
        self.total.setText("/ " + str(view.num_pages))
        self.prev.setEnabled(current > 1)
        self.next.setEnabled(current < view.num_pages)
        self.zoom.setText(f"{round(view.current_scale() * 100)}%")
        self.pager.setVisible(self.stack.currentIndex() == 0)
        self.page.setToolTip(
            ("原稿" if self.active == 0 else "排版后") + "页码 · 输入数字后按回车，Ctrl+G 跳页"
        )
        self.position_changed.emit()

    def _finish_page(self):
        if self.page.hasFocus():
            self.views[self.active].setFocus()
        self._numbers()

    def focus_page(self):
        if self.stack.currentIndex() == 1:
            self.change_mode(self.layout_mode)
        if self.page.isVisible():
            self.page.setFocus()
            self.page.selectAll()

    def _snapshot(self):
        return self.active, tuple(v.position() for v in self.views), self.current

    def _history(self, source, dest):
        if not source or self.stack.currentIndex() != 0:
            return
        dest.append(self._snapshot())
        side, positions, selected = source.pop()
        self.active = side if self.layout_mode == "split" else int(self.layout_mode == "after")
        if selected != self.current:
            self.chosen.emit(selected)
        self.pending_pages.clear()
        for view, pos in zip(self.views, positions):
            view.set_position(*pos)
        self.back_link.setVisible(bool(self.trail))
        self._numbers()

    def go_back(self):
        self._history(self.trail, self.future)

    def go_forward(self):
        self._history(self.future, self.trail)

    def _follow(self, side, target, spot):
        view = self.views[side]
        if target < 0 or target >= view.num_pages:
            return
        self.active = side
        self.trail.append(self._snapshot())
        self.trail = self.trail[-48:]
        self.future.clear()
        self.back_link.show()
        # 链接目标由 PDF 提供。取目标页内最近一行，以便定位另一边的同段内容。
        candidates = [
            (abs(r.top() - spot.y()), i)
            for i, r in view.anchor.pages.get(target, {}).items()
            if view.anchor.blocks[i].table < 0 and view.anchor.blocks[i].role != "toc"
        ]
        distance, idx = min(candidates, default=(999, -1))
        if distance > 24:
            idx = -1
        fraction = max(
            0.0,
            (spot.y() * view.page_scales[target] - view.viewport().height() * 0.22) / view.advances[target],
        )
        view.set_position(target, 0.0 if view.mode == "fit" else fraction)
        self._scroll(side, *view.position())
        self.chosen.emit(idx)
        self._numbers()

    def go(self, page):
        view = self.views[self.active]
        if not view.num_pages:
            return
        view.set_position(page)
        self._scroll(self.active, *view.position())

    def step(self, delta):
        if self.stack.currentIndex() == 1:
            bar = self.details.view.verticalScrollBar()
            bar.setValue(bar.value() + bar.pageStep() * delta)
            return
        self.go(self.views[self.active].current_page() + delta)

    def _double(self):
        self.set_zoom("width" if self.views[self.active].mode == "fit" else "fit")

    def _zoom_menu(self):
        menu = QMenu(self)
        for text, value in (
            ("适合整页", "fit"),
            ("适合宽度", "width"),
            ("50%", 0.5),
            ("75%", 0.75),
            ("100%", 1.0),
            ("125%", 1.25),
            ("150%", 1.5),
            ("200%", 2.0),
        ):
            menu.addAction(text).triggered.connect(lambda _, v=value: self.set_zoom(v))
        if self.width() < 610:
            menu.addSeparator()
            menu.addAction("标记改动").triggered.connect(self.marks.click)
            menu.addAction("切换联动滚动").triggered.connect(self.sync.click)
            menu.addAction("按页码联动" if self.content_sync else "按内容联动").triggered.connect(
                lambda: self._set_link(not self.content_sync)
            )
        menu.exec(self.zoom.mapToGlobal(self.zoom.rect().bottomLeft()))
        menu.deleteLater()

    def change_zoom(self, factor):
        self.set_zoom(min(3.0, max(0.18, self.views[self.active].current_scale() * factor)))

    def set_zoom(self, value):
        if self.stack.currentIndex() == 1:
            return
        for v in self.views:
            pos = v.position()
            if isinstance(value, str):
                v.mode = value
                if value == "fit":
                    pos = (pos[0], 0.0, 0.5)
            else:
                v.mode, v.zoom = "custom", value
            v.relayout(pos)
        self._resize.start()
        self._numbers()

    def select(self, idx, source="nav"):
        self.current = idx
        self.pending_pages.clear()
        for side, v in enumerate(self.views):
            v.current = idx
            v.viewport().update()
            if idx < 0 or not v.doc or self.stack.currentIndex() != 0:
                continue
            if source == "page" and self.active == side:
                continue
            if source == "page" and not self.sync.isChecked():
                continue
            if not v.go_block(idx):
                if v.index_timer.isActive():
                    self.pending_pages[side] = idx
                else:
                    v.go_block(idx, True)
        if source != "details":
            self.details.select(idx, force=self.stack.currentIndex() == 1)
        if idx >= 0 and source != "load":
            self._flash(frozenset((idx,)), selection=True)
        self._recent_position()
        self._numbers()

    def _after_index(self, side):
        if self.stack.currentIndex() == 1:
            self.details.view.viewport().update()
        self.indexed.emit()
        if side in self.pending_pages:
            idx = self.pending_pages[side]
            if self.views[side].go_block(idx, True):
                self.pending_pages.pop(side, None)
            self._numbers()

    def show_changes(self, mode, category="all"):
        self.change_mode("details")
        self.details.filters.choose(mode)
        self.details.category.choose(category)
        self.details.refresh()
        if self.current in self.details.model.lookup:
            self.details.select(self.current)
        else:
            self.details.view.scrollToTop()
        if mode == "recent":
            self._flash(self.details.recent_ids)

    def close_docs(self):
        self.proof_tick.stop()
        for v in self.views:
            v.clear()
