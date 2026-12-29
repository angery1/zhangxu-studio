"""编号核对的候选选择器。只按需绘制可见行，查询限于当前文稿。"""

from __future__ import annotations

import re
import unicodedata

from PyQt6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QAbstractItemView, QFrame, QLineEdit, QListView, QStyledItemDelegate, QStyle

from .themes import current
from .visual import Combo, box, label, ui_font


def chapter(t):
    if not t.chapter:
        return "未分章"
    return "第 " + t.chapter + " 章" if t.chapter.isdigit() else "附录 " + t.chapter


def context_parts(t):
    i = t.snippet_at
    z = i + len(re.sub(r"\s+", " ", t.old))
    prefix = len(t.prefix) if t.prefix and t.context[:i].endswith(t.prefix) else 0
    suffix = len(t.suffix) if t.suffix and t.context[z:].startswith(t.suffix) else 0
    return t.context[: i - prefix], t.context[i - prefix : z + suffix], t.context[z + suffix :]


def folded(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).casefold().translate(_DASH)


_DASH = str.maketrans("—–‑‐−", "-----")


class Choices(QAbstractListModel):
    """下拉框和查找面板共用候选内容，不复制题注对象。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.ids = ()
        self.targets = {}
        self.placeholder = ""

    def set_items(self, targets, ids, placeholder=""):
        self.beginResetModel()
        self.targets = targets
        self.ids = ids
        self.placeholder = placeholder
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def data(self, idx, role):
        if not idx.isValid() or not 0 <= idx.row() < len(self.ids):
            return
        key = self.ids[idx.row()]
        if role == Qt.ItemDataRole.UserRole:
            return key
        if not key:
            return self.placeholder if role == Qt.ItemDataRole.DisplayRole else None
        row = self.targets[key]
        t = row.token
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{row.after}   ·   {chapter(t)}   ·   {t.context}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"第 {t.block + 1} 项   ·   {chapter(t)}\n{t.context}"


class ChoiceCard(QStyledItemDelegate):
    def sizeHint(self, opt, index):
        return QSize(180, 56)

    def paint(self, p, opt, index):
        menu = self.parent()
        key = index.data(Qt.ItemDataRole.UserRole)
        row = menu.results.targets[key]
        t = row.token
        colors = current()
        active = opt.state & QStyle.StateFlag.State_Selected
        hover = opt.state & QStyle.StateFlag.State_MouseOver
        p.save()
        rect = opt.rect.adjusted(0, 1, -2, -1)
        if active or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(colors.tint if active else colors.control))
            p.drawRoundedRect(rect, 8, 8)
        p.setFont(ui_font(13, 600))
        p.setPen(QColor(colors.accent if active else colors.ink))
        top = QRect(rect.x() + 11, rect.y() + 4, rect.width() - 22, 23)
        badge = "同号" if key in menu.combo.same else "其他编号"
        p.drawText(top, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, badge)
        title = f"{chapter(t)}   ·   {t.label}  →  {row.after}   ·   第 {t.block + 1} 项"
        p.drawText(
            top,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, max(0, top.width() - 65)),
        )
        p.setFont(ui_font(13))
        p.setPen(QColor(colors.ink if active else colors.muted))
        p.drawText(
            top.translated(0, 22),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            p.fontMetrics().elidedText(t.context, Qt.TextElideMode.ElideRight, top.width()),
        )
        p.restore()


class TargetMenu(QFrame):
    def __init__(self, combo):
        super().__init__(combo.window(), Qt.WindowType.Popup)
        self.combo = combo
        self.setObjectName("targetMenu")
        self.setAccessibleName("查找引用对应的题注或公式")
        root = box(self, True, margin=(12, 12, 12, 10), gap=7)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("查找章节、题名或新旧编号")
        self.search.setAccessibleName("查找引用目标")
        root.addWidget(self.search)
        self.info = label("", "caption")
        root.addWidget(self.info)
        self.results = Choices(self)
        self.view = QListView()
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setModel(self.results)
        self.view.setItemDelegate(ChoiceCard(self))
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setAccessibleName("候选题注")
        root.addWidget(self.view, 1)
        self.search.textChanged.connect(self.filter)
        self.search.installEventFilter(self)
        self.view.installEventFilter(self)
        self.view.clicked.connect(self.take)
        self.words = {}

    def keywords(self, key):
        if key not in self.words:
            row = self.combo.choices.targets[key]
            t = row.token
            section = self.combo.chapters.get(t.section, ("", ""))[1]
            self.words[key] = folded(f"{chapter(t)}|{section}|{t.label}|{row.after}|{t.context}")
        return self.words[key]

    def filter(self):
        text = self.search.text().strip()
        terms = [folded(s) for s in text.split()]
        ids = self.combo.choices.ids[1:]
        if terms:
            ids = tuple(key for key in ids if all(q in self.keywords(key) for q in terms))
        self.results.set_items(self.combo.choices.targets, ids)
        same = sum(k in self.combo.same for k in ids)
        self.info.setText(
            f"{len(ids)} 个候选   ·   {same} 个同号   ·   选择后仍需确认"
            if ids
            else "没有匹配的目标。试试章节号或题名中的几个字。"
        )
        if ids:
            pos = 0
            if not terms and (key := self.combo.currentData()) and key in ids:
                pos = ids.index(key)
            self.view.setCurrentIndex(self.results.index(pos, 0))

    def take(self, index):
        if index.isValid() and (key := index.data(Qt.ItemDataRole.UserRole)):
            self.hide()
            self.combo.choose(key)
            self.combo.activated.emit(self.combo.currentIndex())
            self.combo.setFocus()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.hide()
                self.combo.setFocus()
                return True
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                self.take(self.view.currentIndex())
                return True
            if obj is self.search and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                pos = self.view.currentIndex().row() + (1 if key == Qt.Key.Key_Down else -1)
                if 0 <= pos < self.results.rowCount():
                    self.view.setCurrentIndex(self.results.index(pos, 0))
                return True
        return super().eventFilter(obj, event)

    def show_at_combo(self):
        c = self.combo
        colors = current()
        self.setStyleSheet(f"QFrame#targetMenu{{background:{colors.paper};border:1px solid {colors.line};}}")
        space = c.screen().availableGeometry().adjusted(7, 7, -7, -7)
        start = c.mapToGlobal(QPoint(0, 0))
        width = min(470, space.width())
        x = max(space.left(), min(start.x() + c.width() - width, space.right() - width + 1))
        below = space.bottom() - start.y() - c.height() - 4
        above = start.y() - space.top() - 5
        wanted = min(427, 90 + 56 * (c.count() - 1))
        upwards = below < wanted and above > below
        height = min(wanted, max(above, below))
        y = start.y() - height - 5 if upwards else start.y() + c.height() + 5
        self.setGeometry(x, y, width, height)
        self.words.clear()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.filter()
        self.show()
        self.search.setFocus(Qt.FocusReason.PopupFocusReason)

    def hideEvent(self, event):
        self.words.clear()
        super().hideEvent(event)
        self.combo.hidePopup()


class TargetCombo(Combo):
    def __init__(self, chapters):
        super().__init__()
        # 下拉候选可有数千项。首次显示时也无需测量每个标题的宽度。
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)
        self.chapters = chapters
        self.choices = Choices(self)
        self.setModel(self.choices)
        self.view().setUniformItemSizes(True)
        self.popup = None
        self.same = frozenset()
        self.setToolTip("可按章节、题名和编号查找。同号结果排在前面。")

    def reset(self):
        if self.popup is not None:
            self.popup.hide()
            self.popup.results.set_items({}, ())
        self.choices.set_items({}, ())
        self.same = frozenset()

    def bind(self, targets, options, matches, selected):
        self.same = frozenset(matches)
        rest = (k for k in options if k not in self.same)
        self.choices.set_items(targets, ("", *matches, *rest), "选择实际引用目标…")
        self.choose(selected or "")

    def placeholder(self, text):
        if text != self.choices.placeholder:
            self.choices.placeholder = text
            first = self.choices.index(0, 0)
            self.choices.dataChanged.emit(first, first, [Qt.ItemDataRole.DisplayRole])

    def choose(self, value):
        try:
            i = self.choices.ids.index(value)
        except ValueError:
            i = 0
        self.setCurrentIndex(i)

    def showPopup(self):
        if self.count() <= 1:
            return
        if self.popup is None:
            self.popup = TargetMenu(self)
        self.popup.show_at_combo()
