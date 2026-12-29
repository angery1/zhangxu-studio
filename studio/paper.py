"""连续纸张视图。只渲染当前可见页，文字索引按页增量构建。"""

from __future__ import annotations
from bisect import bisect_right
from collections import OrderedDict
from time import perf_counter

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal, QModelIndex
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtPdf import QPdfDocument, QPdfLinkModel
from PyQt6.QtWidgets import QAbstractScrollArea, QFrame

from .themes import skin, tone
from .visual import A, ALIGN, CANVAS, MUTE, ui_font


from .anchors import AnchorMap
from .coordinates import TextCoordinates
from .docxio import digest
from .fragments import equation_crop, object_crop
from .presets import LABELS
from .pagecache import PageImages
from .sheet import paint_fitted_sheet, paint_sheet


class Paper(QAbstractScrollArea):
    scrolled = pyqtSignal(int, float, float)
    zoomed = pyqtSignal(float)
    selected = pyqtSignal(int)
    focused = pyqtSignal()
    doubleClicked = pyqtSignal()
    indexed = pyqtSignal()
    follow = pyqtSignal(int, QPointF)
    back = pyqtSignal()
    forward = pyqtSignal()
    GAP = 16
    PAD = 13

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        skin(self, "QAbstractScrollArea {background:#EBEDF0;} QScrollBar {background:#EBEDF0;}")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.setMinimumWidth(120)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        pal = self.viewport().palette()
        self.viewport()._studio_canvas = True
        pal.setColor(QPalette.ColorRole.Window, QColor(tone(CANVAS, "bg")))
        self.viewport().setPalette(pal)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.doc = None
        self.path = None
        self.current = -1
        self.formatted = False
        self.mark = False
        self.flashes = frozenset()
        self.strength = 0.0
        self.mode = "fit"
        self.zoom = 1.0
        self.slots, self.advances, self.page_scales = [], [], []
        self.widths, self.heights, self.page_tops = [], [], []
        self.num_pages = 0
        self.canvas_width = 0
        self.cache = PageImages(self)
        self.link_model = QPdfLinkModel(self)
        self.links = OrderedDict()
        self.fragments = OrderedDict()
        self.hover_link = None
        self.hover_idx = -1
        self._internal = False
        self._press = None
        self._dragging = False
        self._scroll = QPoint()
        self.anchor = AnchorMap([])
        self._index_page = 0
        self._index_stamp = None
        self.index_paused = False
        self._coordinates = None
        self.index_timer = QTimer(self)
        self.index_timer.setInterval(16)
        self.index_timer.timeout.connect(self._index)
        for bar in (self.verticalScrollBar(), self.horizontalScrollBar()):
            bar.valueChanged.connect(self._scrolled)
            bar.setSingleStep(44)

    def _stop_index(self):
        self.index_timer.stop()
        if self._coordinates is not None:
            self._coordinates.close()
            self._coordinates = None

    def clear(self):
        self._stop_index()
        self.cache.clear()
        self.link_model.setDocument(None)
        self.links.clear()
        self.fragments.clear()
        self._clear_hover()
        self.anchor = AnchorMap([])
        self._index_stamp = None
        self.num_pages = 0
        self.path = None
        self.widths, self.heights, self.page_tops = [], [], []
        self.slots, self.advances, self.page_scales = [], [], []
        if self.doc is not None:
            self.doc.close()
            # Qt PDF 会持有源文件直到析构。最后一次关闭时事件循环可能已经停止。
            # 此函数只在界面线程调用，先同步释放句柄，再清理临时文档。
            sip.delete(self.doc)
            self.doc = None
        self.relayout((0, 0.0, 0.5))

    def bind_blocks(self, blocks):
        if self.anchor.blocks is not blocks:
            self._index_stamp = None
            self.anchor.blocks = blocks

    def completed_index(self):
        # 只交接已经完整建立、未换过识别结果的索引，不在后台另存历史文稿。
        if self._index_stamp and self.doc and self._index_page == self.num_pages:
            return self._index_stamp, self.anchor, self.widths, self.heights

    def load(self, path, blocks, completed=None):
        if path == self.path and self.doc:
            self.bind_blocks(blocks)
            self.viewport().update()
            return
        old = self.position()
        self.clear()
        self.doc = QPdfDocument(self)
        err = self.doc.load(str(path))
        self.num_pages = self.doc.pageCount()
        if err != QPdfDocument.Error.None_ or not self.num_pages:
            self.clear()
            raise ValueError("无法读取分页文件。请刷新预览。")
        self.path = path
        self.link_model.setDocument(self.doc)
        # 相同路径和相同页数都不足以复用坐标。只在本次确认产生了同一组块、
        # PDF 字节逐一相符、旧索引完整时交接坐标，仍正常加载本次的 PDF 和链接。
        try:
            self._index_stamp = digest(path) if self.num_pages >= 8 else None
        except OSError:
            self._index_stamp = None
        if (
            completed
            and self._index_stamp
            and completed[0] == self._index_stamp
            and completed[1].blocks is blocks
            and len(completed) == 4
            and len(completed[1].pages) == len(completed[2]) == len(completed[3]) == self.num_pages
        ):
            self.anchor = completed[1]
            self.widths, self.heights = completed[2:]
            self._index_page = self.num_pages
            self.relayout(old)
            self.indexed.emit()
            return
        sizes = [self.doc.pagePointSize(i) for i in range(self.num_pages)]
        self.widths = [max(1, v.width()) for v in sizes]
        self.heights = [max(1, v.height()) for v in sizes]
        self.anchor = AnchorMap(blocks, self.doc, formatted=self.formatted)
        self._index_page = 0
        self.relayout(old)
        if self.num_pages >= 8:
            self._coordinates = TextCoordinates(self.doc, path, sizes)
        if not self.index_paused:
            self.index_timer.start()
        self._index()

    def pause_index(self, pause):
        self.index_paused = bool(pause)
        if self.index_paused:
            self.index_timer.stop()
        elif self.doc and self._index_page < self.num_pages and not self.index_timer.isActive():
            self.index_timer.start()

    def _index(self):
        if not self.doc or self._index_page >= self.num_pages:
            self._stop_index()
            self.indexed.emit()
            return
        until = perf_counter() + 0.005
        jump = False
        # 为事件循环保留时间，慢页一帧只读一页。两个窗口也能连续交互。
        while self._index_page < self.num_pages:
            page = self._index_page
            self.anchor.index(self._coordinates or self.doc, page)
            self._index_page += 1
            if page in self.visible_pages():
                self.viewport().update()
            if self.current in self.anchor.pages.get(page, {}):
                jump = True
            if perf_counter() >= until or self.index_paused:
                break
        if self._index_page >= self.num_pages:
            self._stop_index()
            self.anchor.finish()
            self.indexed.emit()
        elif jump:
            self.indexed.emit()

    @property
    def scale(self):
        """当前显示页的缩放。命中测试和渲染始终使用各页自己的缩放。"""
        return self.page_scales[self.current_page()] if self.page_scales else 1.0

    def current_page(self):
        i, frac, _ = self.position()
        if self.mode == "fit" and frac >= 0.5:
            return min(i + 1, self.num_pages - 1)
        return i

    def position(self):
        if not self.slots or not self.num_pages:
            return 0, 0.0, 0.5
        y = self.verticalScrollBar().value()
        i = max(0, min(len(self.slots) - 1, bisect_right(self.slots, y + 0.6) - 1))
        frac = (y - self.slots[i]) / self.advances[i]
        hbar = self.horizontalScrollBar()
        return i, max(0.0, min(1.0, frac)), hbar.value() / hbar.maximum() if hbar.maximum() else 0.5

    def set_position(self, page, frac=0.0, x=0.5):
        if not self.slots:
            return
        page = max(0, min(page, self.num_pages - 1))
        self._internal = True
        self.verticalScrollBar().setValue(round(self.slots[page] + frac * self.advances[page]))
        self.horizontalScrollBar().setValue(round(x * self.horizontalScrollBar().maximum()))
        self._internal = False
        self.viewport().update()

    def _scrolled(self):
        self._clear_hover()
        if not self._internal and self.num_pages:
            self.scrolled.emit(*self.position())
        self.viewport().update()

    def relayout(self, pos=None):
        if self._internal:
            return
        self._clear_hover()
        if not self.num_pages:
            self.verticalScrollBar().setRange(0, 0)
            self.horizontalScrollBar().setRange(0, 0)
            self.viewport().update()
            return
        self._internal = True
        pos = pos or self.position()
        w, h = self.viewport().width(), self.viewport().height()
        width, height = max(30, w - 2 * self.PAD), max(30, h - 2 * self.PAD)
        top = 0.0
        self.slots, self.page_tops, self.advances, self.page_scales = [], [], [], []
        self.canvas_width = float(w)
        for pw, ph in zip(self.widths, self.heights):
            if self.mode == "fit":
                scale = min(width / pw, height / ph)
            elif self.mode == "width":
                scale = width / pw
            else:
                scale = 96 / 72 * self.zoom
            # 适合整页时每一张纸独占一个视口，混排稿翻过横页后恢复竖页的高度。
            gap = max(self.PAD, (h - ph * scale) / 2) if self.mode == "fit" else self.PAD
            advance = ph * scale + (2 * gap if self.mode == "fit" else self.GAP)
            self.page_scales.append(scale)
            self.page_tops.append(top + gap)
            self.advances.append(max(1.0, advance))
            self.slots.append(top)
            self.canvas_width = max(self.canvas_width, pw * scale + self.PAD * 2)
            top += advance
        # 尾页为横页时也应能输入它的页码并让它完整停靠。
        total = max(
            self.page_tops[-1] + self.heights[-1] * self.page_scales[-1] + self.PAD, self.slots[-1] + h
        )
        self.verticalScrollBar().setPageStep(max(1, h if self.mode == "fit" else h - 10))
        self.verticalScrollBar().setRange(0, max(0, round(total) - h))
        self.horizontalScrollBar().setRange(0, max(0, round(self.canvas_width) - w))
        self.horizontalScrollBar().setPageStep(w)
        self._internal = False
        self.set_position(*pos)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def current_scale(self):
        return self.scale * 72 / 96

    def visible_pages(self):
        if not self.page_tops:
            return range(0)
        y = self.verticalScrollBar().value()
        first = max(0, bisect_right(self.page_tops, y) - 1)
        last = min(self.num_pages, bisect_right(self.page_tops, y + self.viewport().height() + 6))
        return range(first, last)

    def _rect(self, page):
        scale = self.page_scales[page]
        w, h = self.widths[page] * scale, self.heights[page] * scale
        left = (self.canvas_width - w) / 2
        return QRectF(
            round(left) - self.horizontalScrollBar().value(),
            round(self.page_tops[page]) - self.verticalScrollBar().value(),
            round(w),
            round(h),
        )

    def _image(self, page, size):
        ratio = max(1.15, self.devicePixelRatioF()) * (1.4 if size.width() < 650 else 1)
        ratio = min(ratio, (3_500_000 / max(1, size.width() * size.height())) ** 0.5)
        output = QSize(max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio)))
        key = (page, output.width(), output.height())
        img = self.cache.image(key)
        if img is None:
            self.cache.reserve(key, output.width() * output.height() * 4)
            img = self.doc.render(page, output)
            self.cache.store(key, img)
        return img

    @staticmethod
    def _target(r, bbox, scale):
        return QRectF(
            bbox.x() * scale + r.x(),
            bbox.y() * scale + r.y(),
            bbox.width() * scale,
            bbox.height() * scale,
        )

    def redraw_flash(self):
        """只重绘可见的高亮段和页边标记，包含动画最大扩展与抗锯齿边缘。"""
        for page in self.visible_pages():
            positions = self.anchor.pages.get(page)
            if not positions:
                continue
            r = self._rect(page)
            dirty = QRectF()
            for idx in self.flashes.intersection(positions):
                target = self._target(r, positions[idx], self.page_scales[page])
                dirty = dirty.united(target.adjusted(-7, -6, 7, 8))
            if not dirty.isEmpty():
                dirty.setLeft(min(dirty.left(), r.left() + 3))
                self.viewport().update(dirty.toAlignedRect())

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor(tone(CANVAS, "bg")))
        if not self.num_pages:
            p.setFont(ui_font(13))
            p.setPen(QColor(tone(MUTE)))
            p.drawText(self.viewport().rect(), ALIGN.AlignCenter, "暂未生成页面")
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        for page in self.visible_pages():
            r = self._rect(page)
            if not r.intersects(QRectF(self.viewport().rect())):
                continue
            p.setPen(Qt.PenStyle.NoPen)
            if r.adjusted(2, 2, -2, -2).contains(QRectF(event.rect())):
                p.fillRect(r, QColor("white"))
            elif self.mode == "fit" and QRectF(self.viewport().rect()).contains(r):
                paint_fitted_sheet(p, r)
            else:
                paint_sheet(p, r)
            img = self._image(page, r.size())
            if not img.isNull():
                p.drawImage(r, img)
            else:
                p.setPen(QColor(tone(MUTE)))
                p.drawText(r, ALIGN.AlignCenter, "此页无法渲染")
            p.setPen(Qt.PenStyle.NoPen)
            scale = self.page_scales[page]
            if self.hover_link and self.hover_link[0] == page:
                rect = self.hover_link[1]
                target = QRectF(r.topLeft() + rect.topLeft() * scale, rect.size() * scale)
                tint = QColor(tone(A))
                tint.setAlpha(32)
                p.setBrush(tint)
                p.drawRoundedRect(target.adjusted(-1, -1, 1, 1), 3, 3)
                p.fillRect(QRectF(target.left(), target.bottom(), target.width(), 1.0), QColor(tone(A)))
            for idx, bbox in self.anchor.pages.get(page, {}).items():
                is_sel = idx == self.current
                flash = self.strength if idx in self.flashes else 0.0
                if not is_sel and not flash and not (self.mark and self.anchor.blocks[idx].modified):
                    continue
                target = self._target(r, bbox, scale)
                if self.mark and idx == self.hover_idx and not is_sel and not flash:
                    p.setBrush(QColor(16, 131, 101, 30))
                    p.drawRoundedRect(target.adjusted(-3, -2, 3, 2), 3.0, 3.0)
                if is_sel or flash:
                    p.setBrush(QColor(0, 122, 245, int((34 if is_sel else 0) + 62 * flash)))
                    spread = 1.8 * flash
                    p.drawRoundedRect(
                        target.adjusted(-3 - spread, -2 - spread, 3 + spread, 2 + spread), 3.0, 3.0
                    )
                marker = QColor(tone(A if is_sel or flash else "#35A588"))
                if not is_sel and not self.mark:
                    marker.setAlphaF(flash)
                p.setBrush(marker)
                p.drawRoundedRect(
                    QRectF(r.left() + 6, target.top() - 1, 3, max(7, target.height() + 2)), 1.4, 1.4
                )

    def go_block(self, idx, nearest=False):
        self.current = idx
        self.viewport().update()
        found = self.anchor.locate(idx)
        if found is None and nearest:
            found = self.anchor.nearest(idx)
        if not found:
            return False
        page, rect = found
        y = rect.y() * self.page_scales[page]
        fraction = (
            0.0 if self.mode == "fit" else max(0, (y - self.viewport().height() * 0.25) / self.advances[page])
        )
        self.set_position(page, fraction)
        return True

    def formula_image(self, idx):
        if not self.doc or idx not in self.anchor.equation_lines:
            return None
        page, rect = self.anchor.locations[idx]
        return self._fragment(idx, lambda: equation_crop(self.doc, page, rect.center().y()))

    def object_image(self, idx, side):
        if not self.doc or not 0 <= idx < len(self.anchor.blocks):
            return None
        b = self.anchor.blocks[idx]
        size = None
        if b.role == "picture" and b.figure_sizes and idx + 1 < len(self.anchor.blocks):
            if self.anchor.blocks[idx + 1].role != "figcap" or idx + 1 not in self.anchor.locations:
                return None
            page, rect = self.anchor.locations[idx + 1]
            size = b.figure_sizes[side]
            # 图题上方若有其他已定位的正文，宁可退回整页，避免把正文当作图。
            for n, other in self.anchor.pages.get(page, {}).items():
                if n != idx and other.bottom() > rect.top() - size[1] + 2 and other.top() < rect.top() - 1:
                    return None
        elif b.role == "table" and idx in self.anchor.table_samples:
            page, last, rect = self.anchor.table_samples[idx]
            if last == 0:
                return None
        else:
            return None
        return self._fragment((idx, side), lambda: object_crop(self.doc, page, rect, size))

    def _fragment(self, idx, render):
        if idx not in self.fragments:
            self.fragments[idx] = render()
            while len(self.fragments) > 8 or (
                len(self.fragments) > 1
                and sum(im.sizeInBytes() for im in self.fragments.values() if im is not None) > 2 * 1024**2
            ):
                self.fragments.popitem(last=False)
        self.fragments.move_to_end(idx)
        return self.fragments[idx]

    def page_links(self, page):
        if page not in self.links:
            links = []
            self.link_model.setPage(page)
            role = self.link_model.Role
            for i in range(self.link_model.rowCount(QModelIndex())):
                m = self.link_model.index(i, 0)
                target = m.data(role.Page.value)
                url = m.data(role.Url.value)
                rect = m.data(role.Rectangle.value)
                spot = m.data(role.Location.value)
                if (
                    isinstance(target, int)
                    and 0 <= target < self.num_pages
                    and (not url or url.isEmpty())
                    and isinstance(rect, QRectF)
                    and not rect.isEmpty()
                    and isinstance(spot, QPointF)
                ):
                    links.append((page, rect, target, spot))
            self.links[page] = links
            if len(self.links) > 8:
                self.links.popitem(last=False)
        return self.links[page]

    def _link_at(self, point):
        for page in self.visible_pages():
            r = self._rect(page)
            if not r.contains(point):
                continue
            local = (point - r.topLeft()) / self.page_scales[page]
            for link in self.page_links(page):
                if link[1].contains(local):
                    return link
        return None

    def _clear_hover(self):
        if self.hover_link is not None or self.hover_idx >= 0:
            self.hover_link = None
            self.hover_idx = -1
            self.viewport().setToolTip("")
            self.viewport().unsetCursor()
            self.viewport().update()

    def leaveEvent(self, event):
        self._clear_hover()
        super().leaveEvent(event)

    def _hit(self, point):
        for page in self.visible_pages():
            r = self._rect(page)
            if not r.contains(point):
                continue
            local = (point - r.topLeft()) / self.page_scales[page]
            if page not in self.anchor.pages:
                # 保持逐页顺序，同一标题或表头多次出现时不能从尾页提前消耗匹配项。
                continue
            for idx, bbox in self.anchor.pages[page].items():
                if bbox.adjusted(-4, -3, 4, 3).contains(local):
                    return idx
        return -1

    def wheelEvent(self, event):
        self.focused.emit()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoomed.emit(1.12 if event.angleDelta().y() > 0 else 1 / 1.12)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, e):
        self.focused.emit()
        if e.button() == Qt.MouseButton.BackButton:
            self.back.emit()
            e.accept()
            return
        if e.button() == Qt.MouseButton.ForwardButton:
            self.forward.emit()
            e.accept()
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.position()
            self._scroll = QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self._dragging = False
            e.accept()

    def mouseMoveEvent(self, e):
        if self._press is not None:
            delta = e.position() - self._press
            if delta.manhattanLength() > 4 or self._dragging:
                self._dragging = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                self.horizontalScrollBar().setValue(self._scroll.x() - round(delta.x()))
                self.verticalScrollBar().setValue(self._scroll.y() - round(delta.y()))
        else:
            link = self._link_at(e.position())
            hit = -1 if link else self._hit(e.position())
            changed = hit if hit >= 0 and self.mark and self.anchor.blocks[hit].modified else -1
            if link != self.hover_link or changed != self.hover_idx:
                self.hover_link = link
                self.hover_idx = changed
                tip = ""
                if link:
                    tip = f"跳到第 {link[2] + 1} 页 · Alt+← 返回"
                elif changed >= 0:
                    b = self.anchor.blocks[changed]
                    tip = (
                        LABELS[b.role]
                        + "  ·  "
                        + (b.outcome or "、".join(b.modified))
                        + "\n单击查看这段的设置"
                    )
                self.viewport().setToolTip(tip)
                self.viewport().update()
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if link or hit >= 0 else Qt.CursorShape.OpenHandCursor
            )

    def mouseReleaseEvent(self, e):
        if self._press is not None and not self._dragging:
            link = self._link_at(e.position())
            self._clear_hover()
            if link:
                self.follow.emit(link[2], link[3])
            else:
                hit = self._hit(e.position())
                if hit >= 0:
                    self.selected.emit(hit)
        self._press = None
        self._dragging = False
        self.viewport().unsetCursor()

    def mouseDoubleClickEvent(self, event):
        self._press = None
        self.doubleClicked.emit()
