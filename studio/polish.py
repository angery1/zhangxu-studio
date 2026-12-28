"""按实际 PDF 行尾提出可撤销的局部字距调整。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QSize, QRect
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QStyledItemDelegate, QStyle, QCheckBox, QFrame
from .visual import box, label, line, button, glyph, Combo, A, ALIGN, SP, SUB, INK, ORANGE
from .navigation import draw_text, fill_round


class EndingRow(QStyledItemDelegate):
    def paint(self, p, opt, index):
        page, ending, tail = index.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect.adjusted(1, 2, -1, -2)
        active = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        if active or hover:
            fill_round(p, r, "#EAF3FF" if active else "#F5F7F9", 9)
        x = r.left() + 10
        y = r.center().y()
        checked = bool(index.data(Qt.ItemDataRole.CheckStateRole))
        fill_round(p, QRect(x, y - 8, 16, 16), A if checked else "#BCC3CF", 4)
        if checked:
            from .visual import pixmap

            p.drawPixmap(x + 1, y - 7, pixmap("check", "#FFFFFF", 14))
        else:
            fill_round(p, QRect(x + 1, y - 7, 14, 14), "#FFFFFF", 3)
        draw_text(p, QRect(x + 31, y - 16, 84, 32), f"第 {page + 1} 页", 13, SUB, 500)
        draw_text(p, QRect(x + 109, y - 17, r.width() - 197, 34), tail, 14, INK)
        fill_round(p, QRect(r.right() - 67, y - 13, 56, 26), "#FFF1D9", 6)
        draw_text(p, QRect(r.right() - 67, y - 13, 56, 26), ending, 14, ORANGE, 550, ALIGN.AlignHCenter)
        p.restore()

    def editorEvent(self, event, model, opt, index):
        # 整行可点击。键盘 Space 仍使用列表原生的复选行为。
        if event.type() == event.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            checked = bool(index.data(Qt.ItemDataRole.CheckStateRole))
            return model.setData(
                index,
                Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked,
                Qt.ItemDataRole.CheckStateRole,
            )
        if event.type() in (event.Type.MouseButtonPress, event.Type.MouseButtonDblClick):
            return False
        return super().editorEvent(event, model, opt, index)


class EndingDialog(QDialog):
    def __init__(self, parent, blocks, endings):
        super().__init__(parent)
        self.setWindowTitle("段尾孤字检查")
        self.setMinimumSize(525, 390)
        self.resize(min(676, parent.width() - 38), min(535, parent.height() - 40))
        self.ids = sorted(endings, key=lambda idx: (endings[idx], idx))
        self.jump = None
        layout = box(self, True, (22, 19, 22, 17), gap=13)
        head = box(gap=9)
        head.addWidget(glyph("text", A, 21))
        head.addWidget(label("段尾孤字", "count"))
        head.addStretch()
        head.addWidget(label(f"当前排版稿  ·  {len(self.ids)} 段", "dimPill"))
        layout.addLayout(head)
        note = label(
            "这些正文段落的最后一行只剩一个汉字和标点。选择需要收紧字距的段落，试排后查看新分页。", "caption"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        toolbar = box(gap=8)
        self.all = QCheckBox("全选")
        self.all.setChecked(True)
        self.all.clicked.connect(self.toggle_all)
        toolbar.addWidget(self.all)
        toolbar.addStretch()
        toolbar.addWidget(label("字距收紧", "caption"))
        self.amount = Combo({x: f"{x:g} 磅" for x in (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5)})
        self.amount.setAccessibleName("收紧普通文字的字距")
        self.amount.setSizePolicy(SP.Fixed, SP.Fixed)
        self.amount.setFixedWidth(98)
        self.amount.choose(0.2)
        toolbar.addWidget(self.amount)
        layout.addLayout(toolbar)
        self.rows = QListWidget()
        self.rows.setAccessibleName("候选段落，点击或按空格切换勾选")
        self.rows.setFrameShape(QFrame.Shape.NoFrame)
        self.rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.rows.setMouseTracking(True)
        self.rows.setItemDelegate(EndingRow(self.rows))
        self.rows.setUniformItemSizes(True)
        for idx in self.ids:
            b = blocks[idx]
            page = endings[idx]
            text = " ".join(b.text.split())
            n = 3 if text.endswith(("’", "”")) else 2
            item = QListWidgetItem(f"第 {page + 1} 页   {text[-30:]}")
            item.setSizeHint(QSize(200, 48))
            item.setData(Qt.ItemDataRole.UserRole, (page, text[-n:], "…" + text[-21:-n]))
            item.setToolTip(f"第 {page + 1} 页\n{text[:350]}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.rows.addItem(item)
        self.rows.itemChanged.connect(self.summary)
        self.rows.setCurrentRow(0)
        layout.addWidget(self.rows, 1)
        tip = label("只改所选段落的普通文字，保留字号、行距与域。分页可能改变，按 Ctrl+Z 可整体撤销。", "small")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        layout.addWidget(line())
        foot = box(gap=8)
        self.locate = button(" 定位选中行", "pin", "回到排版稿查看当前行", "link", 15, A)
        self.locate.clicked.connect(self._locate)
        foot.addWidget(self.locate)
        foot.addStretch()
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.apply = button("试排", kind="primary")
        self.apply.setDefault(True)
        self.apply.clicked.connect(self.accept)
        foot.addWidget(self.apply)
        layout.addLayout(foot)
        self.summary()

    def picked(self):
        return [
            idx for row, idx in enumerate(self.ids) if self.rows.item(row).checkState() == Qt.CheckState.Checked
        ]

    def summary(self, *_):
        n = len(self.picked())
        self.all.setChecked(n == len(self.ids))
        self.apply.setEnabled(bool(n))
        self.apply.setText(f"试排 {n} 段")

    def toggle_all(self, on):
        self.rows.blockSignals(True)
        for i in range(self.rows.count()):
            self.rows.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.rows.blockSignals(False)
        self.summary()

    def _locate(self):
        if self.rows.currentRow() >= 0:
            self.jump = self.ids[self.rows.currentRow()]
            self.reject()
