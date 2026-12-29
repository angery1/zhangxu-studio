"""复用当前页的 PDFium 文字页，供纸面定位。只在界面线程使用。

Qt 的 getSelectionAtIndex 每次都要重建文字页。按页批量取矩形，仍然用 Qt 的
原文、尺寸、书签和渲染。只有原文与文字偏移完全能对上时才使用加速路径。
"""

from __future__ import annotations

from math import floor
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPolygonF


class _Boxes:
    def __init__(self, rectangles):
        self.rectangles = rectangles
        self.area = QRectF()
        for rect in rectangles:
            self.area = self.area.united(rect)

    def boundingRectangle(self):
        return self.area

    def bounds(self):
        return [QPolygonF(rect) for rect in self.rectangles]


class TextCoordinates:
    """限制同时打开的文字页为一页。缺库、旋转、非标准坐标或文字差异回退到 Qt。"""

    def __init__(self, qt, path, sizes=None):
        self.sizes = sizes
        self.qt = qt
        self.doc = self.page = self.text = None
        self.number = -1
        try:
            import pypdfium2 as pdfium

            self.doc = pdfium.PdfDocument(path)
            self.converter = pdfium.PdfPosConv
            if len(self.doc) != qt.pageCount():
                self.close()
        except Exception:
            self.close()

    def _release(self):
        self.number = -1
        self.convert = None
        if self.text is not None:
            self.text.close()
            self.text = None
        if self.page is not None:
            self.page.close()
            self.page = None

    def close(self):
        self._release()
        if self.doc is not None:
            self.doc.close()
            self.doc = None

    def pagePointSize(self, page):
        if self.sizes is not None:
            return self.sizes[page]
        return self.size if page == self.number else self.qt.pagePointSize(page)

    def getAllText(self, page):
        self._release()
        raw = self.qt.getAllText(page)
        if self.doc is None:
            return raw
        try:
            self.page = self.doc[page]
            self.size = self.pagePointSize(page)
            w, h = self.page.get_size()
            if (
                self.page.get_rotation()
                or abs(w - self.size.width()) > 0.01
                or abs(h - self.size.height()) > 0.01
            ):
                return raw
            self.text = self.page.get_textpage()
            value = raw.text()
            n = len(value.encode("utf-16-le")) // 2
            # 带连字、合并字符、隐藏符号等可能导致 UTF-16 偏移与 PDF 字符索引不同。
            if not n or n != self.text.count_chars() or value != self.text.get_text_range():
                return raw
            self.convert = self.converter(self.page, (0, 0, floor(w + 0.5), floor(h + 0.5), 0)).to_bitmap
            self.number = page
        except Exception:
            self.close()
        return raw

    def textArea(self, page, start, length):
        """定位正文只要外框。轴对齐时先合并 PDF 矩形，再转换两个角。
        表格仍逐格读边界。过小或倒置的框交回原路径，避免整数取整时改变合并结果。
        """
        if page == self.number and length > 0:
            try:
                count = self.text.count_rects(start, length)
                if count:
                    read = self.text.get_rect
                    left, bottom, right, top = read(0)
                    if right - left < 1.5 and top - bottom < 1.5 or right < left or top < bottom:
                        return self.getSelectionAtIndex(page, start, length).boundingRectangle()
                    for i in range(1, count):
                        x0, y0, x1, y1 = read(i)
                        if x1 - x0 < 1.5 and y1 - y0 < 1.5 or x1 < x0 or y1 < y0:
                            return self.getSelectionAtIndex(page, start, length).boundingRectangle()
                        if x0 < left:
                            left = x0
                        if x1 > right:
                            right = x1
                        if y0 < bottom:
                            bottom = y0
                        if y1 > top:
                            top = y1
                    x, y = self.convert(left, top)
                    end_x, end_y = self.convert(right, bottom)
                    return QRectF(x, y, end_x - x, end_y - y)
            except Exception:
                self._release()
        return self.qt.getSelectionAtIndex(page, start, length).boundingRectangle()

    def getSelectionAtIndex(self, page, start, length):
        if page == self.number and length > 0:
            try:
                result = []
                for i in range(self.text.count_rects(start, length)):
                    x, y, right, top = self.text.get_rect(i)
                    x1, y1 = self.convert(x, top)
                    x2, y2 = self.convert(right, y)
                    result.append(QRectF(x1, y1, x2 - x1, y2 - y1))
                if result:
                    return _Boxes(result)
            except Exception:
                self._release()
        return self.qt.getSelectionAtIndex(page, start, length)
