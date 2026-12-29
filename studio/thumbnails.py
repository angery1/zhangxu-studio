"""虚拟化页面导航，仅在可见时依次渲染缩略图。"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from PyQt6.QtCore import QAbstractListModel, QModelIndex, QSize, Qt, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QFontMetrics
from PyQt6.QtWidgets import QWidget, QListView, QStyledItemDelegate, QAbstractItemView, QProgressBar
from .themes import skin, tone
from .visual import (
    A,
    INK,
    SUB,
    TINT,
    ALIGN,
    SP,
    Combo,
    box,
    label,
    button,
    ui_font,
    icon,
    pixmap,
    GREEN,
    line,
)


@dataclass
class PageInfo:
    number: int
    horizontal: bool
    description: str = ""
    changed: int = 0
    review: int = 0

    @property
    def title(self):
        return f"第 {self.number + 1} 页"

    @property
    def orientation(self):
        return "横向" if self.horizontal else "竖向"

    @property
    def detail(self):
        if self.review:
            return f"{self.orientation}   ·   待核对 {self.review}"
        if self.changed:
            return f"{self.orientation}   ·   {self.changed} 处调整"
        return self.orientation


class Pages(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.items = []
        self.lookup = {}

    def assign(self, items):
        self.beginResetModel()
        self.items = items
        self.lookup = {item.number: k for k, item in enumerate(items)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role):
        if not index.isValid() or index.row() >= len(self.items):
            return None
        info = self.items[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return info
        if role in (
            Qt.ItemDataRole.ToolTipRole,
            Qt.ItemDataRole.AccessibleTextRole,
            Qt.ItemDataRole.DisplayRole,
        ):
            return f"{info.title} · {info.detail}\n{info.description}".strip()
        return None


class PageDelegate(QStyledItemDelegate):
    def __init__(self, host):
        super().__init__(host)
        self.host = host

    def sizeHint(self, option, index):
        return QSize(120, 114)

    def paint(self, p, opt, index):
        from PyQt6.QtWidgets import QStyle

        item = index.data(Qt.ItemDataRole.UserRole)
        if not item or not self.host.paper:
            return
        v = self.host.paper
        n = item.number
        if not 0 <= n < v.num_pages:
            return
        selected = n == self.host.active
        hovering = opt.state & QStyle.StateFlag.State_MouseOver
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(opt.rect).adjusted(1, 2, -2, -2)
        p.setPen(Qt.PenStyle.NoPen)
        if selected or hovering:
            p.setBrush(QColor(tone(TINT if selected else "#EBEEF2", "bg")))
            p.drawRoundedRect(area, 11, 11)
        max_w = min(88, int(area.width() * 0.41))
        factor = min(max_w / v.widths[n], 87 / v.heights[n])
        w, h = round(factor * v.widths[n]), round(factor * v.heights[n])
        page = QRectF(round(area.x() + 10 + (max_w - w) / 2), round(area.center().y() - h / 2), w, h)
        for radius, alpha in ((3, 6), (1, 14)):
            p.setBrush(QColor(42, 47, 57, alpha))
            p.drawRoundedRect(page.adjusted(-radius, 1 - radius, radius, 1 + radius), 2, 2)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(page, 1, 1)
        im = self.host.thumbnail(n)
        if im is not None and not im.isNull():
            p.drawImage(page, im)
        else:
            p.setBrush(QColor("#EEF0F3"))
            for i in range(4):
                p.drawRoundedRect(
                    QRectF(
                        page.x() + w * 0.16,
                        page.top() + h * (0.21 + 0.1 * i),
                        w * (0.48 if i == 3 else 0.66),
                        2,
                    ),
                    1,
                    1,
                )
        if selected:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(tone(A)), 1.7))
            p.drawRoundedRect(page.adjusted(-2, -2, 2, 2), 3, 3)
        x = area.x() + max_w + 22
        width = max(12, int(area.right() - x - 8))

        def line(y, text, size, color, weight=400):
            font = ui_font(size, weight)
            p.setFont(font)
            p.setPen(QColor(tone(color)))
            text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, width)
            p.drawText(QRectF(x, area.y() + y, width, 23), ALIGN.AlignLeft | ALIGN.AlignVCenter, text)

        line(21, item.title, 14, A if selected else INK, 600)
        if self.host.can_review and n in self.host.confirmed:
            p.drawPixmap(int(area.right() - 25), int(area.y() + 24), pixmap("check", GREEN, 17))
        line(45, item.description or item.orientation, 12, INK)
        line(66, item.detail if item.description else "", 11, "#AD5E14" if item.review else SUB)
        p.restore()


class PageBrowser(QWidget):
    requested = pyqtSignal(int)
    generate = pyqtSignal()
    notify = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.paper = None
        self.path = None
        self.review_path = None
        self.confirmed = set()
        self.can_review = False
        self.parked = False
        self.active = -1
        self.info = []
        self.stamp = None
        self.cache = OrderedDict()
        self.pending = OrderedDict()
        self.worker = QTimer(self)
        self.worker.setInterval(16)
        self.worker.timeout.connect(self._render)
        layout = box(self, True, gap=5)
        header = box(margin=(5, 0, 5, 2), gap=6)
        self.summary = label("页面", "captionDark")
        self.summary.setSizePolicy(SP.Ignored, SP.Preferred)
        self.filter = Combo(
            {
                "all": "全部页面",
                "pending": "未确认",
                "wide": "仅横向页",
                "change": "有调整",
                "review": "有提示",
            }
        )
        self.filter.setObjectName("bare")
        self.filter.setAccessibleName("按方向或改动筛选页面")
        self.filter.setSizePolicy(SP.Fixed, SP.Fixed)
        self.filter.setFixedWidth(94)
        self.filter.currentIndexChanged.connect(self._filter)
        self.filter.activated.connect(self._visit_filtered)
        header.addWidget(self.summary, 1)
        header.addWidget(self.filter)
        layout.addLayout(header)
        self.model = Pages(self)
        self.view = QListView()
        self.view.setAccessibleName("页面缩略图")
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setModel(self.model)
        self.view.setItemDelegate(PageDelegate(self))
        self.view.selectionModel().currentChanged.connect(self._chosen)
        self.view.clicked.connect(self._reopen)
        layout.addWidget(self.view, 1)
        self.empty = label("", "caption")
        self.empty.setAlignment(ALIGN.AlignCenter)
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty, 1)
        self.generate_button = button("生成分页", "refresh", "用本机生成预览  F5", "flat")
        self.generate_button.clicked.connect(self.generate)
        layout.addWidget(self.generate_button)
        self.check_panel = QWidget()
        foot = box(self.check_panel, True, (6, 0, 10, 0), 7)
        foot.addWidget(line())
        title = box(gap=5)
        self.check_text = label("逐页确认", "captionDark")
        title.addWidget(self.check_text)
        title.addStretch()
        self.check_count = label("", "small")
        title.addWidget(self.check_count)
        foot.addLayout(title)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        foot.addWidget(self.progress)
        actions = box(gap=4)
        self.check = button(
            " 确认并继续", "check", "标记当前排版页并跳到下一张未确认页  Ctrl+Enter", "flat", 15, A
        )
        skin(
            self.check,
            "QPushButton{background:#E2EEFF; color:#045FCA; font-weight:550; padding:0px 3px;} QPushButton:hover{background:#DAE8FA;} QPushButton:disabled{color:#818C9D;background:#F0F2F6;}",
        )
        self.check.setSizePolicy(SP.Ignored, SP.Fixed)
        self.check.clicked.connect(self.toggle_check)
        actions.addWidget(self.check, 1)
        self.advance = button("", "right", "跳过本页，前往下一张未确认的页面", size=16, width=28)
        self.advance.clicked.connect(self.next_unchecked)
        actions.addWidget(self.advance)
        foot.addLayout(actions)
        self.check_panel.setToolTip(
            "当前排版稿的人工确认进度，仅保留在本次会话。刷新分页或更换排版版本会重置。"
        )
        layout.addWidget(self.check_panel)
        self.wait_text = label("", "small")
        self.wait_text.setWordWrap(True)
        self.wait_text.setSizePolicy(SP.Ignored, SP.Preferred)
        layout.addWidget(self.wait_text)
        self._filter()

    def _visit_filtered(self, *_):
        # 只对用户主动筛选执行跳转。刷新模型或逐段预览期间不能抢走当前视图。
        if self.parked or self.active in self.model.lookup or not self.model.items:
            return
        rows = self.model.items
        target = next((it for it in rows if it.number > self.active), rows[0])
        self.requested.emit(target.number)

    def _chosen(self, index, _):
        if index.isValid():
            self.requested.emit(self.model.items[index.row()].number)

    def _reopen(self, index):
        # 在逐段视图中重新点击已选页，Qt 不会发出 currentChanged。
        if self.parked and index.isValid():
            self._chosen(index, None)

    def _check_progress(self):
        self.check_panel.setVisible(self.can_review)
        self.wait_text.setVisible(bool(self.info) and not self.can_review)
        self.wait_text.setText("切到最新排版稿即可逐页确认。" if not self.can_review else "")
        for key in ("change", "pending"):
            self.filter.model().item(self.filter.findData(key)).setEnabled(self.can_review)
        if not self.can_review:
            return
        n = len(self.info)
        count = len(self.confirmed)
        self.progress.setRange(0, max(1, n))
        self.progress.setValue(count)
        self.check_count.setText(f"{count} / {n} 页")
        self.check_text.setText("已全部确认" if count == n else "逐页确认")
        viewed = self.active in self.confirmed
        self.check.setText(" 取消本页确认" if viewed else " 确认并继续")
        self.check.setIcon(icon("undo" if viewed else "check", A, 15))
        hint = "撤销当前页的确认标记" if viewed else "标记当前排版页并跳到下一张未确认页  Ctrl+Enter"
        self.check.setToolTip(hint)
        self.check.setAccessibleName(hint)
        self.check.setEnabled(self.active in self.model.lookup)
        self.advance.setEnabled(
            any(it.number != self.active and it.number not in self.confirmed for it in self.model.items)
        )

    def toggle_check(self):
        if not self.can_review or self.active not in self.model.lookup:
            return
        if self.active in self.confirmed:
            self.confirmed.remove(self.active)
            self.view.viewport().update()
            self._check_progress()
        else:
            self.confirm()

    def confirm(self):
        if not self.can_review or not self.isVisible():
            return
        if self.active not in self.model.lookup:
            self.next_unchecked()
            return
        self.confirmed.add(self.active)
        if self.filter.currentData() == "pending":
            self._filter()
        else:
            self.view.viewport().update()
            self._check_progress()
        if len(self.confirmed) == len(self.info):
            self.notify.emit(f"已逐页确认当前排版稿，共 {len(self.info)} 页。")
        else:
            self.next_unchecked()

    def next_unchecked(self):
        if not self.can_review:
            return
        candidates = [
            x.number for x in self.model.items if x.number not in self.confirmed and x.number != self.active
        ]
        if candidates:
            self.requested.emit(next((n for n in candidates if n > self.active), candidates[0]))
        elif self.filter.currentData() != "all" and self.active in self.confirmed:
            self.notify.emit("已确认当前筛选内的页面。可切到「未确认」继续。")

    def _filter(self, *_):
        key = self.filter.currentData()
        if key in {"pending", "change"} and not self.can_review:
            self.filter.blockSignals(True)
            self.filter.setCurrentIndex(0)
            self.filter.blockSignals(False)
            key = "all"
        rows = [
            x
            for x in self.info
            if key == "all"
            or (key == "wide" and x.horizontal)
            or (key == "pending" and x.number not in self.confirmed)
            or (key == "change" and x.changed)
            or (key == "review" and x.review)
        ]
        self.model.assign(rows)
        if self.paper:
            self.summary.setText(self._version + f"  ·  {len(rows)} 页")
        self.view.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText(
            "生成分页后，可在这里浏览文稿。" if not self.info else "没有符合条件的页面\n请选择其他筛选方式。"
        )
        if key == "pending" and not rows:
            self.empty.setText("所有页面已确认。\n切换到「全部页面」可重新检查。")
        self.generate_button.setVisible(not self.info)
        self.filter.setEnabled(bool(self.info))
        self._select()

    def _select(self):
        sel = self.view.selectionModel()
        sel.blockSignals(True)
        row = self.model.lookup.get(self.active)
        idx = self.model.index(row) if row is not None else QModelIndex()
        self.view.setCurrentIndex(idx)
        if idx.isValid() and self.isVisible():
            self.view.scrollTo(idx)
        sel.blockSignals(False)
        self.view.viewport().update()
        self._check_progress()

    def reset(self):
        self.worker.stop()
        self.pending.clear()
        self.cache.clear()
        self.paper = self.stamp = self.path = self.review_path = None
        self.confirmed.clear()
        self.can_review = False
        self.info = []
        self.active = -1
        self.summary.setText("页面")
        self.filter.setCurrentIndex(0)
        self._filter()

    def observe_proof(self, path):
        # 换版时即使正在查看大纲或原稿，也必须清空上一版的人工确认记录。
        if self.review_path != path:
            self.confirmed.clear()
            self.review_path = path
            self.stamp = None

    def update_paper(self, view, after, fresh):
        if not view or not view.doc:
            if self.paper:
                self.reset()
            return
        position = view.current_page()
        stamp = (view.path, after, fresh, self.parked, view.index_timer.isActive(), id(view.anchor.blocks))
        if self.path != view.path:
            self.worker.stop()
            self.cache.clear()
            self.pending.clear()
        self.can_review = bool(after and fresh and not self.parked)
        if self.can_review:
            self.observe_proof(view.path)
        self.paper, self.path = view, view.path
        if self.stamp != stamp:
            self.stamp = stamp
            self.active = position
            self._version = ("排版后" if fresh else "上次") if after else "原稿"
            info = []
            heading = ""
            for i in range(view.num_pages):
                hits = view.anchor.pages.get(i, {})
                blocks = [view.anchor.blocks[idx] for idx in sorted(hits)]
                headings = [b.display for b in blocks if b.heading]
                if headings:
                    heading = headings[0]
                name = heading
                if any(b.role == "toc" for b in blocks):
                    name = "目录"
                if not headings and (
                    cap := next((b.display for b in blocks if b.role in ("figcap", "tabcap")), None)
                ):
                    name = cap
                info.append(
                    PageInfo(
                        i,
                        view.widths[i] > view.heights[i],
                        name,
                        sum(bool(b.modified) for b in blocks) if fresh and after else 0,
                        sum(bool(b.review) for b in blocks),
                    )
                )
                if headings:
                    heading = headings[-1]
            self.info = info
            self._filter()
        elif self.active != position:
            self.active = position
            self._select()

    def thumbnail(self, n):
        if n in self.cache:
            self.cache.move_to_end(n)
            return self.cache[n]
        self.pending[n] = None
        if not self.worker.isActive():
            self.worker.start()
        return None

    def _render(self):
        if not self.isVisible() or not self.paper or not self.paper.doc or self.paper.path != self.path:
            self.worker.stop()
            self.pending.clear()
            return
        while self.pending:
            n, _ = self.pending.popitem(last=False)
            row = self.model.lookup.get(n)
            if row is None:
                continue
            r = self.view.visualRect(self.model.index(row))
            if not r.intersects(self.view.viewport().rect()):
                continue
            w, h = self.paper.widths[n], self.paper.heights[n]
            ratio = 212 / max(w, h)
            self.cache[n] = self.paper.doc.render(
                n, QSize(max(1, round(w * ratio)), max(1, round(h * ratio)))
            )
            while len(self.cache) > 18:
                self.cache.popitem(last=False)
            self.view.viewport().update(r)
            break
        if not self.pending:
            self.worker.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._select()
