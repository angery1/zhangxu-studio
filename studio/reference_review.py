"""成组复核章节内的手打引用。选择仅存在于弹窗，只有勾选并确认的行才交给重编号计划。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QAbstractListModel, QModelIndex, QRect, QSize, QEvent
from PyQt6.QtGui import QColor, QFontMetrics
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QListView,
    QLineEdit,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
)
from .themes import current
from .visual import box, line, label, button, Combo, ui_font
from .target_picker import chapter, folded, context_parts


class ReviewList(QAbstractListModel):
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.plan = plan
        self.visible = []
        self.checked = set()

    def assign(self, rows):
        self.beginResetModel()
        self.visible = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def flags(self, index):
        return super().flags(index) | Qt.ItemFlag.ItemIsUserCheckable

    def data(self, index, role):
        if not index.isValid() or not 0 <= index.row() < len(self.visible):
            return
        row = self.visible[index.row()]
        t = row.token
        chosen = t.code in self.checked
        if role == Qt.ItemDataRole.CheckStateRole:
            return Qt.CheckState.Checked if chosen else Qt.CheckState.Unchecked
        if role in (
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.ToolTipRole,
            Qt.ItemDataRole.AccessibleTextRole,
        ):
            dest = self.plan.targets[row.suggestion]
            return f"第 {t.block + 1} 项    {t.context}\n{t.label} → {dest.after}    {dest.token.context}"

    def mark(self, indices, on):
        if not indices:
            return
        for i in indices:
            ident = self.visible[i].token.code
            if on:
                self.checked.add(ident)
            else:
                self.checked.discard(ident)
        self.dataChanged.emit(
            self.index(indices[0]), self.index(indices[-1]), [Qt.ItemDataRole.CheckStateRole]
        )

    def setData(self, index, value, role):
        if role != Qt.ItemDataRole.CheckStateRole or not index.isValid():
            return False
        self.mark([index.row()], value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value))
        return True


class ReviewCard(QStyledItemDelegate):
    def sizeHint(self, opt, index):
        return QSize(250, 77)

    def editorEvent(self, event, model, option, index):
        toggle = (
            event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
        )
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            toggle = True
        if toggle:
            model.mark([index.row()], index.data(Qt.ItemDataRole.CheckStateRole) != Qt.CheckState.Checked)
            return True
        return False

    def paint(self, p, opt, index):
        model = index.model()
        row = model.visible[index.row()]
        t = row.token
        dest = model.plan.targets[row.suggestion]
        checked = t.code in model.checked
        focused = bool(opt.state & QStyle.StateFlag.State_Selected)
        palette = current()
        p.save()
        p.setClipRect(opt.rect)
        rect = opt.rect.adjusted(0, 2, -5, -2)
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setPen(QColor(palette.accent if focused else palette.line))
        p.setBrush(
            QColor(
                palette.tint
                if checked
                else palette.aside
                if opt.state & QStyle.StateFlag.State_MouseOver
                else palette.paper
            )
        )
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 10, 10)
        check = QRect(rect.x() + 14, rect.center().y() - 9, 18, 18)
        p.setPen(QColor(palette.action if checked else palette.quiet))
        p.setBrush(QColor(palette.action if checked else palette.paper))
        p.drawRoundedRect(check, 5, 5)
        if checked:
            p.setPen(QColor("#FFFFFF"))
            p.setFont(ui_font(14, 600))
            p.drawText(check, Qt.AlignmentFlag.AlignCenter, "✓")
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        x = rect.x() + 47

        def text(text, x, y, width, font, color, elide=Qt.TextElideMode.ElideRight):
            p.setFont(font)
            p.setPen(QColor(color))
            msg = p.fontMetrics().elidedText(text, elide, max(1, width))
            p.drawText(QRect(x, y, width, 22), align, msg)
            return p.fontMetrics().horizontalAdvance(msg)

        top = rect.y() + 11
        text(f"{chapter(t)}  ·  第 {t.block + 1} 项", x, top, 157, ui_font(12), palette.muted)
        text(t.label + "  →  " + dest.after, x, top + 26, 157, ui_font(14, 600), palette.accent)
        x += 171
        width = rect.right() - x - 14
        lead, term, tail = context_parts(t)
        main = ui_font(13)
        whole = QFontMetrics(main).horizontalAdvance(t.context)
        max_lead = width if whole + 12 <= width else int(width * 0.46)
        start = x + text(lead, x, top, max_lead, main, palette.ink, Qt.TextElideMode.ElideLeft)
        start += text(term, start, top, min(150, x + width - start), ui_font(13, 600), palette.accent)
        text(tail, start, top, x + width - start, main, palette.ink)
        text(
            f"指向第 {dest.token.block + 1} 项   ·   {dest.token.context}",
            x,
            top + 26,
            width,
            main,
            palette.muted,
        )
        p.restore()


class ReferenceReview(QDialog):
    def __init__(self, parent, plan):
        super().__init__(parent)
        self.setWindowTitle("按章核对手打引用")
        self.setMinimumSize(695, 420)
        screen = self.screen().availableGeometry()
        self.rows = [r for r in plan.rows if r.suggestion]
        wanted = 236 + 77 * len(self.rows)
        self.resize(min(945, screen.width() - 48), min(wanted, 659, screen.height() - 75))
        self.choices = {}
        self.words = {}
        outer = box(self, True, margin=(22, 18, 22, 16), gap=10)
        outer.addWidget(label("核对本章的同号引用", "title"))
        blurb = label(
            "这些编号在多章重复，本章只有一个同号目标。请对照原句和题注，勾选确实指向本章的引用。其余逐条确认。",
            "caption",
        )
        blurb.setWordWrap(True)
        outer.addWidget(blurb)
        controls = box(gap=9)
        self.section = Combo({0: "全部章节", **{r.token.section: chapter(r.token) for r in self.rows}})
        self.section.setAccessibleName("按引用所在章筛选")
        self.section.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.section.setFixedWidth(139)
        controls.addWidget(self.section)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("查找原句、目标题注或编号")
        controls.addWidget(self.query, 1)
        self.mark_all = button("勾选筛选结果", kind="flat")
        controls.addWidget(self.mark_all)
        outer.addLayout(controls)
        self.view = QListView()
        self.view.setAccessibleName("逐条勾选本章引用")
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.model = ReviewList(self, plan)
        self.view.setModel(self.model)
        self.view.setItemDelegate(ReviewCard(self))
        outer.addWidget(self.view, 1)
        self.empty = label("没有匹配的引用。请换一个章节或关键词。", "caption")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(self.empty, 1)
        outer.addWidget(line())
        foot = box(gap=10)
        self.status = label("", "caption")
        foot.addWidget(self.status, 1)
        reset = button("全部取消勾选", kind="link")
        reset.clicked.connect(self.clear)
        foot.addWidget(reset)
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.adopt = button("采用勾选项", kind="primary")
        self.adopt.clicked.connect(self.commit)
        foot.addWidget(self.adopt)
        outer.addLayout(foot)
        for btn in (self.adopt, cancel, reset, self.mark_all):
            btn.setAutoDefault(False)
        self.query.textChanged.connect(self.refresh)
        self.section.currentIndexChanged.connect(self.refresh)
        self.mark_all.clicked.connect(self.toggle_group)
        self.model.dataChanged.connect(self.update_status)
        self.refresh()

    def refresh(self):
        section = self.section.currentData()
        query = folded(self.query.text())
        rows = []
        for r in self.rows:
            if section and r.token.section != section:
                continue
            if query:
                key = r.token.code
                if key not in self.words:
                    dest = self.model.plan.targets[r.suggestion]
                    self.words[key] = folded(
                        f"{r.token.context}|{r.token.label}|{dest.after}|{dest.token.context}"
                    )
                if query not in self.words[key]:
                    continue
            rows.append(r)
        self.model.assign(rows)
        self.view.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.view.scrollToTop()
        self.update_status()

    def update_status(self, *_):
        ids = self.model.checked
        count = len(self.model.visible)
        visible = sum(r.token.code in ids for r in self.model.visible)
        extra = len(ids) - visible
        self.all_shown = visible == count and count > 0
        self.mark_all.setEnabled(bool(count))
        self.mark_all.setText(f"取消这 {count} 处" if self.all_shown else f"勾选这 {count} 处")
        self.status.setText(
            f"已勾选 {len(ids)} / {len(self.rows)} 处" + (f"   ·   另有 {extra} 处在筛选外" if extra else "")
        )
        self.adopt.setText(f"采用 {len(ids)} 处" if ids else "采用勾选项")
        self.adopt.setEnabled(bool(ids))

    def toggle_group(self):
        self.model.mark(range(self.model.rowCount()), not self.all_shown)

    def clear(self):
        self.model.checked.clear()
        self.view.viewport().update()
        self.update_status()

    def commit(self):
        if self.model.checked:
            self.choices = {
                r.token.code: r.suggestion for r in self.rows if r.token.code in self.model.checked
            }
            self.accept()
