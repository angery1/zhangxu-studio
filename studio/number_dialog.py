"""审阅一个完整的重编号方案。用户的选择只有按下应用才进入工作台。"""

from __future__ import annotations

from copy import deepcopy
from collections import Counter
from html import escape
import re
from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import QDialog, QFrame, QLineEdit, QTableView, QHeaderView, QAbstractItemView

from .themes import skin, tone
from .visual import (
    A,
    GREEN,
    ORANGE,
    SUB,
    SP,
    Combo,
    Spin,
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


def chapter(t):
    return (
        ("第 " + t.chapter + " 章" if t.chapter.isdigit() else "附录 " + t.chapter) if t.chapter else "未分章"
    )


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
            return (
                chapter(t),
                title(row),
                t.label,
                ("待确认" if row.pending else "保留" if row.kept else row.after),
                t.context,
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
        self.start = Spin(0, 9999, 1, 0)
        self.start.setSpecialValueText("自动")
        self.start.setAccessibleName("首章号，零为按原稿识别")
        self.start.setToolTip(
            "保留 0 读取一级标题，如「第二章」「二、」「2」。单章或无章号时可直接输入章号。"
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
        info = box(self.panel, True, margin=(16, 14, 16, 14), gap=8)
        self.which = label("", "caption")
        info.addWidget(self.which)
        self.transition = label("", "title")
        self.transition.setWordWrap(True)
        self.transition.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.transition)
        self.detail = label("")
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(43)
        self.detail.setSizePolicy(SP.Ignored, SP.Preferred)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info.addWidget(self.detail)
        self.why = label("", "caption")
        self.why.setWordWrap(True)
        self.why.setSizePolicy(SP.Ignored, SP.Preferred)
        info.addWidget(self.why)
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
        self.pick = Combo()
        self.pick.setSizePolicy(SP.Ignored, SP.Fixed)
        self.pick.setAccessibleName("选择实际引用目标")
        self.pick.activated.connect(self._picked)
        info.addWidget(self.pick)
        self.target = label("", "captionDark")
        self.target.setWordWrap(True)
        self.target.setSizePolicy(SP.Ignored, SP.Preferred)
        info.addWidget(self.target)
        info.addStretch()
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
        self.panel.setFixedWidth(300 if self.width() >= 985 else 258)
        self._show_choices()
        if self.current() and self.pick.count():
            self._picked()
        for j, n in enumerate([76, 88, 100, 100] if self.width() > 955 else [59, 73, 75, 75]):
            self.list.setColumnWidth(j, n)

    def rebuild(self, *_, select=None):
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
        self.submit.setEnabled(
            not remaining
            and (bool(self.plan.changed) or bool(self.saved and self.saved != self.plan.options))
        )
        self.back.setEnabled(bool(self.steps))
        self.next.setVisible(bool(remaining))
        self.stat.setText(
            f"改 {s['renumbered']} 个编号   ·   同步 {s['manual_refs'] + s['word_refs']} 处引用   ·   保留 {s['numbers_kept']} 处"
            + (f"   ·   保护 {s['seq_preserved']} 个独立序号" if s["seq_preserved"] else "")
            + (f"   ·   跳过 {self.plan.ignored} 处复杂结构" if self.plan.ignored else "")
        )
        self.stat.setToolTip(self.stat.text() + "。自动目录、脚注、文本框与修订请在 Word 复核。")
        if self.filter.value() == "pending" and not remaining:
            self.filter.set("all")
        if self.default_focus and remaining:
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
        self.pick.clear()
        self.matches = []
        for w in (*self.shortcuts, self.keep, self.restore, self.resolve, self.pick, self.target):
            w.hide()
        if r is None:
            self.which.setText("没有匹配项")
            self.transition.setText("调整查找范围" if self.plan.rows else "还没有可重排的编号")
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
        a = t.snippet_at
        z = a + len(re.sub(r"\s+", " ", t.old))
        msg = t.context
        self.detail.setText(escape(msg[:a]) + "<b><u>" + escape(msg[a:z]) + "</u></b>" + escape(msg[z:]))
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
        self.pick.addItem("选择实际引用目标…", "")
        self.matches = [i for i in r.options if self.plan.targets[i].token.key == t.key] if r.pending else []
        for key in sorted(r.options, key=lambda x: self.plan.targets[x].token.key != t.key):
            choice = self.plan.targets[key]
            obj = choice.token
            self.pick.addItem(f"{choice.after}   ·   {chapter(obj)}   ·   {obj.context[:36]}", key)
            self.pick.setItemData(self.pick.count() - 1, obj.context, Qt.ItemDataRole.ToolTipRole)
        self.pick.choose(r.target or "")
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
            self.pick.setItemText(0, "更多目标…" if visible else "选择实际引用目标…")

    def _candidate(self, i):
        if i < len(self.matches):
            self.pick.choose(self.matches[i])
            self._picked()

    def _picked(self, *_):
        key = self.pick.currentData()
        self.resolve.setEnabled(bool(key))
        self.target.setVisible(bool(key) and not (self.height() >= 685 and key in self.matches[:2]))
        for i, btn in enumerate(self.shortcuts):
            btn.setChecked(i < len(self.matches) and key == self.matches[i])
        row = self.current()
        if row and row.pending:
            self.transition.setText(
                row.token.label + "   →   " + (self.plan.targets[key].after if key else "待确认")
            )
        if key:
            choice = self.plan.targets[key]
            obj = choice.token
            self.target.setText(f"{obj.label} → {choice.after}    {obj.context[:38]}")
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
        self.steps.append((code, self.answers.get(code)))
        if value:
            self.answers[code] = value
        else:
            self.answers.pop(code, None)
        self.rebuild(select=code)
        if value and r.pending and self.plan.pending:
            self.next_issue()

    def undo_decision(self):
        if not self.steps:
            return
        key, value = self.steps.pop()
        if value:
            self.answers[key] = value
        else:
            self.answers.pop(key, None)
        self.filter.set("all")
        self.query.clear()
        self.rebuild(select=key)

    def next_issue(self):
        row = self.current()
        pending = self.plan.pending
        if not pending:
            return
        key = next(
            (
                x.token.code
                for x in pending
                if not row or (x.token.block, x.token.a) > (row.token.block, row.token.a)
            ),
            pending[0].token.code,
        )
        self.query.clear()
        if self.filter.value() != "all":
            self.filter.set("pending")
        self.refresh(select=key)

    def remove(self):
        self.output = {}
        self.accept()

    def commit(self):
        if not self.submit.isEnabled():
            self.next_issue()
            return
        self.output = deepcopy(self.plan.options)
        self.accept()
