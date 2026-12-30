"""始终叠在实际控件上的操作引导。引导不打开文件、不替换方案、不触发导出。"""

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QPainterPath, QPen, QColor
from PyQt6.QtWidgets import QApplication, QWidget, QFrame, QPushButton
from .themes import skin
from .visual import set_glyph
from .visual import A, ALIGN, SP, box, glyph, label, button, setname, motion_allowed, animation

STEPS = (
    (
        "打开一份文稿",
        "folder",
        "拖入 DOCX，先检查标题、题注与每张图片的用途。点「打开文档」旁的箭头，从「示例与练习」里选「识别练习」。",
        "Ctrl + O",
    ),
    (
        "查看方案再应用",
        "library",
        "在「方案库」选择「工程图表与公式」，即可规范表2-1 这类题注和独立公式。用「自定义风格」可保存单段格式，换文稿继续用。",
        "Ctrl + T",
    ),
    (
        "找准要改的段落",
        "tree",
        "在大纲展开多级标题，单击标题让两页一起定位。想找一段正文，切到「全文」搜索。双击条目可以查看识别依据。",
        "Ctrl + F",
    ),
    (
        "改一段，还是改一类",
        "tune",
        "单击文字，到「样式」选「仅此段」或「同类段落」。「图表公式」中，公式字号与最小行距可以下拉选择或直接输入。按 Ctrl+Z 撤销。",
        "Ctrl + Z",
    ),
    (
        "图表改号，引用一起改",
        "numbers",
        "从「示例与练习」打开「编号练习」，按章重排图、表与公式。两章都有「表1」时，先读手打引用的原句，指定对应的表题，再应用。",
        "Ctrl + 6  重排编号",
    ),
    (
        "看清每一处变化",
        "compare",
        "在「对照」里点击目录或引用跳页，按 Alt+← 返回。打开「标记改动」，悬停查看修改项。按 Ctrl+4 对照公式，Ctrl+5 对照图表。",
        "F5  刷新分页",
    ),
    (
        "核对一句里的多个编号",
        "compare",
        "在「工具与设置」里选「逐项校对改动」，按原稿和排版稿上下对照。蓝框标出原文，绿框标出改后位置。按 Ctrl+Enter 确认并看下一处。",
        "Ctrl + 7  逐项校对",
    ),
    (
        "逐页检查，再定稿",
        "alert",
        "「页面」可筛选横向页，按 Ctrl+Enter 确认并继续。「核对」列出疑似标题跳级等问题。按 F7 查看段尾孤字，可选中几段单独试排。",
        "Ctrl + 3  页面     F6  下一项",
    ),
    (
        "选择工作台外观",
        "palette",
        "试试浅色和深色工作台，或减少切换动画。按 Esc 恢复原来外观。文档中的字体、颜色和段落仍按排版方案导出。",
        "Ctrl + Shift + T  工作台外观",
    ),
    (
        "导出可编辑的副本",
        "export",
        "「导出副本」保存新的 DOCX，右侧箭头可选 PDF 或排版清单。启用引用页码同步后，软件只写入能由 Word 核对的数字页码。",
        "Ctrl + S",
    ),
)


class Tour(QWidget):
    """焦点框跟随窗口缩放，使用一块原生画布，关闭后没有轮询。"""

    guide = pyqtSignal()
    done = pyqtSignal()

    def __init__(self, studio):
        super().__init__(studio.centralWidget())
        self.host = studio
        self.step = -1
        self.focus_rect = QRectF()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("章序 Studio 操作教程")
        self.card = setname(QFrame(self), "tourCard")
        skin(
            self.card,
            "QFrame#tourCard {background:white;border:1px solid #DDE2E8;border-radius:16px;}"
            "QLabel#tourTitle {font-size:19px;font-weight:700;color:#191A1D;}"
            "QLabel#tourBody {font-size:14px;color:#424650;}",
        )
        layout = box(self.card, True, (19, 14, 18, 16), gap=10)
        row = box(gap=7)
        self.caption = label("操作教程", "accent")
        self.number = label("", "caption")
        row.addWidget(self.caption)
        row.addWidget(self.number)
        row.addStretch()
        self.quit_button = button("", "close", "退出教程  Esc", width=28)
        self.quit_button.clicked.connect(self.stop)
        row.addWidget(self.quit_button)
        layout.addLayout(row)
        self.stripes = []
        track = box(gap=4)
        for index in range(len(STEPS)):
            strip = QFrame()
            strip.setFixedHeight(3)
            self.stripes.append(strip)
            track.addWidget(strip, 1)
        layout.addLayout(track)
        row = box(gap=8)
        self.symbol = glyph("folder", A, 21)
        self.title = label("", "tourTitle")
        row.addWidget(self.symbol)
        row.addWidget(self.title, 1)
        layout.addLayout(row)
        self.body = label("", "tourBody")
        self.body.setWordWrap(True)
        self.body.setSizePolicy(SP.Ignored, SP.Preferred)
        layout.addWidget(self.body)
        self.key = label("", "dimPill")
        layout.addWidget(self.key, 0, ALIGN.AlignLeft)
        layout.addSpacing(4)
        row = box(gap=7)
        self.manual = button("查看手册", kind="link")
        self.manual.clicked.connect(self._manual)
        self.back = button("上一步", kind="flat")
        self.back.clicked.connect(lambda: self.go(self.step - 1))
        self.forward = button("下一步", kind="primary")
        self.forward.clicked.connect(lambda: self.go(self.step + 1))
        row.addWidget(self.manual)
        row.addStretch()
        row.addWidget(self.back)
        row.addWidget(self.forward)
        layout.addLayout(row)
        self._motion = animation(self, 190, self._draw_focus)
        self._card_motion = animation(self, 165, self.card.move)
        self.hide()

    def _manual(self):
        self.stop()
        self.guide.emit()

    def start(self):
        if self.isVisible():
            return
        self.host.toast.hide()
        self._previous = QApplication.focusWidget()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.host.setAcceptDrops(False)
        QApplication.instance().installEventFilter(self)
        self.go(0)
        self.forward.setFocus()

    def stop(self):
        if self.isHidden():
            return
        self._motion.stop()
        self._card_motion.stop()
        self.hide()
        self.step = -1
        self.host.setAcceptDrops(True)
        QApplication.instance().removeEventFilter(self)
        self.done.emit()
        try:
            if self._previous and self._previous.isVisible():
                self._previous.setFocus()
        except RuntimeError:
            pass
        self._previous = None

    def eventFilter(self, watched, event):
        if self.isHidden():
            return False
        if event.type() == QEvent.Type.Resize and watched is self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
            QTimer.singleShot(0, self.reposition)
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Escape,):
                self.stop()
            elif key == Qt.Key.Key_F1:
                self._manual()
            elif key in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
                self.go(self.step - 1)
            elif key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                current = QApplication.focusWidget()
                if (
                    key != Qt.Key.Key_Right
                    and isinstance(current, QPushButton)
                    and self.card.isAncestorOf(current)
                ):
                    current.click()
                else:
                    self.go(self.step + 1)
            elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                focus = [b for b in (self.quit_button, self.manual, self.back, self.forward) if b.isEnabled()]
                current = QApplication.focusWidget()
                idx = focus.index(current) if current in focus else -1
                backwards = key == Qt.Key.Key_Backtab or bool(
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                )
                focus[(idx + (-1 if backwards else 1)) % len(focus)].setFocus()
            return True
        return False

    def go(self, index):
        if index >= len(STEPS):
            self.stop()
            return
        index = max(index, 0)
        first = self.step < 0
        self.step = index
        title, icon, text, tip = STEPS[index]
        if index == 0 and (not self.host.source or not self.host.source.demo):
            text = "使用「打开文档」或拖入 DOCX。工作台会创建临时副本。此引导只介绍界面，不改变你当前的文稿或排版。"

        set_glyph(self.symbol, icon, A, 21)
        self.title.setText(title)
        self.number.setText(f"{index + 1} / {len(STEPS)}")
        self.body.setText(text)
        self.key.setText(tip)
        self.forward.setText("开始使用" if index == len(STEPS) - 1 else "下一步")
        self.back.setEnabled(index > 0)
        for n, stripe in enumerate(self.stripes):
            skin(stripe, f"background:{A if n <= index else '#EAEDF1'};border-radius:1px;")
        self.reposition(not first)

    def _target(self):
        w = self.host
        i = w.inspector
        groups = (
            (w.open, w.open_arrow),
            (i.library, i.schemes, i.styles_button),
            (w.nav.segment, w.nav.search),
            (i.tabs,),
            (w.numbers_btn,),
            (w.stage.segment,),
            (w.compare_btn,),
            (w.nav.segment.buttons["pages"], w.nav.segment.buttons["review"]),
            (w.appearance_btn,),
            (w.export, w.export_arrow),
        )
        active = groups[self.step]
        if not active[0].isVisible():
            active = (w.stage.left if self.step in (2, 7) else w.stage.right,)
        r = QRect()
        for control in active:
            if control.isVisible():
                r = r.united(QRect(self.mapFromGlobal(control.mapToGlobal(QPoint())), control.size()))
        if r.isEmpty():
            r = QRect(self.mapFromGlobal(w.help.mapToGlobal(QPoint())), w.help.size())
        return QRectF(r.adjusted(-6, -5, 6, 5).intersected(self.rect().adjusted(3, 3, -3, -3)))

    def _draw_focus(self, rect):
        self.focus_rect = rect
        self.update()

    def reposition(self, animate=False):
        if self.isHidden() or self.step < 0:
            return
        target = self._target()
        self._motion.stop()
        self._card_motion.stop()
        w = min(371, self.width() - 32)
        self.card.setFixedWidth(w)
        layout = self.card.layout()
        layout.invalidate()
        layout.activate()
        h = max(252, layout.totalHeightForWidth(w) + 3, layout.sizeHint().height())
        self.card.setFixedHeight(h)
        x = int(max(16, min(self.width() - w - 16, target.center().x() - w / 2)))
        if target.bottom() + h + 32 <= self.height():
            y = round(target.bottom() + 15)
            offset = 8
        else:
            y = max(14, round(target.top() - h - 15))
            offset = -8
        if QRectF(x, y, w, h).intersects(target):
            # 矮窗口时把教程放在控件侧面，优先给当前操作留出完整空间。
            if target.left() >= w + 30:
                x = round(target.left()) - w - 14
            elif target.right() + w + 30 <= self.width():
                x = round(target.right()) + 14
            y = round(max(14, min(self.height() - h - 14, target.center().y() - h / 2)))
        point = QPoint(x, y)
        if motion_allowed() and animate and not self.focus_rect.isEmpty():
            self._motion.setStartValue(self.focus_rect)
            self._motion.setEndValue(target)
            self._motion.start()
            self._card_motion.setStartValue(point + QPoint(0, offset))
            self._card_motion.setEndValue(point)
            self._card_motion.start()
        else:
            self._draw_focus(target)
            self.card.move(point)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        panel = QPainterPath()
        panel.addRect(QRectF(self.rect()))
        spot = QPainterPath()
        spot.addRoundedRect(self.focus_rect, 10, 10)
        p.fillPath(panel.subtracted(spot), QColor(20, 25, 32, 117))
        p.setPen(QPen(QColor(154, 203, 255), 2))
        p.drawPath(spot)
        p.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.card.geometry())
        for extra, alpha in [(12, 6), (6, 10), (2, 21)]:
            p.setBrush(QColor(13, 18, 39, alpha))
            p.drawRoundedRect(rect.adjusted(-extra, 4 - extra, extra, 5 + extra), 17, 17)
