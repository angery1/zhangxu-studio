"""从已打开的本地 PDF 取出独立公式、图题上方和表格开头的节选，不改动 Word 对象。"""

from __future__ import annotations

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtPdf import QPdfDocumentRenderOptions


_INK = bytes(1 if x < 210 else 0 for x in range(256))


def _strip(doc, page, full, top, bottom):
    clip = QRect(0, top, full.width(), bottom - top)
    options = QPdfDocumentRenderOptions()
    # Qt 6.10 在裁切时按矩形末个坐标计算缩放。显式给出右下边界，避免条带
    # 越靠近页脚、越窄，定位偏移越大。输出仍严格限制在所请求的像素尺寸内。
    options.setScaledSize(full)
    options.setScaledClipRect(clip.adjusted(0, 0, 1, 1))
    im = doc.render(page, clip.size(), options)
    if im.isNull() or im.size() != clip.size():
        return None
    return im


def _gray(im):
    # Qt PDF 会用透明背景。转灰度之前先铺白底。
    plain = QImage(im.size(), QImage.Format.Format_RGB32)
    plain.fill(0xFFFFFFFF)
    painter = QPainter(plain)
    painter.drawImage(0, 0, im)
    painter.end()
    gray = plain.convertToFormat(QImage.Format.Format_Grayscale8)
    return gray.constBits().asstring(gray.sizeInBytes()).translate(_INK), gray.bytesPerLine()


def equation_crop(doc, page, y):
    """编号只给出基线附近的位置。裁到上下空白行，取不到完整区域时退回文字。"""
    paper = doc.pagePointSize(page)
    if paper.width() < 100 or not 0 < y < paper.height():
        return None
    scale = min(2.6, 1460 / paper.width())
    if scale < 0.8:
        return None
    full = (paper * scale).toSize()
    center = round(y * scale)
    extent = round(70 * scale)
    top = max(0, center - extent)
    bottom = min(full.height(), center + extent)
    im = _strip(doc, page, full, top, bottom)
    if im is None:
        return None
    raw, stride = _gray(im)
    rows = [i for i in range(im.height()) if b"\x01" in raw[stride * i : stride * i + im.width()]]
    if not rows:
        return None
    axis = center - top
    index = min(range(len(rows)), key=lambda j: abs(rows[j] - axis))
    if abs(rows[index] - axis) > 5 * scale:
        return None
    lo = hi = index
    gap = round(4 * scale)
    while lo and rows[lo] - rows[lo - 1] <= gap:
        lo -= 1
    while hi + 1 < len(rows) and rows[hi + 1] - rows[hi] <= gap:
        hi += 1
    start, end = rows[lo], rows[hi]
    if start < 2 or end >= im.height() - 2 or end - start < 5 * scale:
        return None
    left = im.width()
    right = 0
    for row in rows[lo : hi + 1]:
        line = raw[stride * row : stride * row + im.width()]
        left = min(left, line.find(b"\x01"))
        right = max(right, line.rfind(b"\x01"))
    # 不单独展示一个编号，过窄或异常裁切时退回整页。
    if right - left < 36 * scale or left <= 1 or right >= im.width() - 2:
        return None
    return im.copy(QRect(left - 2, start - 2, right - left + 5, end - start + 5))


def object_crop(doc, page, rect, size=None):
    """图题上方或表头与首行的整宽节选。找不到可靠空间或折行时退回整页。"""
    paper = doc.pagePointSize(page)
    if paper.width() < 100 or rect.isEmpty():
        return None
    if size:
        w, h = size
        if w < 65 or h < 22 or w > paper.width() or rect.top() - h < 12:
            return None
        top = max(0.0, rect.top() - h - 27)
        bottom = rect.top() - 3.5
    else:
        if rect.height() < 10 or rect.height() > 240:
            return None
        top = max(0.0, rect.top() - 8)
        bottom = min(paper.height(), rect.bottom() + 18)
    height = bottom - top
    if not 12 < height <= paper.height():
        return None
    scale = min(2.0, 950 / paper.width(), 490 / height)
    if scale < 0.5 or paper.height() * scale > 8192:
        return None
    full = (paper * scale).toSize()
    im = _strip(doc, page, full, round(top * scale), round(bottom * scale))
    if im is None:
        return None
    raw, stride = _gray(im)
    bands = {}
    for i in range(im.height()):
        line = raw[i * stride : i * stride + im.width()]
        left = line.find(b"\x01")
        if left >= 0:
            bands[i] = (left, line.rfind(b"\x01"))
    if not bands:
        return None
    start, end = min(bands), max(bands)
    if size:
        # 上一段的正文偶尔会出现在条带顶端，只接受符合原始尺寸、下方紧邻图题的范围。
        if im.height() - end > max(42, 0.25 * h) * scale:
            return None
        # 文本选择矩形与实际字形间可能有数磅的插量。去掉顶部上一段的细行。
        if start < scale * 12:
            gaps = [(j - i, j) for i, j in zip(bands, list(bands)[1:]) if j < scale * 37 and j - i > scale * 4.5]
            if gaps:
                start = max(gaps)[1]
        if end - start > scale * (h + 3):
            return None
        if end - start < 0.45 * h * scale:
            return None
    else:
        # 在最后一行文字下方找第一条横线。表格没有分隔线时只留少量空白。
        lower = (rect.bottom() - top) * scale
        edge = next(
            (
                i
                for i in bands
                if i >= lower - 1
                and raw[i * stride : i * stride + im.width()].count(b"\x01")
                >= max(40, 0.64 * scale * rect.width())
            ),
            None,
        )
        end = min(end, edge + 1 if edge is not None else round(lower + 4 * scale))
        if end <= start:
            return None
    left = min(v[0] for i, v in bands.items() if start <= i <= end)
    right = max(v[1] for i, v in bands.items() if start <= i <= end)
    if right - left < 48 * scale or size and not (0.4 * w * scale <= right - left <= (w + 8) * scale):
        return None
    pad = 3 if size else 0
    return im.copy(QRect(left - 3, start - 3, right - left + 7, end - start + 4 + pad).intersected(im.rect()))
