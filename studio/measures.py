"""排版数值选择器。只提交一次选定值，编辑过程中不请求排版。"""

from __future__ import annotations

import math
import re
import unicodedata

from PyQt6.QtCore import QEvent, QModelIndex, QSize, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence, QPainter, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QCompleter, QLineEdit, QStyle, QStyledItemDelegate, QToolButton

from .presets import SIZES
from .themes import current
from .visual import A, SUB, SP, icon, pixmap, ui_font

POINTS = (0, 3, 6, 9, 12, 15, 18, 24, 30, 36)
LINES = (0, 0.25, 0.5, 0.75, 1, 1.5, 2, 2.5, 3)
HEIGHTS = (12, 14, 15, 16, 18, 20, 22, 24, 26, 28, 30, 32, 36)
MULTIPLES = (1, 1.15, 1.25, 1.3, 1.5, 1.75, 2, 2.5, 3)
INDENTS = (0, 0.5, 1, 1.5, 2, 2.5, 3, 4)
TRACKING = (-0.5, -0.35, -0.25, -0.1, 0, 0.1, 0.25, 0.5, 1, 1.5, 2)
MARGINS = (0, 1, 1.27, 1.5, 2, 2.5, 2.54, 3, 3.17, 3.5, 4)
FONT_NAME = {v: k for k, v in SIZES.items()}
# 在首屏同时展示常用字号和「保留原稿」。仍可从列表选取全部中文字号。
FONT_SIZES = tuple(sorted(FONT_NAME, key=lambda n: (n < 9, n)))


class _MeasureRows(QStyledItemDelegate):
    """勾号表示已应用的值，背景只跟随鼠标和按键。按需创建列表。"""

    def __init__(self, box, parent):
        super().__init__(parent)
        self.box = box

    def sizeHint(self, option, index):
        return QSize(130, 31)

    def paint(self, painter, option, index):
        theme = current()
        box = self.box
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        value = index.data(Qt.ItemDataRole.UserRole)
        if active:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.tint))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
        row = rect.adjusted(10, 0, -27, 0)
        label = index.data()
        if box.is_size and value in FONT_NAME:
            label = FONT_NAME[value]
            painter.setPen(QColor(theme.muted))
            painter.setFont(ui_font(12))
            painter.drawText(
                row, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{value:g} 磅"
            )
            if value == FONT_SIZES[0] or value == min(FONT_NAME):
                painter.setPen(QColor(theme.line))
                painter.drawLine(row.left(), row.top(), rect.right() - 10, row.top())
        selected = value == box.value() or (value is None and box.findData(box.value()) < 0)
        if selected and value is None:
            label = f"自定义 · {box.value():g} {box.unit}"
        painter.setFont(ui_font(13, 500 if selected else 400))
        painter.setPen(QColor(theme.accent if selected or active else theme.ink))
        painter.drawText(row, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        if selected or value is None:
            mark = pixmap("check" if selected else "edit", A if selected else SUB, 14)
            painter.drawPixmap(rect.right() - 21, rect.center().y() - 6, mark)
        painter.restore()


class MeasureBox(QLineEdit):
    """列表提供常用值，编辑区支持自定磅数、中文字号和原有键盘微调。"""

    valueChanged = pyqtSignal(float)
    invalid = pyqtSignal(str)

    def __init__(
        self, low, high, step, values, unit, *, keep=None, start=None, size=False, show_unit=True, places=2
    ):
        super().__init__()
        self.low, self.high, self.step = low, high, step
        self.keep = keep
        self.start = low if start is None else start
        self._muted = False
        self.is_size = size
        self.places = places
        self.show_unit = show_unit
        self._value = low if keep is None else keep[0]
        self._spec = None
        self._first_click = True
        self._popup = None
        self.setObjectName("measure")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(SP.Ignored, SP.Fixed)
        self.setMinimumWidth(45)
        self.setMaxLength(64)
        self.setTextMargins(0, 0, 20, 0)
        self.arrow = QToolButton(self)
        self.arrow.setObjectName("measureArrow")
        self.arrow.setIcon(icon("down", size=14))
        self.arrow.setIconSize(QSize(14, 14))
        self.arrow.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.arrow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.arrow.setToolTip("展开常用值   Alt+↓")
        self.arrow.setAccessibleName("展开常用值")
        self.arrow.clicked.connect(self.showPopup)
        self.configure(values, unit)
        self.editingFinished.connect(self.commit)

    @classmethod
    def font_size(cls, keep=False):
        return cls(
            1,
            96 if keep else 200,
            0.5,
            FONT_SIZES,
            "磅",
            keep=(0, "保留原稿") if keep else None,
            start=12,
            size=True,
            show_unit=keep,
        )

    def configure(self, values, unit, *, step=None, high=None):
        """单位切换或载入方案时重建候选。不能将自定义值改成最近的预设。"""
        if step is not None:
            self.step = step
        if high is not None:
            self.high = high
        if self._spec == (values, unit):
            return
        self.unit = unit
        self._spec = (values, unit)
        self._choices = ((self.keep[0],) if self.keep else ()) + (None,) + values
        if self._popup:
            self._popup.popup().hide()
            self._popup.deleteLater()
            self._popup = None
        self._render()
        example = "小四、12 或 10.5 磅" if self.is_size else f"{values[min(2, len(values) - 1)]:g} {unit}"
        tip = f"从列表选择，或直接输入{example}。按 Enter 确认，Esc 取消，↑ ↓ 微调。"
        if self.is_size:
            tip += "字号按半磅取整。"
        if self.keep:
            tip += f"清空后确认可恢复为「{self.keep[1]}」。"
        self.setToolTip(tip)
        self.setAccessibleDescription(tip)

    def _format(self, value, long=False):
        if self.keep and value == self.keep[0]:
            return self.keep[1]
        if self.is_size and value in FONT_NAME:
            name = FONT_NAME[value]
            if long or self.show_unit:
                return f"{name} · {value:g} 磅"
            return f"{name} {value:g}"
        return f"{value:g} {self.unit}" if long or self.show_unit or self.is_size else f"{value:g}"

    # 保留字号编辑框与原方案、模板向导之间的编辑接口。
    def setEditText(self, text):
        self.setText(text)

    setCurrentText = setEditText

    def currentText(self):
        return self.text()

    def findData(self, value):
        return self._choices.index(value) if value in self._choices else -1

    def setAccessibleName(self, name):
        super().setAccessibleName(name)
        self.arrow.setAccessibleName("选择" + name)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrow.setGeometry(self.width() - 23, 1, 22, self.height() - 2)

    def view(self):
        """只为实际点开的字段创建列表，使用 Qt 原生弹出列表处理定位、键盘和焦点。"""
        if self._popup is None:
            popup = self._popup = QCompleter(self)
            popup.setWidget(self)
            popup.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            popup.setMaxVisibleItems(10)
            model = QStandardItemModel(popup)
            for n in self._choices:
                item = QStandardItem(self._format(n, True) if n is not None else "自定义…")
                item.setData(n, Qt.ItemDataRole.UserRole)
                model.appendRow(item)
            popup.setModel(model)
            popup.activated[QModelIndex].connect(self._picked)
            view = popup.popup()
            view.setObjectName("measureChoices")
            view.setUniformItemSizes(True)
            view.setMouseTracking(True)
            view.setItemDelegate(_MeasureRows(self, view))
            view.setAccessibleName(self.accessibleName() + "常用值")
        return self._popup.popup()

    def showPopup(self):
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        view = self.view()
        index = self.findData(self._value)
        if index < 0:
            index = self.findData(None)
        rect = self.rect()
        rect.setWidth(max(170, self.width()))
        self._popup.complete(rect)
        current_row = view.model().index(index, 0)
        view.setCurrentIndex(current_row)
        view.scrollTo(current_row)

    def hidePopup(self):
        if self._popup:
            self._popup.popup().hide()

    def value(self):
        return self._value

    def set_inactive(self, inactive):
        """行距选择「保留」时不显示一个不会应用到文稿的旧值。"""
        if self._muted != inactive:
            self._muted = inactive
            self.setEnabled(not inactive)
            self._render()

    def _render(self):
        with QSignalBlocker(self):
            text = "—" if self._muted else self._format(self._value)
            self.setText(text)
            self._shown = text
            self.setCursorPosition(0)
            self.setModified(False)
            self._first_click = True

    def setValue(self, value):
        n = float(value)
        changed = self._value != n
        if not changed and self.text() == self._shown:
            return
        self._value = n
        self._render()
        if changed:
            self.valueChanged.emit(n)

    def _picked(self, index):
        if not index.isValid():
            return
        value = index.data(Qt.ItemDataRole.UserRole)
        if value is None:
            self._render()
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            self.selectAll()
        else:
            self.setValue(value)

    def _parse(self, raw):
        text = unicodedata.normalize("NFKC", raw).strip().replace("−", "-")
        if self.keep and text in ("", self.keep[1], "保留"):
            return self.keep[0]
        if self.is_size:
            if text in SIZES:
                return SIZES[text]
            if text.endswith("号") and text[:-1] in SIZES:
                return SIZES[text[:-1]]
            if text + "号" in SIZES:
                return SIZES[text + "号"]
            for n in FONT_SIZES:
                if text in (self._format(n, True), f"{FONT_NAME[n]} {n:g}"):
                    return n
        if self.unit == "章":
            text = text.removeprefix("第").strip()
        units = {"磅": "磅|pt", "cm": "cm|厘米", "字符": "字|字符"}.get(self.unit, self.unit)
        match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(?:" + units + r")?", text, re.I)
        if not match:
            return None
        n = float(match[1])
        if self.keep and n == self.keep[0]:
            return self.keep[0]
        if not math.isfinite(n) or not self.low <= n <= self.high:
            return None
        if self.is_size:
            return round(n * 2) / 2
        if not self.places and not n.is_integer():
            return None
        if self.unit == "磅" and self.step == 0.05:
            return round(n * 20) / 20
        return round(n, self.places)

    def commit(self):
        if self._muted or self.text() == self._shown or self._list_open():
            return
        n = self._parse(self.text())
        if n is None:
            self._render()
            hint = "字号名或 " if self.is_size else ""
            suffix = "的整数" if not self.places else ""
            self.invalid.emit(f"请输入{hint}{self.low:g} 至 {self.high:g} {self.unit}{suffix}，已保留原值。")
            return
        self.setValue(n)

    def _step(self, up):
        n = self._parse(self.text()) if self.text() != self._shown else self._value
        if n is None:
            self.commit()
            return
        if self.keep and n == self.keep[0]:
            if not up:
                return
            n = self.start
        elif not up and n <= self.low and self.keep:
            n = self.keep[0]
        else:
            n = min(self.high, max(self.low, n + self.step * (1 if up else -1)))
        self.setValue(round(n, self.places))
        self.selectAll()

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            if (event.key() == Qt.Key.Key_Escape and (self.text() != self._shown or self._list_open())) or (
                event.key() == Qt.Key.Key_Down and event.modifiers() == Qt.KeyboardModifier.AltModifier
            ):
                event.accept()
                return True
            # 编辑中的文字有自己的撤销栈。确认值后，放行文稿的撤销和重做。
            if (
                event.matches(QKeySequence.StandardKey.Undo)
                and not self.isUndoAvailable()
                or event.matches(QKeySequence.StandardKey.Redo)
                and not self.isRedoAvailable()
            ):
                event.ignore()
                return False
        return super().event(event)

    def focusOutEvent(self, event):
        self._first_click = True
        super().focusOutEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._first_click:
            self._first_click = False
            if not self.hasSelectedText() and self.text() == self._shown:
                self.selectAll()

    def _list_open(self):
        return self._popup is not None and self._popup.popup().isVisible()

    def keyPressEvent(self, event):
        if self._list_open() and event.key() in (
            Qt.Key.Key_Escape,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Tab,
            Qt.Key.Key_Backtab,
        ):
            # QCompleter 先询问编辑区。交还这些按键，让弹出列表自己确认或取消。
            event.ignore()
            return
        if event.key() == Qt.Key.Key_F4 or (
            event.key() == Qt.Key.Key_Down and event.modifiers() == Qt.KeyboardModifier.AltModifier
        ):
            self.showPopup()
        elif event.key() == Qt.Key.Key_Escape and self.text() != self._shown:
            self._render()
        elif not event.modifiers() and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._step(event.key() == Qt.Key.Key_Up)
        elif event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
            self.commit()
            self.selectAll()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if (
            self.hasFocus()
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
            and event.angleDelta().y()
        ):
            self._step(event.angleDelta().y() > 0)
            event.accept()
        else:
            event.ignore()
