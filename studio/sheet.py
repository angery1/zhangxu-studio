"""缓存适合整页时纸张的四边，只含空白纸张与背景，无任何文稿图像。"""

from functools import lru_cache
from math import ceil

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

from .themes import tone
from .visual import CANVAS


def paint_sheet(p, r):
    """各视图共用的原始纸张绘制，也是非标准缩放与连续滚动的后备路径。"""
    p.setPen(Qt.PenStyle.NoPen)
    for d, alpha in ((9, 2), (7, 2), (5, 3), (4, 4), (3, 6), (2, 8), (1, 16)):
        p.setBrush(QColor(38, 44, 54, alpha))
        p.drawRoundedRect(r.adjusted(-d, -d + 2, d, d + 3), d + 1, d + 1)
    p.fillRect(r, QColor("white"))


@lru_cache(maxsize=2)
def _edges(w, h, dx, dy, ratio):
    # 只分配四条边，不先画一张整页再裁剪。圆角完全落在上下两条边内。
    pad, corner = ceil(13 * ratio), ceil(5 * ratio)
    width, height = ceil(w * ratio + dx), ceil(h * ratio + dy)
    rect = QRectF(dx / ratio, dy / ratio, w, h)
    result = []
    for x, y, a, b in (
        (-pad, -pad, width + 2 * pad, pad + corner),
        (-pad, height - corner, width + 2 * pad, pad + corner),
        (-pad, corner, pad + 2, height - 2 * corner),
        (width - 2, corner, pad + 2, height - 2 * corner),
    ):
        strip = QImage(a, b, QImage.Format.Format_RGB32)
        if strip.isNull():
            return ()
        strip.fill(QColor(tone(CANVAS, "bg")))
        painter = QPainter(strip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-x, -y)
        painter.scale(ratio, ratio)
        paint_sheet(painter, rect)
        painter.end()
        strip.setDevicePixelRatio(ratio)
        result.append((QPointF((x - dx) / ratio, (y - dy) / ratio), strip))
    return tuple(result)


def paint_fitted_sheet(p, r):
    """按物理像素对齐同尺寸纸张的边缘，保留 125% 等缩放下的亚像素偏移。"""
    tr = p.deviceTransform()
    ratio = tr.m11()
    if (
        tr.m12() != 0
        or tr.m21() != 0
        or not tr.isAffine()
        or ratio != tr.m22()
        or ratio not in (1, 1.25, 1.5, 1.75, 2)
        or min(r.width(), r.height()) < 30
        or (r.width() + r.height()) * ratio > 3300
    ):
        return paint_sheet(p, r)
    point = tr.map(r.topLeft())
    edges = _edges(r.width(), r.height(), point.x() % 1, point.y() % 1, ratio)
    if not edges:
        return paint_sheet(p, r)
    p.fillRect(r, QColor("white"))
    p.save()
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, False)
    for delta, strip in edges:
        p.drawImage(r.topLeft() + delta, strip)
    p.restore()
