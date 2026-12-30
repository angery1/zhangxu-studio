"""全文识别工作台。显示原稿的内容和判断依据，确认前不调用排版。"""

from __future__ import annotations
from dataclasses import replace
from collections import OrderedDict
from zipfile import ZipFile, BadZipFile
from time import perf_counter
from PyQt6.QtCore import Qt, QAbstractListModel, QModelIndex, QTimer, QSize, QRect, pyqtSignal
from PyQt6.QtGui import QShortcut, QKeySequence, QColor, QPainter
from PyQt6.QtWidgets import (
    QWidget,
    QFrame,
    QListView,
    QStyledItemDelegate,
    QStyle,
    QAbstractItemView,
    QScrollArea,
    QLineEdit,
    QDialog,
    QPushButton,
    QStackedWidget,
)
from .themes import skin, tone
from .visual import set_glyph
from .visual import (
    Segment,
    box,
    label,
    button,
    glyph,
    setname,
    icon,
    line,
    ElidedLabel,
    ui_font,
    SP,
    Combo,
    A,
    GREEN,
    SUB,
    MUTE,
    INK,
    ORANGE,
)
from .presets import LABELS, HEADINGS
from .media import NAMES, WRAP
from .assetview import thumbnail

FILTERS = {
    "pending": ("待判定", "alert"),
    "all": ("全部内容", "list"),
    "done": ("已确认", "check"),
    "heads": ("标题与大纲", "tree"),
    "body": ("正文与列表", "text"),
    "math": ("公式", "formula"),
    "symbol": ("图片符号", "pendot"),
    "media": ("所有图形", "image"),
    "float": ("浮动与环绕", "stack"),
    "table": ("表格与单元格", "table"),
    "captions": ("图题与表题", "file"),
    "protected": ("保留与保护", "shield"),
}


def wrapped(text="", kind="caption"):
    l = label(text, kind)
    l.setWordWrap(True)
    l.setMinimumWidth(0)
    l.setSizePolicy(SP.Ignored, SP.Preferred)
    return l


class Items(QAbstractListModel):
    def __init__(self, book):
        super().__init__()
        self.book = book
        self.entries = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return
        e = self.entries[index.row()]
        if role in (Qt.ItemDataRole.AccessibleTextRole, Qt.ItemDataRole.DisplayRole):
            return ("待判定  " if e.code in self.book.pending else "") + self.book.name(e) + "  " + e.label
        if role == Qt.ItemDataRole.ToolTipRole:
            import html

            return "<span>" + html.escape(e.label[:480]) + "</span>"

    def update_rows(self, group, text):
        self.beginResetModel()
        self.group = group
        self.entries = list(self.book.filtered(group, text))
        self.endResetModel()


class RowPainter(QStyledItemDelegate):
    def __init__(self, parent, book, path):
        super().__init__(parent)
        self.book = book
        self.path = path
        self.icons = OrderedDict()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._visible_icons)
        self.failed = False
        parent.verticalScrollBar().valueChanged.connect(self._defer_icons)

    def _defer_icons(self):
        if self.timer.isActive():
            self.timer.start(84)

    @staticmethod
    def _key(asset):
        return (asset.member, asset.fallback) if asset and (asset.member or asset.fallback) else None

    def _visible_icons(self):
        # 只在停下滚动后读可见行。每批只打开一次 ZIP，退出本帧即释放。
        view = self.parent()
        if not view or not view.isVisible() or not view.model() or self.failed:
            return
        data = view.model().entries
        start = view.indexAt(view.viewport().rect().topLeft()).row()
        if start < 0:
            start = 0
        missing = {}
        visible = view.viewport().height() // 64 + 2
        capacity = max(48, visible)
        for e in data[start : start + visible]:
            key = self._key(e.asset)
            if key and key not in self.icons:
                missing[key] = e.asset
        if not missing:
            return
        try:
            with ZipFile(self.path) as package:
                until = perf_counter() + 0.006
                for key, asset in missing.items():
                    self.icons[key] = thumbnail(package, asset, QSize(152, 74), small=True)
                    while len(self.icons) > capacity:
                        self.icons.popitem(last=False)
                    if perf_counter() > until:
                        break
        except (OSError, BadZipFile, ValueError):
            self.failed = True
        view.viewport().update()

    def _draw_icon(self, p, asset, x, y):
        key = self._key(asset)
        if not key or self.failed:
            return
        image = self.icons.get(key)
        if image is None:
            if not self.timer.isActive():
                self.timer.start(52)
            return
        self.icons.move_to_end(key)
        if image.isNull():
            p.setPen(QColor(tone(SUB)))
            p.drawText(QRect(x, y + 10, 82, 43), Qt.AlignmentFlag.AlignCenter, "查看详情")
            return
        p.setPen(QColor(tone("#DDE2EB", "line")))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRect(x, y + 10, 82, 43), 7, 7)
        size = image.size().scaled(QSize(74, 34), Qt.AspectRatioMode.KeepAspectRatio)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(
            QRect(x + (82 - size.width()) // 2, y + (64 - size.height()) // 2, size.width(), size.height()),
            image,
        )

    def sizeHint(self, option, index):
        return QSize(100, 64)

    def paint(self, p, option, index):
        r = option.rect
        e = index.model().entries[index.row()]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        todo = e.code in self.book.pending
        done = self.book.decided(e)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setClipRect(r)
        p.setPen(Qt.PenStyle.NoPen)
        if selected or hover:
            p.setBrush(QColor(tone("#E8F1FF" if selected else "#F5F7F9", "bg")))
            p.drawRoundedRect(r.adjusted(3, 2, -3, -2), 10, 10)
        else:
            p.fillRect(r.x() + 59, r.bottom(), max(1, r.width() - 76), 1, QColor(tone("#EFF0F3", "line")))
        left = r.x() + 14

        def text(x, y, width, txt, px=13, color=INK, bold=False, align=Qt.AlignmentFlag.AlignLeft):
            if width < 5:
                return
            p.setPen(QColor(tone(color)))
            p.setFont(ui_font(px, 600 if bold else 400))
            p.drawText(
                QRect(x, r.y() + y, width, 22),
                align | Qt.AlignmentFlag.AlignVCenter,
                p.fontMetrics().elidedText(
                    txt.replace("\n", " ").replace("\t", "   "), Qt.TextElideMode.ElideRight, width
                ),
            )

        ctr = Qt.AlignmentFlag.AlignCenter
        role = self.book.value(e)
        title = e.label
        field = self.book.name(e)
        state_icon, state_color = (
            ("alert", ORANGE)
            if todo
            else ("check", GREEN)
            if done
            else ("lock", MUTE)
            if not e.editable
            else ("", MUTE)
        )
        text(left - 6, 9, 49, e.position, 11, SUB, False, ctr)
        if state_icon:
            icon(state_icon, state_color, 14).paint(p, QRect(left + 12, r.y() + 35, 14, 14))
        n = left + 47
        if index.model().group == "heads" and role in HEADINGS:
            n += (int(role[1]) - 1) * min(15, max(6, (r.width() - 235) // 8))
        width = r.width() - n - 17 + r.x()
        if e.asset and self._key(e.asset) and width >= 344:
            self._draw_icon(p, e.asset, n, r.y())
            n += 94
            width -= 94
        text(n, 8, width, title, 14, A if selected else INK, role in HEADINGS or selected)
        bar = QColor(tone(ORANGE if todo else A if selected else GREEN if done else SUB))
        verdict = (
            field
            + "   ·   "
            + ("待判定" if todo else "已确认" if done else "保护原样" if not e.editable else "自动识别")
        )
        text(n, 32, width, verdict, 12, bar)
        gap = max(145, p.fontMetrics().horizontalAdvance(verdict) + 22)
        if width >= gap + 148:
            hint = e.question if todo else e.asset.reason if e.asset else e.block.reason
            text(n + gap, 32, width - gap, hint, 12, SUB)
        p.restore()


class Intake(QWidget):
    accepted = pyqtSignal()
    cancelled = pyqtSignal()
    wizard = pyqtSignal()
    request_preview = pyqtSignal()

    def __init__(self, source, book):
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.source, self.book = source, book
        self.group = "pending" if book.pending else "all"
        self.initial_count = len(book.pending)
        self.busy = False
        self.selecting = False
        self.focus_code = ""
        self._thumb_key = None
        self._thumb = None
        self._shortcuts = []
        self._build()
        self._bind()
        self.refresh()
        QTimer.singleShot(0, self._start_focus)

    def _start_focus(self):
        if self.isVisible():
            self.view.setFocus()

    def _build(self):
        main = box(self, True)
        header = box(margin=(20, 12, 18, 12), gap=10)
        header.addWidget(glyph("logo", A, 31))
        self.brand = label("章序 Studio", "brand")
        header.addWidget(self.brand)
        header.addSpacing(8)
        self.filename = ElidedLabel(self.source.title, "document", True)
        header.addWidget(self.filename, 1)
        self.original = button(" 查看原稿", "file", "在 Word 原稿分页中定位当前内容    Ctrl+P", "flat", 15)
        self.original.hide()
        self.original.clicked.connect(self.open_original)
        self.help = button(" 如何核对", "help", "查看识别与判定指南    F1", "link", 16, A)
        self.help.clicked.connect(self.guide)
        self.update_btn = button("", "download", "检查更新与自动更新设置    Ctrl+U", "ghost", 16, width=26)
        header.addWidget(self.update_btn)
        header.addWidget(self.help)
        header.addWidget(self.original)
        self.step1 = label("1    全文识别", "pill")
        self.step2 = label("2    排版与导出", "caption")
        header.addWidget(self.step1)
        header.addWidget(glyph("right", MUTE, 14))
        header.addWidget(self.step2)
        header.addSpacing(8)
        self.close_btn = button(" 取消", "close", "回到打开文稿前的工作台", "flat", 15)
        header.addWidget(self.close_btn)
        main.addLayout(header)
        main.addWidget(line())

        row = box()
        main.addLayout(row, 1)
        self.side_area = QScrollArea()
        self.side_area.setFrameShape(QFrame.Shape.NoFrame)
        self.side_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_area.setWidgetResizable(True)
        self.side_area.setFixedWidth(204)
        side = setname(QWidget(), "left")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.side_area.setWidget(side)
        nav = box(side, True, (12, 18, 12, 14), 3)
        self.side_buttons = {}
        for i, (key, (title, img)) in enumerate(FILTERS.items()):
            if i in (0, 3):
                if i:
                    nav.addSpacing(13)
                sec = label("核对进度" if not i else "按内容查看", "small")
                sec.setContentsMargins(10, 1, 0, 6)
                nav.addWidget(sec)
            b = button("", tip=title)
            b.setMinimumWidth(100)
            b.setMaximumWidth(10000)
            b.setFixedHeight(36)
            b.setCheckable(True)
            skin(
                b,
                "QPushButton{background:transparent;border:none;border-radius:8px;} QPushButton:hover{background:#ECEFF3;}QPushButton:checked{background:#E1EDFF;}QPushButton:focus{border:1px solid #75B0F8;}",
            )
            l = box(b, False, (10, 0, 10, 0), 8)
            ic = glyph(img, SUB, 16)
            nm = label(title)
            ct = label("", "caption")
            for child in (ic, nm, ct):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            l.addWidget(ic)
            l.addWidget(nm, 1)
            l.addWidget(ct)
            b.clicked.connect(lambda _, k=key: self.filter(k))
            nav.addWidget(b)
            self.side_buttons[key] = (b, ic, nm, ct)
        nav.addStretch(1)
        local = box(margin=(10, 12, 0, 0), gap=7)
        local.addWidget(glyph("shield", GREEN, 15))
        local.addWidget(label("本机识别 · 原稿只读", "small"))
        local.addStretch()
        nav.addLayout(local)
        row.addWidget(self.side_area)
        self.divider = line(True)
        self.divider.setMinimumHeight(0)
        self.divider.setMaximumHeight(16777215)
        row.addWidget(self.divider)
        mid = box(vertical=True, margin=(12, 16, 12, 10), gap=9)
        row.addLayout(mid, 1)
        heading = box(margin=(8, 0, 6, 0), gap=6)
        self.heading = label("全文识别", "title")
        skin(self.heading, "font-size:20px;font-weight:650")
        heading.addWidget(self.heading)
        self.number = label("", "caption")
        heading.addWidget(self.number)
        heading.addStretch(1)
        self.undo = button("", "undo", "撤销判定  Ctrl+Z", width=29)
        self.redo = button("", "redo", "重做判定  Ctrl+Y", width=29)
        heading.addWidget(self.undo)
        heading.addWidget(self.redo)
        mid.addLayout(heading)
        tools = box(margin=(6, 0, 6, 0), gap=9)
        self.quick = Combo({k: t for k, (t, _) in FILTERS.items()})
        self.quick.setSizePolicy(SP.Fixed, SP.Fixed)
        self.quick.setFixedWidth(139)
        self.quick.setAccessibleName("按类别筛选")
        tools.addWidget(self.quick)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("查找文字、类别或格式    Ctrl+F")
        self.search.addAction(icon("search", MUTE, 16), QLineEdit.ActionPosition.LeadingPosition)
        tools.addWidget(self.search, 1)
        mid.addLayout(tools)
        self.view = QListView()
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setMouseTracking(True)
        self.view.setAccessibleName("原稿中的段落与对象，按 Ctrl 或 Shift 可多选")
        self.view.setUniformItemSizes(True)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.model = Items(self.book)
        self.view.setModel(self.model)
        self.delegate = RowPainter(self.view, self.book, self.source.snapshot)
        self.view.setItemDelegate(self.delegate)
        self.empty = wrapped("没有找到匹配内容")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.view)
        self.list_stack.addWidget(self.empty)
        mid.addWidget(self.list_stack, 1)
        self.keys_tip = "按住 Ctrl 或 Shift 可多选同类内容    ·    F6 跳到下一处待判定"
        self.keys = ElidedLabel(self.keys_tip, "small")
        self.feedback = QTimer(self)
        self.feedback.setInterval(3200)
        self.feedback.setSingleShot(True)
        self.feedback.timeout.connect(lambda: self.keys.setText(self.keys_tip))
        mid.addWidget(self.keys)
        rule = line(True)
        rule.setMinimumHeight(0)
        rule.setMaximumHeight(16777215)
        row.addWidget(rule)
        self.detail = setname(QFrame(), "panel")
        self.detail.setFixedWidth(370)
        row.addWidget(self.detail)
        self._inspector()
        main.addWidget(line())
        footer = box(margin=(20, 12, 18, 12), gap=10)
        self.state_icon = glyph("shield", A, 18)
        footer.addWidget(self.state_icon)
        note = box(vertical=True, gap=2)
        self.state = ElidedLabel("", "bold")
        self.note = ElidedLabel("", "small")
        note.addWidget(self.state)
        note.addWidget(self.note)
        footer.addLayout(note, 1)
        self.profile = Combo()
        self.profile.setSizePolicy(SP.Fixed, SP.Fixed)
        self.profile.setObjectName("scheme")
        self.profile.setFixedWidth(156)
        self.profile.currentTextChanged.connect(self.profile.setToolTip)
        self.profile.setAccessibleName("确认后使用的排版方案")
        self.new = button(" 新建模板", "new", "逐步设置自己的排版模板", "flat", 16)
        self.continue_btn = button(
            " 确认并进入排版", "arrow", "确认全文并进入排版  Ctrl+Enter", "primary", 17
        )
        self.continue_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        skin(self.continue_btn, "min-height:36px; padding:0px 15px")
        footer.addWidget(self.profile)
        footer.addWidget(self.new)
        footer.addWidget(self.continue_btn)
        main.addLayout(footer)

    def guide(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("全文识别指南")
        dialog.resize(min(self.width() - 60, 555), min(self.height() - 46, 485))
        layout = box(dialog, True, margin=(25, 19, 25, 18), gap=11)
        title = box(gap=9)
        title.addWidget(glyph("shield", A, 21))
        title.addWidget(label("排版之前，先核对文稿", "title"))
        title.addStretch()
        layout.addLayout(title)
        layout.addWidget(line())
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        content = setname(QWidget(), "panel")
        area.setWidget(content)
        notes = box(content, True, margin=(0, 3, 10, 4), gap=13)
        for n, (heading, detail) in enumerate(
            (
                (
                    "从「待判定」开始",
                    "按 F6 跳到下一处。看右侧原文和判断理由，点击缩略图可放大。原稿分页就绪后，按 Ctrl+P 查看实际位置。",
                ),
                (
                    "对照标题编号和图形",
                    "仍用正文样式的「一、概述」「1.1 方法」也能识别层级。到「标题与大纲」查漏。图片形式的字母选「行内符号」，算式选「图片公式」。两者都不会被单独当作插图处理。",
                ),
                (
                    "确认，或保留原样",
                    "选好类别后按 Enter。按住 Ctrl 或 Shift 可选多项。看不准时按 Ctrl+K 保留原样，按 Ctrl+Z 撤销。可在「全部内容」中改判自动识别的项目。",
                ),
                (
                    "选模板，开始排版",
                    "用右下角选择方案或按 Ctrl+N 创建模板。没有待判定项后，按 Ctrl+Enter 排版。进入工作台后按 Ctrl+R 可回来重新核对。",
                ),
            ),
            1,
        ):
            row = box(gap=13)
            step = label(str(n), "pill")
            step.setFixedSize(28, 28)
            step.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(step, 0, Qt.AlignmentFlag.AlignTop)
            text = box(vertical=True, gap=5)
            text.addWidget(label(heading, "bold"))
            text.addWidget(wrapped(detail, "caption"))
            row.addLayout(text, 1)
            notes.addLayout(row)
        notes.addStretch()
        layout.addWidget(area, 1)
        layout.addWidget(line())
        foot = box(gap=10)
        foot.addWidget(label("本机判断，原稿只读", "small"))
        foot.addStretch()
        go = button("返回核对", kind="primary")
        go.clicked.connect(dialog.accept)
        foot.addWidget(go)
        layout.addLayout(foot)
        dialog.exec()
        dialog.deleteLater()

    def preview_status(self, message="", waiting=False, available=False):
        self.can_request = bool(available and not waiting and not self.source.before_pdf)
        if not self.source.before_pdf and not waiting and not available:
            self.original.hide()
            return
        self.original.show()
        self.original.setEnabled(bool(self.source.before_pdf or self.can_request))
        self.original.setText(
            " 查看原稿"
            if self.source.before_pdf
            else " 预览原稿"
            if self.can_request
            else f" 原稿 {self.source.early_pages} 页"
            if self.source.early_pages
            else " 原稿分页中"
        )
        self.original.setToolTip(message or "在原稿的真实分页中查看当前内容    Ctrl+P")
        self.original.setAccessibleName(self.original.text().strip())

    def open_original(self):
        if self.busy:
            return
        if not self.source.before_pdf:
            if getattr(self, "can_request", False):
                self.request_preview.emit()
            return
        from .paper import Paper
        from .visual import Segment
        from PyQt6.QtWidgets import QSpinBox, QMessageBox

        preview = QDialog(self)
        preview.setWindowTitle("核对原稿   ·   " + self.source.title)
        geom = self.screen().availableGeometry()
        preview.resize(min(1024, round(geom.width() * 0.82)), min(930, round(geom.height() * 0.87)))
        layout = box(preview, True)
        controls = box(margin=(16, 9, 14, 9), gap=7)
        layout.addLayout(controls)
        page = Paper()
        layout.addWidget(page, 1)
        try:
            page.load(self.source.before_pdf, self.book.blocks)
        except (OSError, ValueError):
            page.clear()
            preview.deleteLater()
            QMessageBox.warning(self, "无法打开原稿分页", "此预览暂不可用，可以继续按原文上下文核对。")
            return
        controls.addWidget(label("只读原稿", "bold"))
        pos = ElidedLabel("", "caption")
        controls.addWidget(pos, 1)
        previous = button("", "left", "上一页", width=25)
        number = QSpinBox()
        number.setRange(1, page.num_pages)
        number.setFixedWidth(65)
        number.setKeyboardTracking(False)
        number.setAccessibleName("原稿页码")
        next_page = button("", "right", "下一页", width=25)
        scale = Segment([("fit", "整页"), ("width", "页宽")])
        scale.set("fit")
        scale.setFixedWidth(120)
        leave = button("返回核对", tip="返回全文识别    Esc", kind="primary")
        for btn in (previous, number, label(f"/  {page.num_pages}", "caption"), next_page, scale, leave):
            controls.addWidget(btn)
        entry = self.book.by_code.get(self.focus_code)
        idx = entry.block.id if entry else -1
        page.current = idx
        page.mark = True
        following = [idx >= 0]

        def numbered(*_):
            number.blockSignals(True)
            number.setValue(page.current_page() + 1)
            number.blockSignals(False)
            previous.setEnabled(number.value() > 1)
            next_page.setEnabled(number.value() < page.num_pages)

        def go(n):
            following[0] = False
            page.set_position(n - 1)
            numbered()

        def locate():
            if not following[0]:
                return
            if page.anchor.locate(idx) and page.go_block(idx):
                pos.setText(f"已定位至第 {idx + 1} 项附近")
            elif page._index_page < page.num_pages:
                pos.setText("正在定位选中的内容…")
                return
            elif page.go_block(idx, True):
                pos.setText("已定位至相邻文字，请核对原稿")
            else:
                pos.setText("请按页查找原稿内容")
            following[0] = False
            numbered()

        def resize(mode):
            page.mode = mode
            page.relayout()
            numbered()

        scale.changed.connect(resize)
        previous.clicked.connect(lambda: go(number.value() - 1))
        next_page.clicked.connect(lambda: go(number.value() + 1))
        leave.clicked.connect(preview.accept)
        number.valueChanged.connect(go)
        page.scrolled.connect(numbered)
        page.verticalScrollBar().sliderPressed.connect(lambda: following.__setitem__(0, False))
        page.follow.connect(lambda i, _: go(i + 1))
        page.indexed.connect(locate)
        numbered()
        QTimer.singleShot(0, locate)
        preview.exec()
        page.clear()
        preview.deleteLater()

    def _inspector(self):
        side = box(self.detail, True)
        sub = box(margin=(18, 15, 16, 8), gap=5)
        self.object_title = ElidedLabel("判断依据", "title")
        sub.addWidget(self.object_title, 1)
        self.previous = button("", "left", "上一处待判定  Shift+F6", width=28)
        self.next = button("", "right", "下一处待判定  F6", width=28)
        sub.addWidget(self.previous)
        sub.addWidget(self.next)
        side.addLayout(sub)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area = area
        side.addWidget(area, 1)
        content = setname(QWidget(), "panel")
        area.setWidget(content)
        d = box(content, True, (18, 4, 18, 16), 10)
        self.verdict = label("", "accent")
        self.reason = wrapped()
        self.explanation = wrapped("", "small")
        d.addWidget(self.verdict)
        d.addWidget(self.reason)
        self.preview = QPushButton()
        self.preview.setAccessibleName("查看文稿内嵌的图形预览")
        self.preview.setFixedHeight(140)
        self.preview.setSizePolicy(SP.Ignored, SP.Fixed)
        self.preview.setStyleSheet(
            "QPushButton{background:white;border:1px solid #e0e4eb;border-radius:9px;}QPushButton:hover{border-color:#5499f5;}"
        )
        self.preview.clicked.connect(self.zoom)
        d.addWidget(self.preview)
        self.format = wrapped("", "captionDark")
        d.addWidget(self.format)
        d.addWidget(self.explanation)
        self.context_frame = setname(QFrame(), "well")
        context = box(self.context_frame, True, (13, 13, 13, 14), 8)
        context.addWidget(label("原稿上下文", "small"))
        self.above = wrapped("", "small")
        self.below = wrapped("", "small")
        self.excerpt = wrapped("", "regular")
        self.excerpt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        context.addWidget(self.above)
        context.addWidget(self.excerpt)
        context.addWidget(self.below)
        d.addWidget(self.context_frame)
        d.addStretch(1)
        side.addWidget(line())
        self.decisions = QWidget()
        actions = box(self.decisions, True, (18, 12, 18, 14), 8)
        line1 = box(gap=4)
        self.action_label = ElidedLabel("指定类别", "captionDark")
        self.reset = button("恢复自动", "", "重新使用系统识别的类别", "link")
        line1.addWidget(self.action_label, 1)
        line1.addWidget(self.reset)
        actions.addLayout(line1)
        self.siblings = button(
            "", "stack", "仅选择当前列表中内容、尺寸和环绕方式相同的待判定图片", "link", 15, A
        )
        self.siblings.setMinimumWidth(0)
        self.siblings.setMaximumWidth(16777215)
        self.siblings.clicked.connect(self.select_similar)
        self.siblings.hide()
        actions.addWidget(self.siblings)
        self.role = Combo()
        self.role.setAccessibleName("选中内容的类别")
        actions.addWidget(self.role)
        self.purpose = Segment(
            [("picture", "插图"), ("math", "图片公式"), ("symbol", "行内符号"), ("keep", "原样")]
        )
        self.purpose.changed.connect(self.role.choose)
        self.role.currentIndexChanged.connect(self.preview_choice)
        self.purpose.hide()
        actions.addWidget(self.purpose)
        self.apply = button("确认并继续", "check", "应用所选类别  Enter", "primary")
        self.keep = button("保留原样", "", "保留选中对象的原有排版  Ctrl+K", "flat")
        r = box(gap=7)
        r.addWidget(self.keep)
        r.addWidget(self.apply, 1)
        actions.addLayout(r)
        side.addWidget(self.decisions)

    def _bind(self):
        self.view.selectionModel().selectionChanged.connect(self.describe)
        self.view.selectionModel().currentChanged.connect(self.describe)
        self.search.textChanged.connect(lambda _: self.refresh())
        self.quick.activated.connect(lambda _: self.filter(self.quick.currentData()))
        self.close_btn.clicked.connect(lambda: self.cancelled.emit())
        self.apply.clicked.connect(lambda: self.decide(self.role.currentData()))
        self.keep.clicked.connect(lambda: self.decide("keep"))
        self.reset.clicked.connect(lambda: self.decide("reset"))
        self.undo.clicked.connect(lambda: self.restore(True))
        self.redo.clicked.connect(lambda: self.restore(False))
        self.wizard_button = self.new
        self.new.clicked.connect(lambda: self.wizard.emit())
        self.previous.clicked.connect(lambda: self.jump(-1))
        self.next.clicked.connect(lambda: self.jump(1))
        self.continue_btn.clicked.connect(self.submit)
        for name, callback in (
            ("F1", self.guide),
            ("Ctrl+U", self.update_btn.click),
            ("Ctrl+P", self.open_original),
            ("Ctrl+N", self.new.click),
            ("Ctrl+F", self.search.setFocus),
            ("Ctrl+Z", lambda: self.restore(True)),
            ("Ctrl+Y", lambda: self.restore(False)),
            ("F6", lambda: self.jump(1)),
            ("Shift+F6", lambda: self.jump(-1)),
            ("Ctrl+Enter", self.submit),
            ("Ctrl+Return", self.submit),
            ("Ctrl+K", lambda: self.decide("keep")),
            ("Escape", self.escape),
            ("Return", self.enter),
            ("Enter", self.enter),
        ):
            key = QShortcut(QKeySequence(name), self, activated=callback)
            key.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._shortcuts.append(key)

    def enter(self):
        if self.search.hasFocus():
            self.view.setFocus()
        elif self.apply.isEnabled() and self.decisions.isVisible():
            self.apply.click()

    def escape(self):
        if self.search.text():
            self.search.clear()
        else:
            self.cancelled.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = self.width()
        full = w >= 1060
        self.side_area.setVisible(full)
        self.divider.setVisible(full)
        self.quick.setVisible(not full)
        self.brand.setVisible(w >= 930)
        self.help.setText(" 如何核对" if w >= 980 else "")
        self.help.setFixedWidth(102 if w >= 980 else 31)
        self.detail.setFixedWidth(min(424, max(301, round(w * 0.31))))
        self.profile.setFixedWidth(130 if w < 960 else 164)
        self.preview.setFixedHeight(106 if self.height() < 670 else 150)
        if self._thumb is not None:
            self._scale_preview()

    def filter(self, k):
        self.group = k
        self.refresh()
        self.view.setFocus()

    def selection(self):
        return [
            self.model.entries[idx.row()]
            for idx in sorted(self.view.selectionModel().selectedIndexes(), key=lambda obj: obj.row())
            if idx.isValid() and idx.row() < len(self.model.entries)
        ]

    def refresh(self, focus=None, nearest=0):
        self.selecting = True
        book = self.book
        left = len(book.pending)
        self.quick.choose(self.group)
        self.model.update_rows(self.group, self.search.text())
        rows = self.model.entries
        self.list_stack.setCurrentIndex(0 if rows else 1)
        self.heading.setText(FILTERS[self.group][0])
        self.number.setText(f"{len(rows):,} 项")
        self.empty.setText(
            "没有匹配结果，请更换筛选条件。"
            if self.search.text() or self.group != "pending"
            else "疑点已全部处理，可以进入排版。"
        )
        for k, (b, ic, nm, ct) in self.side_buttons.items():
            checked = k == self.group
            b.setChecked(checked)
            ct.setText(f"{book.counts[k]:,}")
            b.setAccessibleName(f"{FILTERS[k][0]}  {ct.text()}")
            c = A if checked else ORANGE if k == "pending" and left else SUB
            set_glyph(ic, FILTERS[k][1], c, 16)
            skin(nm, f"color:{A if checked else INK};font-weight:{600 if checked else 400};font-size:13px")
            skin(ct, f"color:{c};font-size:12px;")
        self.undo.setEnabled(bool(book.undo))
        self.redo.setEnabled(bool(book.redo))
        self.previous.setEnabled(bool(left))
        self.next.setEnabled(bool(left))
        self.continue_btn.setEnabled(not left)
        self.continue_btn.setText(f" 还有 {left} 处待判定" if left else " 确认并进入排版")
        s = book.stats
        self.state.setText(
            (
                f"已核对 {self.initial_count - left} / {self.initial_count} 处疑点"
                if 0 < left < self.initial_count
                else f"请核对 {left} 处疑点"
            )
            if left
            else "疑点已全部核对，请确认全文"
            if self.initial_count
            else "已完成识别，请确认全文"
        )
        self.note.setText(
            f"{s['paragraphs']:,} 段  ·  {book.counts['levels']} 个分级标题  ·  {book.counts['media']} 个图形   ·   确认后才套用方案"
        )
        set_glyph(self.state_icon, "alert" if left else "check", ORANGE if left else GREEN, 18)
        if rows:
            target = next(
                (i for i, e in enumerate(rows) if e.code == focus), min(max(0, nearest), len(rows) - 1)
            )
            idx = self.model.index(target)
            self.view.setCurrentIndex(idx)
            self.view.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)
        self.selecting = False
        self.describe()

    def jump(self, direction):
        if not self.book.pending:
            return
        keys = [e.code for e in self.book.entries]
        idx = keys.index(self.focus_code) if self.focus_code in keys else (-1 if direction > 0 else 0)
        target = next(
            keys[(idx + j * direction) % len(keys)]
            for j in range(1, len(keys) + 1)
            if keys[(idx + j * direction) % len(keys)] in self.book.pending
        )
        self.group = "pending"
        self.search.clear()
        self.refresh(target)
        self.view.setFocus()

    def preview_choice(self, *_):
        if self.selecting or self.busy or not self.focus_code:
            return
        e = self.book.by_code[self.focus_code]
        v = self.role.currentData()
        if e.asset and v in NAMES:
            self.purpose.set("picture" if v == "aside" else v)
            desc = replace(e.asset, kind=v).handling
            if not self._thumb or self._thumb.isNull():
                desc += "\n无可用的安全预览，可选择保留原样。"
            self.explanation.setText(desc)
        elif not e.asset and e.block.kind == "table":
            self.explanation.setText(
                "保留整个表格的布局、编号和文字格式。"
                if v in ("keep", "equation")
                else "按照模板调整普通数据表，保留文字和表格数据。"
            )
        elif not e.asset and v == "equation":
            self.explanation.setText(
                "保留数学内容和编号，按「图表与公式」设置调整独立段落。也可选「保留原样」跳过此段。"
            )
        elif not e.asset and v == "keep":
            self.explanation.setText("当前段落沿用原稿中的格式。")
        elif not e.asset:
            self.explanation.setText("只指定用途，原有编号和文字不会被改写。")

    def select_similar(self):
        from PyQt6.QtCore import QItemSelection, QItemSelectionModel

        e = self.book.by_code.get(self.focus_code)
        if not e or not e.asset:
            return
        targets = {x.code for x in self.book.similar(e)}
        span = QItemSelection()
        for idx, item in enumerate(self.model.entries):
            if item.code in targets:
                index = self.model.index(idx)
                span.select(index, index)
        self.view.selectionModel().select(span, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self.view.setFocus()

    def describe(self, *_):
        if self.selecting or self.busy:
            return
        items = self.selection()
        old = self._thumb
        self._thumb = None
        self.preview.hide()
        self.preview.setIcon(icon("image", MUTE, 18))
        self.area.verticalScrollBar().setValue(0)
        self.context_frame.setVisible(bool(items))
        self.decisions.setVisible(bool(items))
        if not items:
            self.object_title.setText("核对说明")
            self.verdict.setText("原稿尚未改动")
            self.reason.setText("在左侧选择内容，查看判定依据。处理所有疑点后，选择模板并进入排版。")
            self.format.clear()
            self.explanation.clear()
            return
        current = self.view.currentIndex()
        e = self.model.entries[current.row()] if current.isValid() else items[0]
        if e not in items:
            e = items[0]
        self.focus_code = e.code
        obj, b = e.asset, e.block
        book = self.book
        self.object_title.setText(
            f"已选 {len(items)} 项" if len(items) > 1 else f"第 {e.position} 项   ·   {book.name(e)}"
        )
        pending = e.code in book.pending
        self.verdict.setText(
            "待判定"
            if pending
            else "已手动确认"
            if book.decided(e)
            else "受保护"
            if not e.editable
            else "自动识别"
        )
        skin(
            self.verdict,
            "font-size:13px;font-weight:600;color:"
            + (ORANGE if pending else GREEN if book.decided(e) else A),
        )
        self.reason.setText(e.question if pending else obj.reason if obj else b.reason)
        if obj:
            self.format.setText(f"{obj.fmt}  ·  {WRAP[obj.wrap]}  ·  {obj.size}")
            self.explanation.setText(
                replace(obj, kind=book.value(e)).handling if book.value(e) in NAMES else obj.handling
            )
            self._thumb = (
                old if old is not None and self._thumb_key == e.code else thumbnail(self.source.snapshot, obj)
            )
            self._thumb_key = e.code
            if not self._thumb.isNull():
                self._scale_preview()
                self.preview.show()
            else:
                self.explanation.setText(
                    self.explanation.text() + "\n未提供可安全显示的缩略图，可选保留原样。"
                )
        else:
            self.format.setText("原样式    " + (b.style or "未指定")[:72])
            self.explanation.setText(
                "结构与内容均受保护，无法更改类别。"
                if not e.editable
                else "只指定用途，原有编号和文字不会被改写。"
            )
        prev = next((p for p in reversed(book.blocks[max(0, b.id - 12) : b.id]) if p.visible_content), None)
        following = next((p for p in book.blocks[b.id + 1 : b.id + 13] if p.visible_content), None)
        self.above.setText(prev.display[-130:] if prev else "文稿开头")
        self.below.setText(following.display[:130] if following else "文稿末尾")
        if obj and obj.mixed:
            t = b.text
            body = t[max(0, obj.offset - 180) : obj.offset] + "【此处】" + t[obj.offset : obj.offset + 180]
        elif b.formula and b.text:
            body = b.text
        elif b.kind == "table":
            cells = (p.display for p in book.blocks[b.id + 1 : b.id + 10] if p.table == b.id)
            body = b.display + "\n" + "  ·  ".join(cells)
        else:
            body = b.display
        self.excerpt.setText(body[:1600] + ("…" if len(body) > 1600 else ""))
        allmedia = all(x.asset is not None for x in items)
        compatible = allmedia or all(x.asset is None for x in items)
        allowed = list(e.allowed(book.state.profile.rules))
        for item in items:
            allowed = [v for v in allowed if v in item.allowed(book.state.profile.rules)]
        if any(
            x.block.table in book.state.kept or book.state.overrides.get(x.block.table) == "equation"
            for x in items
        ):
            self.decisions.hide()
            self.explanation.setText("整张表已保留，请先选中表格本身，恢复自动判断。")
            return
        if any(book.text_held(x) for x in items):
            self.decisions.hide()
            self.verdict.setText("随图形保留")
            self.explanation.setText(
                "本段含已选为插图或原样的图形。可在「所有图形」中核对用途，改为行内符号或图片公式后可单独设置文字。"
            )
            return
        if not compatible or not allowed:
            self.decisions.hide()
            if len(items) > 1:
                self.verdict.setText("此选择不能一起更改")
                self.reason.setText("请分别选择段落或图形，并排除结构受保护的项目。")
            return
        self.action_label.setText(
            "指定图形用途" if allmedia else "表格用途" if b.kind == "table" else "指定段落类别"
        )
        compact = allmedia and len(items) == 1 and "aside" not in allowed
        self.role.setVisible(not compact)
        self.purpose.setVisible(compact)
        if "aside" in allowed:
            self.action_label.setText("指定图形用途与位置")
        self.keep.setVisible(not allmedia or len(items) > 1)
        same = 0
        if allmedia and len(items) == 1 and pending:
            related = {x.code for x in book.similar(e)}
            if len(related) > 1:
                same = sum(x.code in related for x in self.model.entries)
        self.siblings.setVisible(same > 1)
        if same > 1:
            self.siblings.setText(f" 选择列表中相同的 {same} 张图形")
        self.role.clear()
        if len(items) > 1:
            self.role.addItem("分别采用各自建议", "accept")
        for code in allowed:
            self.role.addItem(
                "公式布局表"
                if code == "equation" and b.kind == "table"
                else "插图保留原位"
                if code == "picture" and "aside" in allowed
                else f"插图移至{obj.side}侧留白"
                if code == "aside" and len(items) == 1
                else (NAMES if allmedia else LABELS)[code],
                code,
            )
        preferred = book.value(e) if book.decided(e) else e.proposed
        self.role.choose("accept" if len(items) > 1 else preferred if preferred in allowed else "keep")
        self.preview_choice()
        self.apply.setText(
            f" 确认 {len(items)} 项" if len(items) > 1 else " 确认并继续" if pending else " 确认类别"
        )
        self.apply.setEnabled(True)
        self.reset.setEnabled(any(book.decided(a) for a in items))

    def _scale_preview(self):
        if self._thumb is None or self._thumb.isNull():
            return
        from PyQt6.QtGui import QIcon

        size = self._thumb.size().scaled(
            QSize(self.detail.width() - 64, self.preview.height() - 22), Qt.AspectRatioMode.KeepAspectRatio
        )
        self.preview.setIcon(QIcon(self._thumb))
        self.preview.setIconSize(size)
        self.preview.setToolTip("单击放大原图预览")

    def zoom(self):
        if not self.selection() or self._thumb is None or self._thumb.isNull():
            return
        big = QDialog(self)
        big.setWindowTitle("原稿图形  ·  Esc 返回")
        area = self.screen().availableGeometry().size()
        size = QSize(round(area.width() * 0.78), round(area.height() * 0.74))
        preview = label()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = thumbnail(self.source.snapshot, self.book.by_code[self.focus_code].asset, size)
        if pix.isNull():
            pix = self._thumb
        preview.setPixmap(
            pix.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        l = box(big, True, (14, 14, 14, 14))
        l.addWidget(preview)
        big.exec()
        big.deleteLater()

    def decide(self, value):
        items = self.selection()
        if self.busy or not value or not items:
            return
        pos = self.view.currentIndex().row()
        was = bool(self.book.pending)
        if not self.book.decide(items, value):
            return
        change = f"第 {items[0].position} 项" if len(items) == 1 else f"{len(items)} 项"
        result = (
            "恢复自动判断"
            if value == "reset"
            else "采用各自建议"
            if value == "accept"
            else self.book.name(items[0])
        )
        self.keys.setText(f"{change}  ·  {result}    Ctrl+Z 撤销")
        self.feedback.start()
        if was and not self.book.pending and self.group == "pending":
            self.group = "all"
            self.search.clear()
            self.refresh(items[0].code)
        else:
            self.refresh(None if self.group == "pending" else items[0].code, pos)
        self.view.setFocus()

    def restore(self, back):
        key = self.book.restore(back)
        if key:
            nearest = max(0, self.view.currentIndex().row())
            if key in self.book.pending:
                self.group = "pending"
            elif self.group == "pending" and self.book.pending:
                pass
            elif key not in {e.code for e in self.book.filtered(self.group, "")}:
                self.group = "all"
            self.search.clear()
            self.refresh(key, nearest)

    def submit(self):
        if self.busy:
            return
        if self.book.pending:
            if self.focus_code not in self.book.pending or self.group != "pending":
                self.jump(1)
            else:
                self.view.setFocus()
            return
        self.accepted.emit()
