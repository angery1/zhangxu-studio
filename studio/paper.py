"""连续纸张视图。只渲染当前可见页，文字索引按页增量构建。"""

from __future__ import annotations
from bisect import bisect_right
from collections import OrderedDict, defaultdict, deque
import re
import unicodedata

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtPdf import QPdfDocument
from PyQt6.QtWidgets import QAbstractScrollArea, QFrame

from .visual import A, ALIGN, CANVAS, MUTE, ui_font


def clean_text(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s).lower() if c.isalnum())


def indexed_text(text):
    """Qt PDF 偏移以 UTF-16 单元计，数学字母和部分生僻字占两个单元。"""
    normalized, indexes = [], []
    pos = 0
    for c in text:
        for char in unicodedata.normalize("NFKC", c).lower():
            if char.isalnum():
                normalized.append(char)
                indexes.append(pos)
        pos += 1 + (ord(c) > 0xFFFF)
    indexes.append(pos)
    return "".join(normalized), indexes


class AnchorMap:
    def __init__(self, blocks):
        self.blocks = blocks
        self.locations = {}
        self.pages = {}
        self.prefixes = defaultdict(dict)
        self.fallbacks = {}
        self.numbers = defaultdict(deque)
        for b in blocks:
            if b.heading and b.list_label and not b.text:
                self.numbers[self._number_key(b.list_label)].append(b.id)
                continue
            if b.kind != "paragraph" or not b.text or b.role in ("blank", "equation", "toc"):
                continue
            text = clean_text(b.text)
            if len(text) < 2 and not b.heading:
                continue
            if b.formula:
                chunks = re.findall(r"[\u3400-\u9fff]{4,}", b.text)
                if chunks:
                    text = max(chunks, key=len)
            if len(text) < 2:
                continue
            sample = text[:72]
            self.prefixes[text[:2]].setdefault((sample, b.heading), deque()).append(b.id)
        for b in blocks:
            if b.role == "picture":
                self.fallbacks[b.id] = (
                    b.id + 1 if b.id + 1 < len(blocks) and blocks[b.id + 1].role == "figcap" else b.id - 1
                )
            elif b.kind == "table":
                self.fallbacks[b.id] = b.id - 1 if b.id and blocks[b.id - 1].role == "tabcap" else b.id + 1
            elif b.role == "equation":
                self.fallbacks[b.id] = b.id - 1

    @staticmethod
    def _number_key(text):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).rstrip(".、")

    def _raw_page(self, doc, page, hits):
        # 在去标点前提取单独占行的自动编号。省略带引导点和页码的目录行，避免正文误定位到目录。
        raw = doc.getAllText(page).text()
        if not self.numbers and not re.search(r"[.·…．]{2,}", raw):
            return raw
        offset = 0
        filtered = []
        for line in raw.splitlines(keepends=True):
            units = len(line.encode("utf-16-le")) // 2
            if re.search(r"(?:[.·…．_]\s*){3,}\s*(?:[0-9]+|[ivxlcdm]+)\s*$", line, re.I):
                filtered.append(" " * units)
            else:
                filtered.append(line)
                queue = self.numbers.get(self._number_key(line))
                if queue:
                    length = len(line.rstrip().encode("utf-16-le")) // 2
                    rect = doc.getSelectionAtIndex(page, offset, length).boundingRectangle()
                    if not rect.isEmpty():
                        idx = queue.popleft()
                        hits[idx] = rect
                        self.locations[idx] = (page, rect)
            offset += units
        return "".join(filtered)

    def index(self, doc, page):
        if page in self.pages:
            return
        hits = {}
        text, positions = indexed_text(self._raw_page(doc, page, hits))
        busy = set()
        sent = self.prefixes
        for i in range(len(text) - 1):
            key = text[i : i + 2]
            if key not in sent:
                continue
            choices = sent[key]
            for (sample, heading), queue in choices.items():
                if not queue:
                    continue
                block_id = queue[0]
                short = sample[: min(12, len(sample))]
                if not text.startswith(short, i):
                    continue
                if len(sample) <= 4 and any(j in busy for j in range(i, i + len(sample))):
                    continue
                if heading and len(sample) <= 8 and not text.startswith(sample, i):
                    continue
                length = len(short)
                while length < len(sample) and i + length < len(text) and text[i + length] == sample[length]:
                    length += 1
                lo, hi = positions[i], positions[i + length - 1] + 1
                sel = doc.getSelectionAtIndex(page, lo, hi - lo)
                rect = sel.boundingRectangle()
                if rect.isEmpty() or rect.height() > doc.pagePointSize(page).height() * 0.6:
                    continue
                queue.popleft()
                self.locations[block_id] = (page, rect)
                hits[block_id] = rect
                busy.update(range(i, i + length))
                break
        self.pages[page] = hits

    def locate(self, idx):
        if idx in self.locations:
            return self.locations[idx]
        if idx in self.fallbacks:
            return self.locations.get(self.fallbacks[idx])
        return None

    def nearest(self, idx):
        for distance in range(1, 18):
            for i in (idx - distance, idx + distance):
                if i in self.locations:
                    return self.locations[i]
        return None


class Paper(QAbstractScrollArea):
    scrolled = pyqtSignal(int, float, float)
    zoomed = pyqtSignal(float)
    selected = pyqtSignal(int)
    focused = pyqtSignal()
    doubleClicked = pyqtSignal()
    indexed = pyqtSignal()
    GAP = 16
    PAD = 13

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QAbstractScrollArea {background:#EDEFF4;} QScrollBar {background:#EDEFF4;}")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.setMinimumWidth(120)
        self.viewport().setAutoFillBackground(True)
        pal = self.viewport().palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(CANVAS))
        self.viewport().setPalette(pal)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.doc = None
        self.path = None
        self.current = -1
        self.mark = False
        self.flashes = frozenset()
        self.strength = 0.0
        self.mode = "fit"
        self.pad_y, self.gap_y = self.PAD, self.GAP
        self.zoom = 1.0
        self.scale = 1.0
        self.widths, self.heights, self.page_tops = [], [], []
        self.num_pages = 0
        self.max_width = 0
        self.cache = OrderedDict()
        self._internal = False
        self._press = None
        self._dragging = False
        self._scroll = QPoint()
        self.anchor = AnchorMap([])
        self._index_page = 0
        self.index_timer = QTimer(self)
        self.index_timer.setInterval(16)
        self.index_timer.timeout.connect(self._index)
        for bar in (self.verticalScrollBar(), self.horizontalScrollBar()):
            bar.valueChanged.connect(self._scrolled)
            bar.setSingleStep(44)

    def clear(self):
        self.index_timer.stop()
        self.cache.clear()
        self.anchor = AnchorMap([])
        self.num_pages = 0
        self.path = None
        self.widths, self.heights, self.page_tops = [], [], []
        if self.doc is not None:
            self.doc.close()
            # Qt PDF 会持有源文件直到析构。最后一次关闭时事件循环可能已经停止。
            # 此函数只在界面线程调用，先同步释放句柄，再清理临时文档。
            sip.delete(self.doc)
            self.doc = None
        self.relayout((0, 0.0, 0.5))

    def load(self, path, blocks):
        if path == self.path and self.doc:
            self.anchor.blocks = blocks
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
        sizes = [self.doc.pagePointSize(i) for i in range(self.num_pages)]
        self.widths = [max(1, v.width()) for v in sizes]
        self.heights = [max(1, v.height()) for v in sizes]
        self.anchor = AnchorMap(blocks)
        self._index_page = 0
        self.relayout(old)
        self._index()
        self.index_timer.start()

    def _index(self):
        if not self.doc or self._index_page >= self.num_pages:
            self.index_timer.stop()
            self.indexed.emit()
            return
        page = self._index_page
        self.anchor.index(self.doc, page)
        self._index_page += 1
        if page in self.visible_pages():
            self.viewport().update()
        if self.current in self.anchor.pages.get(page, {}):
            self.indexed.emit()

    def position(self):
        if not self.page_tops or not self.num_pages:
            return 0, 0.0, 0.5
        y = self.verticalScrollBar().value()
        i = max(0, min(len(self.page_tops) - 1, bisect_right(self.page_tops, y + self.pad_y + 3) - 1))
        frac = (y + self.pad_y - self.page_tops[i]) / max(1, self.heights[i] * self.scale + self.gap_y)
        hbar = self.horizontalScrollBar()
        return i, max(0.0, min(1.0, frac)), (hbar.value() / hbar.maximum() if hbar.maximum() else 0.5)

    def set_position(self, page, frac=0.0, x=0.5):
        if not self.num_pages:
            return
        page = max(0, min(page, self.num_pages - 1))
        self._internal = True
        self.verticalScrollBar().setValue(
            round(self.page_tops[page] - self.pad_y + frac * (self.heights[page] * self.scale + self.gap_y))
        )
        self.horizontalScrollBar().setValue(round(x * self.horizontalScrollBar().maximum()))
        self._internal = False
        self.viewport().update()

    def _scrolled(self):
        if not self._internal and self.num_pages:
            self.scrolled.emit(*self.position())
        self.viewport().update()

    def relayout(self, pos=None):
        if self._internal:
            return
        if not self.num_pages:
            self.verticalScrollBar().setRange(0, 0)
            self.horizontalScrollBar().setRange(0, 0)
            self.viewport().update()
            return
        self._internal = True
        pos = pos or self.position()
        w, h = self.viewport().width(), self.viewport().height()
        width = max(30, w - 2 * self.PAD)
        tallest = max(self.heights)
        self.max_width = max(self.widths)
        if self.mode == "fit":
            self.scale = min(width / self.max_width, max(50, h - 2 * self.PAD) / tallest)
        elif self.mode == "width":
            self.scale = width / self.max_width
        else:
            self.scale = 96 / 72 * self.zoom
        self.scale = max(0.06, self.scale)
        self.pad_y = round(max(self.PAD, (h - tallest * self.scale) / 2)) if self.mode == "fit" else self.PAD
        self.gap_y = 2 * self.pad_y if self.mode == "fit" else self.GAP
        top = float(self.pad_y)
        self.page_tops = []
        for height in self.heights:
            self.page_tops.append(top)
            top += height * self.scale + self.gap_y
        total = top - self.gap_y + self.pad_y
        if self.mode == "fit":
            # 支持最后一页完整停靠在顶端，即使窗口比页面高。
            total = max(total, self.page_tops[-1] + h - self.pad_y)
        self.verticalScrollBar().setPageStep(max(1, h - 10))
        self.verticalScrollBar().setRange(0, max(0, round(total) - h))
        self.horizontalScrollBar().setRange(0, max(0, round(self.max_width * self.scale + 2 * self.PAD) - w))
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
        w, h = self.widths[page] * self.scale, self.heights[page] * self.scale
        left = (max(self.viewport().width(), self.max_width * self.scale + 2 * self.PAD) - w) / 2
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
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        img = self.doc.render(page, output)
        self.cache[key] = img
        while len(self.cache) > 2 and (
            len(self.cache) > 5 or sum(x.sizeInBytes() for x in self.cache.values()) > 16 * 1024**2
        ):
            self.cache.popitem(last=False)
        return img

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor(CANVAS))
        if not self.num_pages:
            p.setFont(ui_font(13))
            p.setPen(QColor(MUTE))
            p.drawText(self.viewport().rect(), ALIGN.AlignCenter, "暂未生成页面")
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        for page in self.visible_pages():
            r = self._rect(page)
            if not r.intersects(QRectF(self.viewport().rect())):
                continue
            for d, alpha in ((6, 3), (4, 5), (2, 8), (1, 14)):
                p.fillRect(r.adjusted(-d, -d + 1, d, d + 2), QColor(51, 62, 88, alpha))
            p.fillRect(r, QColor("white"))
            img = self._image(page, r.size())
            if not img.isNull():
                p.drawImage(r, img)
            else:
                p.setPen(QColor(MUTE))
                p.drawText(r, ALIGN.AlignCenter, "此页无法渲染")
            p.setPen(Qt.PenStyle.NoPen)
            for idx, bbox in self.anchor.pages.get(page, {}).items():
                is_sel = idx == self.current
                flash = self.strength if idx in self.flashes else 0.0
                if not is_sel and not flash and not (self.mark and self.anchor.blocks[idx].modified):
                    continue
                target = QRectF(
                    bbox.x() * self.scale + r.x(),
                    bbox.y() * self.scale + r.y(),
                    bbox.width() * self.scale,
                    bbox.height() * self.scale,
                )
                if is_sel or flash:
                    p.setBrush(QColor(85, 89, 217, int((34 if is_sel else 0) + 62 * flash)))
                    spread = 1.8 * flash
                    p.drawRoundedRect(target.adjusted(-3 - spread, -2 - spread, 3 + spread, 2 + spread), 3.0, 3.0)
                marker = QColor(A if is_sel or flash else "#4FAE91")
                if not is_sel and not self.mark:
                    marker.setAlphaF(flash)
                p.setBrush(marker)
                p.drawRoundedRect(QRectF(r.left() + 6, target.top() - 1, 3, max(7, target.height() + 2)), 1.4, 1.4)

    def go_block(self, idx, nearest=False):
        self.current = idx
        self.viewport().update()
        found = self.anchor.locate(idx)
        if found is None and nearest:
            found = self.anchor.nearest(idx)
        if not found:
            return False
        page, rect = found
        y = rect.y() * self.scale
        fraction = (
            0.0
            if self.mode == "fit"
            else max(0, (y - self.viewport().height() * 0.25) / (self.heights[page] * self.scale + self.gap_y))
        )
        self.set_position(page, fraction)
        return True

    def _hit(self, point):
        for page in self.visible_pages():
            r = self._rect(page)
            if not r.contains(point):
                continue
            local = (point - r.topLeft()) / self.scale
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
            hit = self._hit(e.position())
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if hit >= 0 else Qt.CursorShape.OpenHandCursor
            )

    def mouseReleaseEvent(self, e):
        if self._press is not None and not self._dragging:
            hit = self._hit(e.position())
            if hit >= 0:
                self.selected.emit(hit)
        self._press = None
        self._dragging = False
        self.viewport().unsetCursor()

    def mouseDoubleClickEvent(self, event):
        self._press = None
        self.doubleClicked.emit()
