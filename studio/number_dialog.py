"""审阅一个完整的重编号方案。用户的选择只有按下应用才进入工作台。"""

from __future__ import annotations

from copy import deepcopy
from collections import Counter, defaultdict
from html import escape
import re
from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QScrollArea,
    QWidget,
    QLayout,
    QDialog,
    QFrame,
    QLineEdit,
    QTableView,
    QHeaderView,
    QAbstractItemView,
)

from .themes import skin, tone
from .measures import MeasureBox
from .target_picker import TargetCombo, chapter, context_parts
from .visual import (
    A,
    GREEN,
    ORANGE,
    SUB,
    SP,
    Combo,
    Segment,
    box,
    button,
    label,
    glyph,
    line,
    setname,
    ui_font,
)
from .renumber import TYPES, settings, make_plan

NAMES = {
    "target": "编号",
    "continuation": "续题",
    "manual": "手打引用",
    "word": "Word 引用",
    "counter": "独立序号",
}
ROLE = {"figcap": "图题", "tabcap": "表题", "equation": "公式"}


def title(row):
    t = row.token
    if t.kind == "target":
        return ROLE[t.role]
    return NAMES[t.kind]


class ReviewModel(QAbstractTableModel):
    headers = ("位置", "类型", "原编号", "新编号", "原文节选")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def assign(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, col, orient, role):
        if role == Qt.ItemDataRole.DisplayRole and orient == Qt.Orientation.Horizontal:
            return self.headers[col]

    def data(self, idx, role):
        if not idx.isValid() or idx.row() >= len(self.rows):
            return
        row = self.rows[idx.row()]
        t = row.token
        col = idx.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 4:
                i = idx.row()
                if t.kind in ("manual", "word") and (
                    (i and self.rows[i - 1].token.block == t.block)
                    or (i + 1 < len(self.rows) and self.rows[i + 1].token.block == t.block)
                ):
                    # 同一段有多处引用时直接显示命中所在的分句，右侧仍保留完整语境。
                    left, term, right = context_parts(t)
                    left = re.split(r"[。！？；，;,!?]", left)[-1]
                    right = re.split(r"(?<=[。！？；，;,!?])", right, 1)[0]
                    return (left + term + right).strip()
                return t.context
            return (
                chapter(t),
                title(row),
                t.label,
                ("待确认" if row.pending else "保留" if row.kept else row.after),
            )[col]
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"第 {t.block + 1} 项  ·  {chapter(t)}\n{t.context}\n{row.why}"
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 3:
                return QColor(tone(ORANGE if row.pending else GREEN if row.changed else SUB))
            if col == 0 or col == 4:
                return QColor(tone(SUB))
        if role == Qt.ItemDataRole.FontRole and col == 3:
            return ui_font(13, 600)


class NumberDialog(QDialog):
    def __init__(self, parent, data, saved=None):
        super().__init__(parent)
        self.setWindowTitle("重排编号与引用")
        self.setMinimumSize(782, 528)
        area = self.screen().availableGeometry()
        self.resize(min(1150, area.width() - 60), min(745, area.height() - 72))
        self.catalog = data
        self.output = None
        self.saved = saved or {}
        self.initial = deepcopy(self.saved) if self.saved.get("stamp") == data.stamp else settings()
        self.answers = dict(self.initial["answers"])
        self.steps = []
        self.plan = None
        self.default_focus = True
        root = box(self, True)
        header = box(margin=(24, 17, 24, 13), gap=12)
        header.addWidget(glyph("numbers", A, 27))
        text = box(vertical=True, gap=3)
        text.addWidget(label("重排编号与引用", "title"))
        text.addWidget(label("图、表和公式分别计数。核对后统一应用，可用 Ctrl+Z 撤销。", "caption"))
        header.addLayout(text, 1)
        self.summary = label("", "pill")
        self.summary.setFixedHeight(28)
        header.addWidget(self.summary)
        root.addLayout(header)
        options = box(margin=(24, 1, 24, 15), gap=9)
        self.mode = Segment([("chapter", "按章"), ("continuous", "全文连续")], self.initial["mode"])
        self.mode.setFixedWidth(176)
        options.addWidget(self.mode)
        self.join = Combo({"-": "短横线    2-1", ".": "圆点    2.1"})
        self.join.setAccessibleName("章号与序号连接符")
        self.join.choose(self.initial["join"])
        self.join.setSizePolicy(SP.Fixed, SP.Fixed)
        self.join.setFixedWidth(134)
        options.addWidget(self.join)
        self.start = MeasureBox(
            1, 9999, 1, tuple(range(1, 11)), "章", keep=(0, "自动"), places=0, show_unit=False
        )
        self.start.setAccessibleName("首章号，零为按原稿识别")
        self.start.setToolTip(
            "「自动」按一级标题判断章号，如「第二章」「二、」「2」。没有章号时，可选或输入起始章号。"
        )
        self.start.setSizePolicy(SP.Fixed, SP.Fixed)
        self.start.setFixedWidth(65)
        self.start.setValue(self.initial["start"])
        options.addWidget(label("首章号", "caption"))
        options.addWidget(self.start)
        options.addStretch(1)
        self.scope = {}
        for k in TYPES:
            btn = button(ROLE[k], kind="flat", width=58)
            btn.setCheckable(True)
            btn.setChecked(k in self.initial["roles"])
            btn.clicked.connect(self.rebuild)
            self.scope[k] = btn
            options.addWidget(btn)
        root.addLayout(options)
        root.addWidget(line())
        tools = box(margin=(23, 12, 23, 12), gap=14)
        self.filter = Segment(
            [
                ("all", "全部"),
                ("target", "编号"),
                ("manual", "手打引用"),
                ("word", "Word 引用"),
                ("pending", "待确认"),
            ]
        )
        self.filter.setMinimumWidth(453)
        self.filter.setMaximumWidth(620)
        tools.addWidget(self.filter, 2)
        self.query = QLineEdit()
        self.query.setPlaceholderText("查找编号或原文")
        self.query.setClearButtonEnabled(True)
        self.query.setMaximumWidth(285)
        self.query.setMinimumWidth(140)
        tools.addStretch()
        tools.addWidget(self.query, 1)
        root.addLayout(tools)
        content = box(margin=(24, 0, 24, 14), gap=15)
        self.list = QTableView()
        self.model = ReviewModel(self)
        self.list.setModel(self.model)
        self.list.setAccessibleName("编号及引用对照表")
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setShowGrid(False)
        self.list.setWordWrap(False)
        self.list.verticalHeader().hide()
        self.list.verticalHeader().setDefaultSectionSize(39)
        skin(
            self.list,
            "QTableView {background:white; color:#1D1D20; outline:none; font-size:13px; border:none;} QTableView::item{padding-left:5px;border-bottom:1px solid #EFF0F4;} QTableView::item:selected {background:#E7F2FF;color:#095BB7;} QHeaderView::section{border:none;background:#F5F6F8; color:#545963; padding:6px; font-size:12px; text-align:left;}",
        )
        self.list.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.list.horizontalHeader().setMinimumSectionSize(58)
        self.list.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for j, n in enumerate([76, 87, 93, 94]):
            self.list.setColumnWidth(j, n)
        self.list.setMinimumWidth(375)
        content.addWidget(self.list, 1)
        self.panel = setname(QFrame(), "well")
        self.panel.setFixedWidth(300)
        self.panel_layout = box(self.panel, True, margin=(16, 14, 16, 14), gap=8)
        self.context_area = QScrollArea()
        self.context_area.setFrameShape(QFrame.Shape.NoFrame)
        self.context_area.setWidgetResizable(True)
        self.context_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        context = QWidget()
        self.context_layout = info = box(context, True, gap=8)
        info.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.context_area.setWidget(context)
        self.context_area.viewport().setAutoFillBackground(False)
        context.setAutoFillBackground(False)
        self.panel_layout.addWidget(self.context_area, 1)
        self.which = label("", "caption")
        info.addWidget(self.which)
        self.transition = label("", "title")
        self.transition.setWordWrap(True)
        self.transition.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.transition)
        self.detail = label("")
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(20)
        self.detail.setSizePolicy(SP.Ignored, SP.Preferred)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.detail)
        self.why = label("", "caption")
        self.why.setWordWrap(True)
        self.why.setSizePolicy(SP.Ignored, SP.Preferred)
        self.why.setTextFormat(Qt.TextFormat.PlainText)
        info.addWidget(self.why)
        info.addStretch()
        info = self.panel_layout
        self.matches = []
        self.shortcuts = []
        for pos in range(2):
            btn = button("同号候选", kind="candidate")
            btn.setCheckable(True)
            btn.setSizePolicy(SP.Ignored, SP.Fixed)
            btn.setFixedHeight(45)
            btn.clicked.connect(lambda checked=False, i=pos: self._candidate(i))
            info.addWidget(btn)
            self.shortcuts.append(btn)
        self.pick = TargetCombo(data.chapters)
        self.by_number = defaultdict(list)
        for item in self.catalog.targets:
            if item.kind == "target" and not item.parent:
                self.by_number[item.role, item.key].append(item.code)
        self.pick.setSizePolicy(SP.Ignored, SP.Fixed)
        self.pick.setAccessibleName("选择实际引用目标")
        self.pick.activated.connect(self._picked)
        info.addWidget(self.pick)
        self.target = label("", "captionDark")
        self.target.setWordWrap(True)
        self.target.setTextFormat(Qt.TextFormat.PlainText)
        self.target.setSizePolicy(SP.Ignored, SP.Preferred)
        info.addWidget(self.target)
        self.resolve = button("采用该目标", kind="primary")
        self.resolve.clicked.connect(self.resolve_row)
        info.addWidget(self.resolve)
        row = box(gap=5)
        self.keep = button("保留原文", kind="flat")
        self.keep.clicked.connect(lambda: self.answer("keep"))
        self.restore = button("恢复判断", kind="flat")
        self.restore.clicked.connect(lambda: self.answer(None))
        row.addWidget(self.keep, 1)
        row.addWidget(self.restore, 1)
        info.addLayout(row)
        content.addWidget(self.panel)
        root.addLayout(content, 1)
        root.addWidget(line())
        row = box(margin=(23, 12, 23, 15), gap=9)
        self.back = button("", "undo", "撤销上次指定    Ctrl+Z", width=31)
        self.back.clicked.connect(self.undo_decision)
        row.addWidget(self.back)
        self.clear = button("还原原稿编号", kind="flat")
        self.clear.setVisible(bool(saved))
        self.clear.clicked.connect(self.remove)
        row.addWidget(self.clear)
        self.batch = button("按章核对", kind="flat")
        self.batch.setToolTip("先查看同号引用和本章目标，勾选确认后再采用。")
        self.batch.clicked.connect(self.review_chapters)
        row.addWidget(self.batch)
        self.stat = label("", "caption")
        self.stat.setSizePolicy(SP.Ignored, SP.Preferred)
        row.addWidget(self.stat, 1)
        self.next = button("下一处疑点", kind="flat")
        self.next.clicked.connect(self.next_issue)
        row.addWidget(self.next)
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.submit = button("应用重编号", kind="primary")
        self.submit.clicked.connect(self.commit)
        row.addWidget(self.submit)
        root.addLayout(row)
        self.mode.changed.connect(self.rebuild)
        self.join.activated.connect(self.rebuild)
        self.start.valueChanged.connect(self.rebuild)
        self.start.invalid.connect(self.stat.setText)
        self.query.textChanged.connect(self.refresh)
        self.filter.changed.connect(self.refresh)
        self.list.selectionModel().currentRowChanged.connect(self.show_row)
        for key, fn in (
            ("Ctrl+Enter", self.commit),
            ("Ctrl+Return", self.commit),
            ("Ctrl+F", self.query.setFocus),
            ("Ctrl+Z", self.undo_decision),
            ("F6", self.next_issue),
        ):
            QShortcut(QKeySequence(key), self, activated=fn)
        self.rebuild()

    def current(self):
        i = self.list.currentIndex().row()
        if 0 <= i < len(self.model.rows):
            return self.model.rows[i]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.height() < 625
        vpad = 9 if compact else 14
        self.panel_layout.setContentsMargins(14, vpad, 14, vpad)
        self.panel_layout.setSpacing(5 if compact else 8)
        self.context_layout.setSpacing(4 if compact else 8)
        self.panel.setFixedWidth(300 if self.width() >= 985 else 258)
        self._show_choices()
        if self.current() and self.pick.count():
            self._picked()
        for j, n in enumerate([76, 88, 100, 100] if self.width() > 955 else [59, 73, 75, 75]):
            self.list.setColumnWidth(j, n)

    def rebuild(self, *_, select=None, advance=None):
        roles = [k for k, v in self.scope.items() if v.isChecked()]
        if not roles:
            trigger = self.sender()
            if trigger in self.scope.values():
                trigger.setChecked(True)
            else:
                self.scope["tabcap"].setChecked(True)
            return
        current = self.current()
        if current and not select:
            select = current.token.code
        by_chapter = self.mode.value() == "chapter"
        self.join.setEnabled(by_chapter)
        self.start.setEnabled(by_chapter)
        self.plan = make_plan(
            self.catalog,
            settings(
                self.mode.value(), self.join.currentData(), roles, int(self.start.value()), self.answers
            ),
        )
        count = Counter(
            "target" if x.token.kind in ("continuation", "counter") else x.token.kind for x in self.plan.rows
        )
        remaining = len(self.plan.pending)
        self.summary.setText(f"{len(self.plan.changed)} 处改动   ·   {remaining} 处待确认")
        for key, txt in (
            ("target", "编号"),
            ("manual", "手打引用"),
            ("word", "Word 引用"),
            ("pending", "待确认"),
        ):
            self.filter.buttons[key].setText(f"{txt} {remaining if key == 'pending' else count[key]}")
        s = self.plan.stats()
        self.can_submit = not remaining and (
            bool(self.plan.changed) or bool(self.saved and self.saved != self.plan.options)
        )
        self.submit.setEnabled(self.can_submit)
        self.back.setEnabled(bool(self.steps))
        proposed = sum(bool(r.suggestion) for r in self.plan.rows)
        self.batch.setVisible(proposed >= 2)
        self.batch.setText(f"按章核对 {proposed} 处")
        self.next.setVisible(bool(remaining))
        self.stat.setText(
            f"改 {s['renumbered']} 个编号   ·   同步 {s['manual_refs'] + s['word_refs']} 处引用   ·   保留 {s['numbers_kept']} 处"
            + (f"   ·   保护 {s['seq_preserved']} 个独立序号" if s["seq_preserved"] else "")
            + (f"   ·   跳过 {self.plan.ignored} 处复杂结构" if self.plan.ignored else "")
        )
        self.stat.setToolTip(self.stat.text() + "。自动目录、脚注、文本框与修订请在 Word 复核。")
        if self.filter.value() == "pending" and not remaining:
            self.filter.set("all")
        if advance is not None and remaining:
            select = self._after(advance)
        elif self.default_focus and remaining:
            select = self.plan.pending[0].token.code
        self.default_focus = False
        self.refresh(select=select)

    def refresh(self, *_, select=None):
        k = self.filter.value()
        term = self.query.text().strip().casefold()
        rows = []
        index = 0
        for v in self.plan.rows:
            t = v.token
            if k == "pending" and not v.pending:
                continue
            if (
                k not in ("all", "pending")
                and t.kind != k
                and not (k == "target" and t.kind in ("continuation", "counter"))
            ):
                continue
            if term and term not in (t.context + " " + t.label + " " + v.after + " " + title(v)).casefold():
                continue
            if select == t.code:
                index = len(rows)
            rows.append(v)
        self.model.assign(rows)
        if rows:
            self.list.setCurrentIndex(self.model.index(index, 0))
        else:
            self.show_row()

    def show_row(self, *_):
        r = self.current()
        self.submit.setEnabled(self.can_submit)
        self.batch.setEnabled(True)
        self.context_area.verticalScrollBar().setValue(0)
        self.pick.reset()
        self.matches = []
        self.target.setToolTip("")
        for w in (*self.shortcuts, self.keep, self.restore, self.resolve, self.pick, self.target):
            w.hide()
        if r is None:
            self.which.setText("没有匹配项")
            self.transition.setText("调整查找范围" if self.plan.rows else "还没有可重排的编号")
            self.detail.setToolTip("")
            self.detail.setText(
                "切换到「全部」，或更换关键词。"
                if self.plan.rows
                else "请先在全文识别中确认图题、表题和公式。这里只处理已有编号。"
            )
            self.why.clear()
            return
        t = r.token
        self.which.setText(f"{chapter(t)}   ·   第 {t.block + 1} 项   ·   {title(r)}")
        self.transition.setText(
            t.label + "   →   " + ("待确认" if r.pending else "保留原文" if r.kept else r.after)
        )
        if t.kind == "counter" and t.issue:
            self.transition.setText("共用序列   ·   请整组保留" if r.pending else "已整组保留")
        left, term, right = context_parts(t)
        self.detail.setText(
            escape(left) + f'<b style="color:{tone(A)}"><u>{escape(term)}</u></b>' + escape(right)
        )
        self.detail.setToolTip(t.context)
        self.why.setText(r.why)
        self.keep.setVisible(
            (not r.kept or r.pending)
            and not (t.kind == "word" and r.options)
            and not (t.parent and not t.issue and not t.seq)
        )
        self.restore.setVisible(t.code in self.answers)
        self.keep.setText("整组保留" if t.kind == "counter" else "保留原文")
        if t.kind == "counter":
            self.resolve.setEnabled(r.pending and not t.issue)
            self.resolve.setVisible(self.resolve.isEnabled())
            self.resolve.setText("保持此值并设置计数起点")
            return
        if t.kind == "target":
            self.resolve.setEnabled(True)
            self.resolve.setVisible(
                r.pending and not r.kept and not t.parent and bool(t.cautious) and "冲突" not in r.why
            )
            self.resolve.setText(f"确认为 {r.after}")
            links = sum(x.target == t.code for x in self.plan.rows)
            if not r.pending:
                self.target.setText(f"有 {links} 处引用指向此项。" if links else "未找到指向该项的引用。")
                self.target.show()
            return
        if not r.options:
            return
        if t.kind == "word":
            self.target.setText("书签目标   ·   " + self.plan.targets[t.pinned].token.context[:42])
            self.target.show()
            return
        same = self.by_number.get((t.role, t.key), ())
        if t.kind == "continuation":
            same = [key for key in same if self.plan.targets[key].token.block < t.block]
        if len(same) > 2:
            # 只调整建议次序，绝不替用户确认跨章重号。
            same = sorted(same, key=lambda k: self.plan.targets[k].token.section != t.section)
        self.matches = list(same) if r.pending else []
        self.pick.bind(self.plan.targets, r.options, same, r.target)
        self.pick.show()
        self.resolve.show()
        self.resolve.setText("采用该目标")
        self._show_choices()
        self._picked()

    def _show_choices(self):
        visible = bool(self.matches and self.height() >= 685 and len(self.matches) >= 2)
        for i, btn in enumerate(self.shortcuts):
            btn.setVisible(visible)
            if visible:
                key = self.matches[i]
                choice = self.plan.targets[key]
                obj = choice.token
                body = btn.fontMetrics().elidedText(
                    obj.context, Qt.TextElideMode.ElideRight, self.panel.width() - 67
                )
                btn.setText(f"{chapter(obj)}   →   {choice.after}\n{body.replace('&', '&&')}")
                btn.setToolTip(obj.context)
                btn.setChecked(self.pick.currentData() == key)
        if len(self.matches) > 1 and self.pick.count():
            self.pick.placeholder(
                f"查找目标 · {len(self.matches)} 处同号"
                if len(self.matches) > 2
                else "更多目标…"
                if visible
                else "选择实际引用目标…"
            )

    def _candidate(self, i):
        if i < len(self.matches):
            self.pick.choose(self.matches[i])
            self._picked()

    def _picked(self, *_):
        key = self.pick.currentData()
        row = self.current()
        alternate = bool(key and row and key != row.target)
        self.resolve.setEnabled(alternate)
        self.batch.setEnabled(not alternate)
        self.resolve.setText("目标已采用" if key and not alternate else "采用该目标")
        self.submit.setEnabled(self.can_submit and not alternate)
        self.target.setVisible(
            bool(key) and not (self.height() >= 685 and len(self.matches) >= 2 and key in self.matches[:2])
        )
        for i, btn in enumerate(self.shortcuts):
            btn.setChecked(i < len(self.matches) and key == self.matches[i])
        if row and (row.pending or key):
            self.transition.setText(
                row.token.label + "   →   " + (self.plan.targets[key].after if key else "待确认")
            )
        if key:
            choice = self.plan.targets[key]
            obj = choice.token
            self.target.setText(
                obj.context[:38]
                if self.height() < 625
                else f"{obj.label} → {choice.after}    {obj.context[:38]}"
            )
            self.target.setToolTip(obj.context)

    def resolve_row(self):
        r = self.current()
        if r and self.resolve.isEnabled():
            choice = "apply" if r.token.kind in ("target", "counter") else self.pick.currentData()
            if choice:
                self.answer(choice)

    def answer(self, value):
        r = self.current()
        if not r:
            return
        code = r.token.code
        self.steps.append({code: self.answers.get(code)})
        if value:
            self.answers[code] = value
        else:
            self.answers.pop(code, None)
        # 先记录原稿位置。待确认筛选会在重建后删除已处理行，此时不能再按界面行号前进。
        if value and r.pending:
            self.query.blockSignals(True)
            self.query.clear()
            self.query.blockSignals(False)
            if self.filter.value() != "all":
                self.filter.set("pending")
            self.rebuild(select=code, advance=(r.token.block, r.token.a))
        else:
            self.rebuild(select=code)

    def review_chapters(self):
        from .reference_review import ReferenceReview

        d = ReferenceReview(self, self.plan)
        try:
            if d.exec() != QDialog.DialogCode.Accepted or not d.choices:
                return
            self.steps.append({k: self.answers.get(k) for k in d.choices})
            self.answers.update(d.choices)
            self.query.clear()
            self.filter.set("pending")
            self.rebuild(select=next(iter(d.choices)), advance=(-1, -1))
        finally:
            d.deleteLater()

    def undo_decision(self):
        if not self.steps:
            return
        before = self.steps.pop()
        for key, value in before.items():
            if value:
                self.answers[key] = value
            else:
                self.answers.pop(key, None)
        self.filter.set("all")
        self.query.clear()
        self.rebuild(select=next(iter(before)))

    def _after(self, position):
        pending = self.plan.pending
        return next(
            (r.token.code for r in pending if (r.token.block, r.token.a) > position), pending[0].token.code
        )

    def next_issue(self):
        row = self.current()
        if not self.plan.pending:
            return
        key = self._after((row.token.block, row.token.a) if row else (-1, -1))
        self.query.clear()
        if self.filter.value() != "all":
            self.filter.set("pending")
        self.refresh(select=key)

    def remove(self):
        self.output = {}
        self.accept()

    def commit(self):
        if not self.submit.isEnabled():
            if self.pick.isVisible() and self.resolve.isEnabled():
                self.resolve_row()
                return
            self.next_issue()
            return
        self.output = deepcopy(self.plan.options)
        self.accept()
