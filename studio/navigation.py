"""文档大纲、全文检索与待核对列表，使用虚拟列表避免逐段创建控件。"""

from __future__ import annotations
import re
from PyQt6.QtCore import (
    QEvent,
    QAbstractListModel,
    QModelIndex,
    QSize,
    Qt,
    QRectF,
    QRect,
    pyqtSignal,
    QTimer,
    QItemSelectionModel,
)
from PyQt6.QtGui import QPainter, QColor, QFontMetrics
from PyQt6.QtWidgets import (
    QWidget,
    QListView,
    QLineEdit,
    QStyledItemDelegate,
    QStyle,
    QAbstractItemView,
    QStackedWidget,
    QMenu,
)

from .presets import LABELS, HEADINGS
from .visual import (
    box,
    label,
    line,
    button,
    Segment,
    ui_font,
    icon,
    pixmap,
    setname,
    A,
    INK,
    SUB,
    MUTE,
    TINT,
    GREEN,
    ORANGE,
    ALIGN,
    SP,
)


class Blocks(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.blocks = []
        self.rows = []
        self.lookup = {}

    def assign(self, blocks, ids):
        self.beginResetModel()
        self.blocks = blocks
        self.rows = list(ids)
        self.lookup = {v: i for i, v in enumerate(self.rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        b = self.blocks[self.rows[index.row()]]
        if role == Qt.ItemDataRole.UserRole:
            return b
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return LABELS[b.role] + "  " + b.display[:160]
        if role == Qt.ItemDataRole.ToolTipRole:
            return "\n".join(
                x
                for x in (
                    b.display[:165],
                    LABELS[b.role] + " · " + b.reason,
                    b.outcome,
                    b.review,
                    "、".join(b.modified),
                )
                if x
            )
        return None


def draw_text(p, rect, text, px=13, color=INK, weight=400, align=ALIGN.AlignLeft, font=None):
    f = font or ui_font(px, weight)
    p.setFont(f)
    p.setPen(QColor(color))
    s = QFontMetrics(f).elidedText(
        text.replace("\t", "  ").replace("\n", " "), Qt.TextElideMode.ElideRight, max(1, int(rect.width()))
    )
    p.drawText(QRectF(rect), align | ALIGN.AlignVCenter, s)


def fill_round(p, rect, color, radius=6):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(rect), radius, radius)


class NavDelegate(QStyledItemDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        self.compact = True
        self.parents = set()
        self.closed = set()

    def sizeHint(self, option, idx):
        return QSize(100, 35 if self.compact else 54)

    def paint(self, p, option, index):
        b = index.data(Qt.ItemDataRole.UserRole)
        if not b:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        r = option.rect.adjusted(1, 1, -1, -1)
        if selected or hover:
            fill_round(p, r, TINT if selected else "#F0F2F7", 7)
        x, y, w, h = r.x() + 10, r.y(), r.width() - 18, r.height()
        color = A if selected else INK if b.heading and b.level <= 2 else "#464F63"
        if self.compact:
            level = b.level if b.role in HEADINGS else 0
            offset = min(42, max(0, (level - 1)) * 8)
            if level and b.id in self.parents:
                glyph_name = "right" if b.id in self.closed else "down"
                p.drawPixmap(x + offset - 4, y + (h - 14) // 2, pixmap(glyph_name, A if selected else SUB, 14))
            if level:
                offset += 13
            text = b.display
            prefix = re.match(r"^(\d+(?:\.\d+){0,8})[\s.、]+(.+)$", text)
            if level and b.list_label:
                n = min(w - offset - 46, QFontMetrics(ui_font(12, 500)).horizontalAdvance(b.list_label) + 10)
                draw_text(p, QRect(x + offset, y, n, h), b.list_label, 12, A if selected else SUB, 500)
                offset += n
                text = b.excerpt or b.text or LABELS[b.role]
            elif level and prefix:
                num = prefix[1]
                n = QFontMetrics(ui_font(12, 500)).horizontalAdvance(num) + 9
                draw_text(p, QRect(x + offset, y, n, h), num, 12, A if selected else SUB, 500)
                offset += n
                text = prefix[2]
            elif not level:
                which = "file" if b.role == "title" else "book" if b.role in ("ref_head", "toc") else "text"
                p.drawPixmap(x, y + (h - 15) // 2, pixmap(which, A if selected else SUB, 15))
                offset += 22
            draw_text(
                p,
                QRect(x + offset, y, w - offset - (15 if b.review else 0), h),
                text,
                14 if level <= 1 else 13,
                color,
                600 if selected or level <= 1 else 400,
            )
        else:
            role = LABELS[b.role]
            draw_text(
                p, QRect(x, y + 2, w - 44, 23), role, 12, ORANGE if b.review else A if selected else SUB, 550
            )
            status = (
                "保留"
                if b.skipped
                else "保护"
                if b.locked
                else "单独"
                if b.local
                else "已改"
                if b.modified
                else ""
            )
            if status and not b.review:
                draw_text(
                    p,
                    QRect(x + w - 45, y + 2, 42, 23),
                    status,
                    11,
                    GREEN if b.modified else MUTE,
                    400,
                    ALIGN.AlignRight,
                )
            draw_text(p, QRect(x, y + 24, w, 23), b.display, 13, color, 500 if selected else 400)
        if b.review:
            p.drawPixmap(x + w - 16, y + (h - 14) // 2 if self.compact else y + 6, pixmap("alert", ORANGE, 14))
        p.restore()


class Navigation(QWidget):
    chosen = pyqtSignal(int)
    inspect = pyqtSignal(int)
    hide_requested = pyqtSignal()
    keep_requested = pyqtSignal(list, bool)
    classify_requested = pyqtSignal(list, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("left")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(215)
        self.setMaximumWidth(460)
        self.blocks = []
        self.stats = {}
        self.current = -1
        self.filter_key = "all"
        layout = box(self, True, (0, 0, 0, 0))
        hd = box(margin=(17, 12, 12, 9), gap=6)
        hd.addWidget(label("文档导航", "title"))
        hd.addStretch()
        self.close_side = button("", "sidebar", "收起文档导航  Ctrl+1")
        self.close_side.clicked.connect(self.hide_requested)
        hd.addWidget(self.close_side)
        layout.addLayout(hd)
        outer = box(vertical=True, margin=(13, 0, 13, 8), gap=11)
        self.segment = Segment([("outline", "大纲"), ("all", "全文"), ("review", "待核对")])
        self.segment.changed.connect(self._switch)
        self.segment.buttons["review"].setToolTip("只查看建议人工确认的段落")
        outer.addWidget(self.segment)
        search = box(gap=5)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索全文   Ctrl+F")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", MUTE, 15), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setAccessibleName("检索标题和正文")
        self.search.setMinimumWidth(40)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(110)
        self.debounce.timeout.connect(self._search)
        self.search.textChanged.connect(lambda: self.debounce.start())
        self.search.returnPressed.connect(self._next_match)
        self.filter = button("", "tune", "筛选类别或更改状态", size=16, width=28)
        self.filter.clicked.connect(self._filter_menu)
        search.addWidget(self.search, 1)
        search.addWidget(self.filter)
        outer.addLayout(search)
        layout.addLayout(outer)
        self.notice = setname(QWidget(), "notice")
        bar = box(self.notice, margin=(17, 1, 12, 4))
        self.summary = label("", "small")
        bar.addWidget(self.summary, 1)
        self.reset = button("清除", tip="清除所有筛选条件", kind="link")
        self.reset.clicked.connect(lambda: self.set_filter("all"))
        bar.addWidget(self.reset)
        self.notice.hide()
        layout.addWidget(self.notice)
        self.stack = QStackedWidget()
        self.view = QListView()
        self.view.setContentsMargins(0, 0, 0, 0)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setAccessibleName("文档结构")
        self.model = Blocks(self)
        self.delegate = NavDelegate(self.view)
        self.view.setModel(self.model)
        self.view.setItemDelegate(self.delegate)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context)
        self.view.selectionModel().currentChanged.connect(self._chosen)
        self.view.doubleClicked.connect(lambda idx: self.inspect.emit(idx.data(Qt.ItemDataRole.UserRole).id))
        self.view.setToolTip("单击定位，双击核对，按住 Ctrl 或 Shift 多选")
        self.stack.addWidget(self.view)
        self.empty = label("尚未打开文稿", "caption")
        self.empty.setAlignment(ALIGN.AlignCenter)
        self.empty.setWordWrap(True)
        self.stack.addWidget(self.empty)
        wrap = box(margin=(9, 0, 5, 10))
        wrap.addWidget(self.stack)
        layout.addLayout(wrap, 1)
        layout.addWidget(line())
        foot = box(vertical=True, margin=(15, 14, 15, 12), gap=9)
        heading = box(gap=6)
        heading.addWidget(label("文档概览", "captionDark"))
        heading.addStretch()
        self.depth = label("", "small")
        heading.addWidget(self.depth)
        foot.addLayout(heading)
        facts = box(gap=1)
        self.facts = {}
        for key, title, ico in (
            ("formula", "公式", "formula"),
            ("picture", "图形", "image"),
            ("table", "表格", "table"),
        ):
            w = button("0", ico, "查看" + title, "ghost", 16)
            w.setSizePolicy(SP.Expanding, SP.Fixed)
            w.clicked.connect(lambda _, k=key: self.set_filter(k))
            self.facts[key] = w
            if key != "formula":
                facts.addWidget(line(True))
            facts.addWidget(w, 1)
        foot.addLayout(facts)
        layout.addLayout(foot)

    def _fold(self, idx):
        if idx not in self.delegate.parents:
            return
        if idx in self.delegate.closed:
            self.delegate.closed.remove(idx)
        else:
            self.delegate.closed.add(idx)
        pos = self.view.verticalScrollBar().value()
        self.refresh()
        self.view.verticalScrollBar().setValue(pos)

    def eventFilter(self, obj, event):
        if hasattr(self, "delegate") and self.delegate.compact:
            if (
                obj is self.view.viewport()
                and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                q = self.view.indexAt(event.position().toPoint())
                if q.isValid():
                    b = q.data(Qt.ItemDataRole.UserRole)
                    x = 8 + min(42, max(0, b.level - 1) * 8)
                    if b.id in self.delegate.parents and x - 4 <= event.position().x() <= x + 16:
                        self._fold(b.id)
                        return True
            if (
                obj is self.view
                and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right)
            ):
                v = self.view.currentIndex()
                if v.isValid():
                    idx = self.model.rows[v.row()]
                    if idx in self.delegate.parents and (event.key() == Qt.Key.Key_Right) == (
                        idx in self.delegate.closed
                    ):
                        self._fold(idx)
                        return True
        return super().eventFilter(obj, event)

    def _to_depth(self, depth):
        self.segment.set("outline")
        self.delegate.closed = {i for i in self.delegate.parents if self.blocks[i].level >= depth}
        self._switch()

    def _filter_menu(self):
        m = QMenu(self)
        if self.delegate.parents:
            levels = m.addMenu("展开大纲到…")
            for lvl in range(1, min(self.stats.get("max_level", 1), 9)):
                levels.addAction(f"第 {lvl} 级").triggered.connect(lambda _, n=lvl: self._to_depth(n))
            levels.addAction("展开所有标题").triggered.connect(lambda: self._to_depth(9))
            m.addSeparator()
        for k, txt in self.categories().items():
            if k == "heading":
                m.addSeparator()
            a = m.addAction(txt)
            a.setCheckable(True)
            a.setChecked(self.filter_key == k and self.segment.value() == "all")
            a.triggered.connect(lambda _, val=k: self.set_filter(val))
        m.exec(self.filter.mapToGlobal(self.filter.rect().bottomLeft()))
        m.deleteLater()

    @staticmethod
    def categories():
        return {
            "all": "全部段落",
            "change": "已有改动",
            "keep": "保留原样",
            "single": "单独调整",
            "protected": "受保护内容",
            "heading": "各级标题",
            "formula": "含公式",
            "picture": "图片与图表",
            "table": "表格",
            "caps": "图表题注",
            "body": "正文",
            "ref": "参考文献",
            "cell": "表格文字",
        }

    def _context(self, pt):
        idx = self.view.indexAt(pt)
        if not idx.isValid():
            return
        if not self.view.selectionModel().isSelected(idx):
            self.view.setCurrentIndex(idx)
        ids = [i.data(Qt.ItemDataRole.UserRole).id for i in self.view.selectedIndexes()]
        editable = [i for i in ids if not self.blocks[i].locked]
        m = QMenu(self)
        m.addAction("查看识别依据与改动").triggered.connect(
            lambda: self.inspect.emit(idx.data(Qt.ItemDataRole.UserRole).id)
        )
        if editable:
            m.addSeparator()
            m.addAction(f"保留原样  ·  {len(editable)} 项").triggered.connect(
                lambda: self.keep_requested.emit(editable, True)
            )
            m.addAction("恢复自动排版").triggered.connect(lambda: self.keep_requested.emit(editable, False))
            candidates = [
                i for i in editable if self.blocks[i].kind == "paragraph" and self.blocks[i].role != "picture"
            ]
            if candidates:
                sub = m.addMenu("指定段落类别")
                for role in (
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
                ):
                    sub.addAction(LABELS[role]).triggered.connect(
                        lambda _, r=role: self.classify_requested.emit(candidates, r)
                    )
        m.exec(self.view.viewport().mapToGlobal(pt))
        m.deleteLater()

    def _chosen(self, index, _prev):
        if index.isValid():
            self.current = self.model.rows[index.row()]
            self.chosen.emit(self.current)

    def _next_match(self):
        if self.debounce.isActive():
            self.debounce.stop()
            self._search()
        if self.model.rows:
            row = (self.view.currentIndex().row() + 1) % len(self.model.rows)
            self.view.setCurrentIndex(self.model.index(row))

    def _switch(self, _=None):
        self.filter_key = "all"
        self.search.clear()
        self.refresh()

    def _search(self):
        if self.search.text().strip() and self.segment.value() == "outline":
            self.segment.set("all")
        self.refresh()

    def set_filter(self, key):
        self.segment.set("all")
        self.filter_key = key
        self.search.clear()
        self.refresh()

    def choose(self, idx, scroll=True):
        self.current = idx
        selection = self.view.selectionModel()
        selection.blockSignals(True)
        if (
            scroll
            and self.delegate.compact
            and 0 <= idx < len(self.blocks)
            and self.blocks[idx].heading
            and idx not in self.model.lookup
        ):
            selection.blockSignals(False)
            self.delegate.closed.clear()
            self.refresh()
            selection.blockSignals(True)
        if idx in self.model.lookup:
            q = self.model.index(self.model.lookup[idx])
            selection.setCurrentIndex(q, QItemSelectionModel.SelectionFlag.ClearAndSelect)
            if scroll:
                self.view.scrollTo(q)
        else:
            selection.clear()
        selection.blockSignals(False)
        self.view.viewport().update()

    def assign(self, result, reset=False):
        self.blocks = result.blocks
        self.stats = result.stats
        heads = [b for b in self.blocks if b.heading]
        self.delegate.parents = {
            b.id
            for b, c in zip(heads, heads[1:])
            if b.role in HEADINGS and c.role in HEADINGS and c.level > b.level
        }
        self.delegate.closed.intersection_update(self.delegate.parents)
        if reset:
            self.delegate.closed.clear()
            self.search.clear()
            self.filter_key = "all"
            self.current = -1
            self.segment.set("outline" if any(b.heading for b in self.blocks) else "all")
        n = self.stats["review"]
        self.segment.buttons["review"].setText("核对 " + str(n) if n else "核对")
        self.segment.buttons["review"].setToolTip(f"{n} 处建议人工核对")
        self.depth.setText(
            f"{self.stats['headings']} 个标题  ·  {self.stats['max_level']} 级"
            if self.stats["headings"]
            else "无标题"
        )
        for key, k, title in (
            ("formula", "formulas", "公式"),
            ("picture", "figures", "图形"),
            ("table", "tables", "表格"),
        ):
            self.facts[key].setText(str(self.stats[k]))
            self.facts[key].setToolTip(f"{title} {self.stats[k]} 个，点击查看所在段落")
        self.refresh()

    def refresh(self):
        mode = self.segment.value()
        keyword = self.search.text().strip().casefold()
        k = self.filter_key
        ids = []
        folded_level = None
        for b in self.blocks:
            if b.role == "blank":
                continue
            if mode == "outline" and not (b.heading or b.kind == "group" and b.role == "toc"):
                continue
            if mode == "outline":
                if folded_level and b.role in HEADINGS and b.level > folded_level:
                    continue
                folded_level = b.level if b.id in self.delegate.closed else None
            if mode == "review" and not b.review:
                continue
            if mode == "all" and k != "all":
                match = {
                    "change": b.modified,
                    "keep": b.skipped,
                    "single": b.local,
                    "protected": b.locked,
                    "heading": b.role in HEADINGS,
                    "formula": b.formula or b.role == "equation",
                    "picture": b.figures,
                    "table": b.kind == "table",
                    "caps": b.role in ("figcap", "tabcap"),
                }.get(k, b.role == k)
                if not match:
                    continue
            if (
                keyword
                and keyword not in (b.display + " " + b.text + " " + LABELS[b.role] + " " + b.style).casefold()
            ):
                continue
            ids.append(b.id)
        self.notice.setVisible(mode != "outline" and (bool(keyword) or k != "all"))
        self.summary.setText(f"{self.categories()[k]}  ·  {len(ids)} 项")
        self.delegate.compact = mode == "outline"
        self.model.assign(self.blocks, ids)
        self.stack.setCurrentIndex(0 if ids else 1)
        self.empty.setText(
            "未找到匹配内容"
            if keyword or k != "all"
            else "没有待核对的段落"
            if mode == "review"
            else "未识别到标题\n可在「全文」中指定级别"
        )
        self.choose(self.current, False)
