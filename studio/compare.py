"""按改动而非页码校对。一对图像只来自当前文稿实际分页，切换条目时丢弃。"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
import unicodedata

from PyQt6.QtCore import Qt, QSize, QRectF, QRect, QTimer, QModelIndex, QAbstractListModel
from PyQt6.QtGui import QKeySequence, QShortcut, QPainter, QColor, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QWidget,
    QFrame,
    QLineEdit,
    QListView,
    QStyledItemDelegate,
    QStyle,
    QAbstractItemView,
    QBoxLayout,
    QProgressBar,
    QTextBrowser,
)
from .media import inline_marker
from .visual import (
    box,
    label,
    button,
    Combo,
    Segment,
    CheckRow,
    ElidedLabel,
    glyph,
    setname,
    line,
    SP,
    A,
    INK,
    GREEN,
    SUB,
    TINT,
)
from .navigation import fill_round, draw_text
from .presets import LABELS
from .changes import readable_delta, compute_target
from .fragments import _strip
from .anchors import indexed_text, clean_text


def title(b):
    if b.number_changes:
        return " · ".join(b.number_changes)
    if b.table >= 0 and b.role == "equation":
        return "公式表格"
    return LABELS.get(b.role, b.role)


def annotation(b):
    delta = readable_delta(b.original, compute_target(b), 5) if b.target else ""
    return b.number_note or delta or b.outcome or "、".join(b.modified) or b.reason


def matches(b, group, recent):
    if group == "numbers":
        return bool(b.number_changes)
    if group == "refs":
        return any(x in b.number_changes for x in ("手打引用", "交叉引用"))
    if group == "figures":
        return b.role in ("figcap", "tabcap", "picture", "table") or b.has_figure
    if group == "math":
        return b.contains_formula or b.role == "equation" or b.math_kind
    if group == "headings":
        return b.heading
    if group == "recent":
        return b.id in recent
    return True


@dataclass(slots=True)
class Slice:
    image: object = None
    rect: object = None
    page: int = -1
    note: str = ""


def number_markers(doc, page, b, side, location):
    """只标记能在该段定位附近严格复现的编号。段落重复且无法区分时退回段落节选。"""
    if not b.number_ranges or b.role == "equation" or b.math_kind == "numbered":
        return ()
    text = b.number_text.replace(inline_marker(b), "") if side else b.text
    sample = clean_text(text)
    if len(sample) < 2:
        return ()
    raw = doc.getAllText(page).text()
    normalized, indices = indexed_text(raw)
    hits = []
    start = normalized.find(sample)
    # 多次出现相同短句时用已定位段落的垂直范围交叉校验。
    tries = 0
    while start != -1 and tries < 64:
        tries += 1
        found = []
        for entry in b.number_ranges:
            left, right = entry[2:] if side else entry[:2]
            if not 0 <= left < right <= len(sample):
                return ()
            pos = indices[start + left]
            end = indices[start + right - 1] + 1
            rect = doc.getSelectionAtIndex(page, pos, end - pos).boundingRectangle()
            if rect.isEmpty() or rect.height() > max(50, location.height() * 1.7):
                continue
            found.append(rect)
        if found and any(location.adjusted(-1000, -4, 1000, 4).intersects(r) for r in found):
            hits.append(found)
            if len(hits) > 1:
                return ()
        start = normalized.find(sample, start + len(sample))
    return tuple(hits[0]) if len(hits) == 1 and start == -1 else ()


def excerpt(view, b, side, whole):
    """文字仅用此段的确定坐标。没有可靠定位时不拿相邻段落冒充。"""
    if not view.doc:
        return Slice(note="尚未生成分页")
    anchor = view.anchor
    item = anchor.locations.get(b.id) or anchor.bookmarks.get(b.id)
    if not whole and b.role in ("picture", "table"):
        obj = view.object_image(b.id, side)
        parent = anchor.locate(b.id)
        if obj is not None and parent:
            return Slice(obj, None, parent[0], "表头节选" if b.role == "table" else "图形节选")
    if not item:
        return Slice(note="正在定位" if view.index_timer.isActive() else "未找到可靠位置")
    page, rect = item
    if not 0 <= page < view.num_pages or not rect or rect.isEmpty():
        return Slice(note="此处不支持节选")
    if b.id in anchor.equation_lines and not whole:
        img = view.formula_image(b.id)
        if img is not None:
            return Slice(img, None, page, "独立公式")
    size = view.doc.pagePointSize(page)
    if min(size.width(), size.height()) < 50:
        return Slice(note="页尺寸异常")
    scale = min(2.7, 1750 / size.width(), 4800 / size.height())
    if whole:
        scale = min(scale, 850 / size.width(), 1000 / size.height())
    full = (size * scale).toSize()
    x, y = full.width() / size.width(), full.height() / size.height()
    if min(x, y) <= 0:
        return Slice(note="不能渲染该页")
    markers = number_markers(view.doc, page, b, side, rect) or (rect,)
    box = QRectF(markers[0])
    for extra in markers[1:]:
        box = box.united(extra)
    if whole:
        top = 0
        im = view.doc.render(page, full)
    else:
        height = min(162, max(92, box.height() + 59))
        center = box.top() + min(box.height() / 2, height / 3)
        top = max(0, min(full.height() - round(height * y), round((center - height / 2) * y)))
        bottom = min(full.height(), top + round(height * y))
        if bottom <= top:
            return Slice(note="区域过小")
        im = _strip(view.doc, page, full, top, bottom)
    if im is None or im.isNull():
        return Slice(note="无法读取此页")
    marks = tuple(
        QRectF(r.left() * x, r.top() * y - top, r.width() * x, r.height() * y).intersected(QRectF(im.rect()))
        for r in markers
    )
    return Slice(
        im,
        marks,
        page,
        "整页" if whole else "编号位置" if b.number_ranges and markers != (rect,) else "段落节选",
    )


class Queue(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        if not index.isValid() or index.row() >= len(self.rows):
            return
        b = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return b
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"{title(b)}   {b.after_display[:80]}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"第 {b.id + 1} 项   {title(b)}\n{b.after_display[:160]}\n{annotation(b)}"

    def assign(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class ChangeCard(QStyledItemDelegate):
    def __init__(self, parent, seen):
        super().__init__(parent)
        self.seen = seen

    def sizeHint(self, opt, index):
        return QSize(128, 64)

    def paint(self, p, opt, index):
        b = index.data(Qt.ItemDataRole.UserRole)
        if not b:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect.adjusted(1, 2, -2, -2)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        if selected or opt.state & QStyle.StateFlag.State_MouseOver:
            fill_round(p, r, TINT if selected else "#F0F1F3", 10)
        x, y, w = r.left() + 10, r.top(), r.width() - 20
        done = b.id in self.seen
        draw_text(p, QRect(x, y + 6, w - 56, 21), title(b), 13, A if selected else INK, 600)
        draw_text(
            p,
            QRect(x + w - 56, y + 6, 56, 21),
            "已核对" if done else f"{b.id + 1:03d}",
            12,
            GREEN if done else SUB,
            500,
            Qt.AlignmentFlag.AlignRight,
        )
        draw_text(p, QRect(x, y + 30, w, 22), b.number_note or b.after_display, 12, A if selected else SUB)
        p.restore()


class PaperPiece(QWidget):
    def __init__(self, color):
        super().__init__()
        self.color = color
        self.slice = Slice()
        self.setMinimumSize(60, 50)
        self.setSizePolicy(SP.Expanding, SP.Expanding)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        fill_round(p, area, "#EBEDF0", 9)
        image = self.slice.image
        if image is None:
            draw_text(p, self.rect(), self.slice.note, 13, SUB, 400, Qt.AlignmentFlag.AlignCenter)
            return
        k = min((area.width() - 16) / image.width(), (area.height() - 14) / image.height(), 1.2)
        width, height = image.width() * k, image.height() * k
        r = QRectF((area.width() - width) / 2, (area.height() - height) / 2, width, height)
        p.fillRect(r, QColor("white"))
        p.drawImage(r, image)
        for marker in self.slice.rect or ():
            if marker.isEmpty():
                continue
            clip = QRectF(
                r.left() + marker.x() * k, r.top() + marker.y() * k, marker.width() * k, marker.height() * k
            )
            focus = clip.adjusted(-4, -2.5, 4, 2.5).intersected(r)
            wash = QColor(self.color)
            wash.setAlpha(18)
            p.setBrush(wash)
            p.setPen(QPen(QColor(self.color), 1.35))
            p.drawRoundedRect(focus, 4, 4)
            if focus.width() > width * 0.3:
                p.fillRect(
                    QRectF(max(r.x() + 3, focus.x() - 9), focus.y(), 3, focus.height()), QColor(self.color)
                )


class Half(QFrame):
    def __init__(self, after):
        super().__init__()
        self.setMinimumWidth(120)
        self.setSizePolicy(SP.Ignored, SP.Expanding)
        layout = box(self, True, gap=6)
        header = box(gap=8)
        header.addWidget(glyph("check" if after else "file", GREEN if after else A, 15))
        heading = label("排版后" if after else "原稿", "success" if after else "accent")
        header.addWidget(heading)
        self.meta = ElidedLabel("", "small")
        header.addWidget(self.meta, 1)
        layout.addLayout(header)
        self.paper = PaperPiece(GREEN if after else A)
        layout.addWidget(self.paper, 1)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(False)
        self.text.setOpenLinks(False)
        self.text.setMinimumHeight(40)
        self.text.setSizePolicy(SP.Ignored, SP.Expanding)
        self.text.hide()
        layout.addWidget(self.text, 1)

    def display(self, b, data, text, after):
        self.paper.slice = data
        self.paper.setVisible(not text)
        self.text.setVisible(text)
        head = f"第 {data.page + 1} 页   ·   " if data.page >= 0 else ""
        self.meta.setText(head + data.note)
        if not text:
            self.paper.update()
            return
        # 只渲染转义后的节选，避免把文档中的链接或 HTML 当成指令。
        content = (b.after_display if after else b.display) or "当前对象没有文本"
        if b.number_text and not after:
            content = b.number_source or b.text or b.display
        body = text_excerpt(content, b, after)
        self.text.setHtml('<div style="font-size:16px;line-height:150%">' + body + "</div>")
        self.text.verticalScrollBar().setValue(0)


def text_excerpt(content, b, after):
    """文字校对和 PDF 共用编号区间。原文始终转义，无法对齐时不猜位置。"""

    def plain(value):
        return escape(value).replace("\n", "<br>").replace("\t", "　")

    if not b.number_ranges or len(content) > 64000:
        return plain(content)
    sample = b.number_text if after else (b.number_source or b.text)
    marker = inline_marker(b)
    source = clean_text(sample.replace(marker, ""))
    norm = []
    indexes = []
    skip_to = 0
    for pos, c in enumerate(content):
        if pos < skip_to:
            continue
        if c == "〔" and content.startswith(marker, pos):
            skip_to = pos + len(marker)
            continue
        for char in unicodedata.normalize("NFKC", c).lower():
            if char.isalnum():
                norm.append(char)
                indexes.append(pos)
    if "".join(norm) != source:
        return plain(content)
    ink, bg = ("#005643", "#CCF4E6") if after else ("#004396", "#D9EAFF")
    parts = []
    cursor = 0
    for span in b.number_ranges:
        left, right = span[2:] if after else span[:2]
        if not 0 <= left < right <= len(indexes):
            return plain(content)
        start, end = indexes[left], indexes[right - 1] + 1
        if start < cursor:
            return plain(content)
        parts.append(plain(content[cursor:start]))
        parts.append(
            f'<span style="font-weight:600;color:{ink};background-color:{bg}">'
            + plain(content[start:end])
            + "</span>"
        )
        cursor = end
    return "".join(parts) + plain(content[cursor:])


class CompareDialog(QDialog):
    def __init__(self, parent, seen, initial=-1):
        super().__init__(parent)
        self.setWindowTitle("逐项校对改动")
        self.setMinimumSize(786, 533)
        screen = self.screen().availableGeometry()
        self.resize(min(1200, screen.width() - 38), min(800, screen.height() - 55))
        self.stage = parent.stage
        self.source = parent.source
        self.report = parent.result
        self.seen = seen
        self.jump_to = -1
        self.items = [b for b in self.report.blocks if b.modified]
        self.recent = self.stage.details.recent_ids
        self.queued = QTimer(self)
        self.queued.setSingleShot(True)
        self.queued.timeout.connect(self.show_diff)
        self.searching = QTimer(self)
        self.searching.setSingleShot(True)
        self.searching.timeout.connect(self.refresh)
        layout = box(self, True)
        header = box(margin=(21, 14, 21, 13), gap=10)
        header.addWidget(glyph("compare", A, 23))
        header.addWidget(label("逐项校对改动", "title"))
        header.addSpacing(8)
        self.heading = ElidedLabel(self.source.title, "caption")
        header.addWidget(self.heading, 1)
        self.progress = label("", "captionDark")
        header.addWidget(self.progress)
        self.gauge = QProgressBar()
        self.gauge.setTextVisible(False)
        self.gauge.setFixedSize(118, 5)
        self.gauge.setRange(0, max(1, len(self.items)))
        header.addWidget(self.gauge)
        layout.addLayout(header)
        layout.addWidget(line())
        center = box(gap=0)
        self.rail = setname(QWidget(), "left")
        self.rail.setFixedWidth(248)
        left = box(self.rail, True, margin=(12, 16, 11, 12), gap=10)
        self.scope = Combo()
        self.scope.setSizePolicy(SP.Ignored, SP.Fixed)
        self.scope.setAccessibleName("按改动类型筛选")
        for group, text in (
            ("all", "全部改动"),
            ("numbers", "编号与引用"),
            ("refs", "仅引用"),
            ("math", "公式"),
            ("figures", "图表与题注"),
            ("headings", "标题"),
            ("recent", "最近一次调整"),
        ):
            count = sum(bool(matches(b, group, self.recent)) for b in self.items)
            if group == "all" or count:
                self.scope.addItem(f"{text}   ·   {count}", group)
        if (
            self.recent
            and self.scope.findData("numbers") >= 0
            and all(self.report.blocks[i].number_changes for i in self.recent)
        ):
            self.scope.choose("numbers")
        left.addWidget(self.scope)
        self.query = QLineEdit()
        self.query.setPlaceholderText("查原文、改后文字或编号")
        self.query.setClearButtonEnabled(True)
        self.query.setAccessibleName("校对内容搜索")
        self.query.textChanged.connect(lambda: self.searching.start(120))
        left.addWidget(self.query)
        self.unread = CheckRow("仅看未核对")
        self.unread.toggled.connect(self.refresh)
        left.addWidget(self.unread)
        self.queue = QListView()
        self.queue.setAccessibleName("排版改动")
        self.queue.setUniformItemSizes(True)
        self.queue.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.queue.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue.setMouseTracking(True)
        self.model = Queue(self)
        self.queue.setModel(self.model)
        self.queue.setItemDelegate(ChangeCard(self.queue, self.seen))
        self.queue.selectionModel().currentChanged.connect(self.select)
        left.addWidget(self.queue, 1)
        center.addWidget(self.rail)
        center.addWidget(line(True))
        content = box(vertical=True, margin=(21, 15, 21, 14), gap=10)
        top = box(gap=10)
        self.role = ElidedLabel("", "title")
        top.addWidget(self.role, 1)
        self.mode = Segment([("clip", "局部"), ("full", "整页"), ("text", "文字")], "clip")
        self.mode.setFixedWidth(218)
        self.mode.changed.connect(self.show_diff)
        top.addWidget(self.mode)
        content.addLayout(top)
        self.summary = setname(QFrame(), "note")
        info = box(self.summary, True, margin=(13, 9, 13, 10), gap=3)
        self.note = ElidedLabel("", "accent")
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.note)
        self.info = ElidedLabel("", "captionDark")
        info.addWidget(self.info)
        content.addWidget(self.summary)
        self.pair = QWidget()
        self.sections = box(self.pair, True, gap=10)
        self.halves = [Half(False), Half(True)]
        for section in self.halves:
            self.sections.addWidget(section, 1)
        content.addWidget(self.pair, 1)
        self.empty = label("", "caption")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        content.addWidget(self.empty, 1)
        bottom = box(gap=6)
        self.help = ElidedLabel("", "small")
        bottom.addWidget(self.help, 1)
        self.return_btn = button(
            "定位到文稿", "link", "返回工作台并定位到这一处", kind="link", size=14, color=A
        )
        self.return_btn.clicked.connect(self.locate)
        bottom.addWidget(self.return_btn)
        content.addLayout(bottom)
        center.addLayout(content, 1)
        layout.addLayout(center, 1)
        layout.addWidget(line())
        bottom = box(margin=(15, 11, 19, 13), gap=8)
        self.prev = button("", "left", "上一处    Alt+↑", width=30)
        self.next = button("", "right", "下一处    Alt+↓", width=30)
        self.pos = label("", "caption")
        self.pos.setMinimumWidth(58)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        bottom.addWidget(self.prev)
        bottom.addWidget(self.pos)
        bottom.addWidget(self.next)
        bottom.addStretch()
        self.mark = button("标为已核对", kind="flat")
        self.mark.clicked.connect(self.toggle)
        self.done_btn = button("核对并下一处", "check", "标为已核对并继续   Ctrl+Enter", "primary", 15)
        self.done_btn.clicked.connect(self.confirm)
        exit_button = button("关闭", kind="flat")
        exit_button.clicked.connect(self.reject)
        bottom.addWidget(self.mark)
        bottom.addWidget(self.done_btn)
        bottom.addSpacing(4)
        bottom.addWidget(exit_button)
        layout.addLayout(bottom)
        self.scope.activated.connect(self.refresh)
        for key, fn in (
            ("Ctrl+F", self.query.setFocus),
            ("Alt+Down", lambda: self.step(1)),
            ("Alt+Up", lambda: self.step(-1)),
            ("Ctrl+Return", self.confirm),
            ("Ctrl+Enter", self.confirm),
            ("Ctrl+L", self.locate),
        ):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.stage.indexed.connect(self.rerender)
        self.refresh(initial=initial)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.rail.setFixedWidth(249 if self.width() >= 1024 else 210)
        self.gauge.setVisible(self.width() > 890)

    def current(self):
        return self.queue.currentIndex().data(Qt.ItemDataRole.UserRole)

    def refresh(self, *_, initial=None):
        self.searching.stop()
        if initial is None:
            b = self.current()
            initial = b.id if b else -1
        term = self.query.text().strip().casefold()
        group = self.scope.currentData()
        rows = [
            b
            for b in self.items
            if matches(b, group, self.recent)
            and (not self.unread.isChecked() or b.id not in self.seen)
            and (
                not term
                or term
                in (
                    b.display
                    + " "
                    + b.after_display
                    + " "
                    + title(b)
                    + " "
                    + b.number_note
                    + " "
                    + " ".join(b.modified)
                ).casefold()
            )
        ]
        self.model.assign(rows)
        if rows:
            pos = next((i for i, b in enumerate(rows) if b.id >= initial), 0)
            self.queue.setCurrentIndex(self.model.index(pos, 0))
            self.queue.scrollTo(self.model.index(pos, 0), QAbstractItemView.ScrollHint.PositionAtCenter)
        else:
            self.select()

    def _status(self):
        b = self.current()
        pos = self.queue.currentIndex().row()
        size = len(self.model.rows)
        self.pos.setText(f"{pos + 1} / {size}")
        self.pos.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prev.setEnabled(pos > 0)
        self.next.setEnabled(pos >= 0 and pos + 1 < size)
        self.progress.setText(f"已核对 {len(self.seen)} / {len(self.items)}")
        self.gauge.setValue(len(self.seen))
        self.mark.setEnabled(bool(b))
        self.done_btn.setEnabled(bool(b))
        self.mark.setText("取消已核对" if b and b.id in self.seen else "标为已核对")
        self.return_btn.setEnabled(bool(b))
        self.mode.setEnabled(bool(b))
        self.queue.viewport().update()

    def select(self, *_):
        b = self.current()
        self._status()
        self.empty.setVisible(not b)
        self.pair.setVisible(bool(b))
        self.summary.setVisible(bool(b))
        self.role.setText(f"第 {b.id + 1} 项   ·   {title(b)}" if b else "当前范围")
        self.queued.stop()
        if not b:
            self.empty.setText(
                "当前范围已核对完。取消「仅看未核对」可回看。"
                if self.unread.isChecked() and not self.query.text()
                else "没有匹配的改动。试试其他关键词或切换范围。"
            )
            self.help.clear()
            return
        self.note.setText(annotation(b))
        self.info.setText(
            ("、".join(b.modified) if not b.number_note else b.after_display).replace("\n", "  ")
        )
        self.queued.start(25)

    def rerender(self):
        if self.isVisible():
            self.queued.start(75)

    def show_diff(self, *_):
        self.queued.stop()
        b = self.current()
        if not b:
            return
        mode = self.mode.value()
        fresh = self.stage.fresh and not self.stage.stale and self.report is self.parent().result
        data = [Slice(note="段落文字"), Slice(note="段落文字")]
        if fresh and mode != "text":
            data = [excerpt(v, b, i, mode == "full") for i, v in enumerate(self.stage.views)]
        text = mode == "text" or any(x.image is None for x in data)
        self.sections.setDirection(
            QBoxLayout.Direction.LeftToRight
            if mode == "full" and not text
            else QBoxLayout.Direction.TopToBottom
        )
        if text:
            if mode == "text":
                hint = "仅对照文字，实际字形和位置以 Word 分页为准。"
            elif not fresh:
                hint = "尚无最新分页，先对照文字。回到工作台刷新分页后可看局部。"
            else:
                hint = (
                    "、".join(dict.fromkeys(x.note for x in data if x.image is None)) + "，已改用文字对照。"
                )
            for x in data:
                x.note = "文字对照"
                x.image = None
        else:
            left, right = (x.page + 1 for x in data)
            lead = f"页码变化   {left} → {right}    ·    " if left != right else ""
            hint = lead + "框线只在校对时显示。核对进度随本次排版保留。"
        for i, half in enumerate(self.halves):
            half.display(b, data[i], text, i)
        self.help.setText(hint)
        self.return_btn.setText("定位到文稿" if fresh else "定位到逐段")

    def step(self, direction):
        j = self.queue.currentIndex().row() + direction
        if 0 <= j < len(self.model.rows):
            self.queue.setCurrentIndex(self.model.index(j, 0))

    def toggle(self):
        b = self.current()
        if not b:
            return
        if b.id in self.seen:
            self.seen.remove(b.id)
        else:
            self.seen.add(b.id)
        self._status()
        if self.unread.isChecked():
            self.refresh(initial=b.id)

    def confirm(self):
        b = self.current()
        if not b:
            return
        self.seen.add(b.id)
        self._status()
        if self.unread.isChecked():
            self.refresh(initial=b.id)
            return
        i = self.queue.currentIndex().row()
        rows = self.model.rows
        candidates = ((i + step) % len(rows) for step in range(1, len(rows)))
        j = next((n for n in candidates if rows[n].id not in self.seen), None)
        if j is None:
            self.help.setText("当前范围全部核对完毕。可以切换范围或关闭。")
            self.done_btn.setEnabled(False)
        else:
            self.queue.setCurrentIndex(self.model.index(j, 0))

    def locate(self):
        if b := self.current():
            self.jump_to = b.id
            self.accept()

    def done(self, code):
        self.queued.stop()
        self.searching.stop()
        for h in self.halves:
            h.paper.slice = Slice()
        super().done(code)
