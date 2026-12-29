"""只改变工作台配色，预览时不重算文档或触发分页。"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut
from PyQt6.QtWidgets import QAbstractButton, QApplication, QButtonGroup, QDialog, QGridLayout
from .themes import THEMES, apply_theme, current, mix, valid_theme
from .visual import A, SP, Switch, box, button, glyph, label, line, ui_font


class Swatch(QAbstractButton):
    """无位图资源的原生主题缩略图，按实际界面颜色绘制。"""

    def __init__(self, key, idx):
        super().__init__()
        self.key = key
        self.index = idx
        self.setMinimumSize(159, 119)
        self.setSizePolicy(SP.Expanding, SP.Expanding)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{THEMES[key].name}  {THEMES[key].detail}")
        self.setToolTip(f"按 {idx} 预览{THEMES[key].name}")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event):
        t = THEMES[self.key]
        host = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        stroke = (
            host.accent
            if self.isChecked()
            else host.muted
            if self.underMouse() or self.hasFocus()
            else host.line
        )

        def rect(x, y, b, d, c, r=2):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c))
            p.drawRoundedRect(QRectF(x, y, b, d), r, r)

        def text(x, y, s, px=12, bold=False, c=host.ink):
            p.setPen(QColor(c))
            p.setFont(ui_font(px, 600 if bold else 400))
            p.drawText(QRectF(x, y, 110, 22), Qt.AlignmentFlag.AlignVCenter, s)

        p.setBrush(QColor(mix(host.paper, host.tint, 32) if self.isChecked() else host.paper))
        p.setPen(QPen(QColor(stroke), 2 if self.isChecked() else 1))
        p.drawRoundedRect(QRectF(2, 2, w - 4, h - 4), 13, 13)
        p.save()
        p.translate(12, 12)
        p.scale((w - 24) / 168, (h - 54) / 88)
        rect(0, 0, 168, 88, t.line, 7)
        rect(1, 1, 166, 86, t.paper, 6)
        rect(1, 15, 166, 72, t.aside, 5)
        rect(42, 15, 92, 72, t.canvas, 0)
        rect(6, 6, 5, 5, t.action)
        rect(14, 7, 20, 3, t.muted)
        rect(140, 4, 22, 9, t.action, 3)
        rect(5, 31, 33, 9, t.tint, 3)
        for i, n in enumerate([17, 20, 15, 22, 13]):
            y = 23 + 11 * i
            rect(8, y, 3, 3, t.accent if i == 1 else t.quiet, 1)
            rect(14, y, n, 3, t.accent if i == 1 else t.muted, 1)
        for x in (50, 90):
            rect(x, 23, 36, 56, "#FFFFFF", 1.6)
            rect(x + 5, 30, 15 if x == 50 else 18, 2.7, "#75777C" if x == 50 else "#323D48", 0.9)
            if x == 90:
                rect(x + 3, 44, 30, 7, "#DFEDFF", 1)
            for i, n in enumerate([22, 26, 20, 26, 19, 26, 17]):
                rect(
                    x + 5,
                    37 + i * 5,
                    n if i != 2 or x == 50 else 26,
                    1.7,
                    "#B8BEC5" if x == 50 or i != 2 else "#306597",
                    0.8,
                )
        for i in range(3):
            rect(139, 23 + i * 18, 14, 2.5, t.muted, 1)
            rect(139, 28 + i * 18, 23, 8, t.tint if i == 0 else t.control, 2)
        p.restore()
        text(15, h - 36, t.name, 14, True)
        text(51, h - 35, t.detail, 12, False, host.muted)
        rect(w - 31, h - 31, 14, 14, t.action, 7)
        if self.isChecked():
            p.setPen(QPen(QColor("white"), 1.4))
            p.drawLine(w - 27, h - 24, w - 25, h - 22)
            p.drawLine(w - 25, h - 22, w - 21, h - 26)
        p.end()


class Appearance(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("工作台外观")
        self.original = valid_theme(parent.cfg.theme)
        self.key = self.original
        self.resize(696, 501)
        self.setMinimumSize(571, 445)
        root = box(self, True, margin=(24, 21, 24, 18), gap=15)
        heading = box(gap=12)
        heading.addWidget(glyph("palette", A, 27))
        txt = box(vertical=True, gap=3)
        txt.addWidget(label("工作台外观", "title"))
        txt.addWidget(label("只改变软件界面。文稿配色、页面预览和导出文件保持原样。", "caption"))
        heading.addLayout(txt, 1)
        root.addLayout(heading)
        layout = QGridLayout()
        layout.setSpacing(10)
        self.cards = {}
        self.group = QButtonGroup(self)
        for i, key in enumerate(THEMES):
            card = Swatch(key, i + 1)
            self.group.addButton(card, i)
            self.cards[key] = card
            card.setChecked(key == self.key)
            card.clicked.connect(lambda check=False, k=key: self.preview(k))
            QShortcut(QKeySequence(str(i + 1)), self, activated=card.click)
            layout.addWidget(card, i // 3, i % 3)
        root.addLayout(layout, 1)
        options = box(gap=7)
        options.addWidget(label("按 1 – 6 快速试色，Esc 恢复打开前的外观。", "small"))
        options.addStretch()
        options.addWidget(label("减少动态效果", "captionDark"))
        self.motion = Switch("减少动态效果", parent.cfg.reduce_motion)
        options.addWidget(self.motion)
        root.addLayout(options)
        root.addWidget(line())
        actions = box(gap=8)
        self.status = label("", "accent")
        actions.addWidget(self.status)
        actions.addStretch()
        cancel = button("取消", kind="flat")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.submit = button("保存外观", kind="primary")
        self.submit.setDefault(True)
        self.submit.clicked.connect(self.accept)
        actions.addWidget(self.submit)
        root.addLayout(actions)
        self.preview(self.key)

    def preview(self, key):
        self.key = valid_theme(key)
        self.cards[self.key].setChecked(True)
        apply_theme(QApplication.instance(), self.key)
        self.status.setText(
            ("当前外观" if self.key == self.original else "正在预览") + "   ·   " + THEMES[self.key].name
        )
        self.update()

    def done(self, code):
        if code != QDialog.DialogCode.Accepted:
            apply_theme(QApplication.instance(), self.original)
        super().done(code)
