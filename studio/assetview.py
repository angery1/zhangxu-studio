"""只在用户选中图形时解码小预览。外链、OLE 数据与 PDF 嵌入程序不打开。"""

from pathlib import PurePosixPath
from contextlib import nullcontext
from zipfile import ZipFile, BadZipFile
from PyQt6.QtCore import Qt, QBuffer, QByteArray, QIODevice, QSize
from PyQt6.QtGui import QImage, QImageReader, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from lxml import etree as ET
from .docxio import xml, DocumentError


def _safe_svg(data, box):
    if len(data) > 1_500_000:
        return
    try:
        root = xml(data)
    except (ET.XMLSyntaxError, DocumentError, ValueError):
        return
    if root.tag not in ("{http://www.w3.org/2000/svg}svg", "svg"):
        return
    allowed = {
        "svg",
        "title",
        "desc",
        "g",
        "path",
        "polygon",
        "polyline",
        "line",
        "rect",
        "circle",
        "ellipse",
        "text",
        "tspan",
        "defs",
        "clipPath",
        "linearGradient",
        "radialGradient",
        "stop",
    }
    for n, e in enumerate(root.iter()):
        if n > 7000 or not isinstance(e.tag, str) or ET.QName(e).localname not in allowed:
            return
        for key, value in e.attrib.items():
            if ET.QName(key).localname.lower().startswith(("href", "on")) or any(
                x in value.lower() for x in ("url(", "@import", "file:", "data:", "http:", "https:")
            ):
                return
    renderer = QSvgRenderer(ET.tostring(root))
    if not renderer.isValid() or renderer.animated():
        return
    size = renderer.defaultSize().scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    if size.isEmpty():
        return
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


def _pdf_picture(data, box):
    """仅绘制 word/media 下直接嵌入的 PDF 图片的第一页。不读取 OLE、附件、链接。"""
    from PyQt6.QtPdf import QPdfDocument

    if not data.startswith(b"%PDF-"):
        return
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    document = QPdfDocument(None)
    try:
        document.load(buf)
        if document.status() != QPdfDocument.Status.Ready or document.pageCount() < 1:
            return
        size = document.pagePointSize(0).toSize()
        if size.isEmpty() or max(size.width(), size.height()) > 20000:
            return
        return document.render(0, size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio))
    finally:
        document.close()
        buf.close()


def _raster(data, extension, box, *, pixels=32_000_000):
    fmt = {"jpeg": "jpg", "jpg": "jpg", "bmp": "bmp", "png": "png", "webp": "webp", "gif": "gif"}.get(
        extension
    )
    if not fmt:
        return
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer, fmt.encode())
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > pixels:
        return
    reader.setScaledSize(size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()


def thumbnail(path, asset, box=QSize(832, 360), *, small=False):
    if not asset or not (asset.member or asset.fallback):
        return QPixmap()
    try:
        with nullcontext(path) if isinstance(path, ZipFile) else ZipFile(path) as z:
            for member in (asset.member, asset.fallback):
                if not member or not member.startswith("word/media/"):
                    continue
                ext = PurePosixPath(member).suffix[1:].lower()
                if small and ext == "pdf":
                    continue
                if z.getinfo(member).file_size > (1 if small else 12) * 1024**2:
                    continue
                if ext not in ("svg", "pdf", "jpeg", "jpg", "bmp", "png", "webp", "gif"):
                    continue
                data = z.read(member)
                image = (
                    _safe_svg(data, box)
                    if ext == "svg"
                    else _pdf_picture(data, box)
                    if ext == "pdf"
                    else _raster(data, ext, box, pixels=3_200_000 if small else 32_000_000)
                )
                if image is not None and not image.isNull():
                    return QPixmap.fromImage(image)
    except (OSError, BadZipFile, KeyError, ValueError, RuntimeError):
        pass
    return QPixmap()
