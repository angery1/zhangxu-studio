"""只在界面停止翻页后收纳离屏位图。当前页、相邻热页和原始 PDF 保持不变。"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from weakref import ref

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QImage


@lru_cache(maxsize=1)
def _codec():
    try:
        from lz4 import block
    except (ImportError, OSError):
        return None
    return block


@dataclass(frozen=True, slots=True)
class _Packed:
    data: bytes
    width: int
    height: int
    dpi_x: int
    dpi_y: int

    def unpack(self):
        # 不接收文件或外部输入。尺寸来自本次 Qt 渲染，解压长度有固定上限。
        codec = _codec()
        if codec is None:
            return None
        expected = 4 * self.width * self.height
        try:
            data = codec.decompress(self.data, uncompressed_size=expected)
        except (codec.LZ4BlockError, ValueError, MemoryError):
            return None
        if len(data) != expected:
            return None
        image = QImage(data, self.width, self.height, self.width * 4, QImage.Format.Format_ARGB32)
        if image.isNull():
            return None
        if image.dotsPerMeterX() != self.dpi_x:
            image.setDotsPerMeterX(self.dpi_x)
        if image.dotsPerMeterY() != self.dpi_y:
            image.setDotsPerMeterY(self.dpi_y)
        return image

    def sizeInBytes(self):
        return len(self.data)

    def isNull(self):
        return not self.data


class PageImages(OrderedDict):
    """每栏至多五张、16 MiB。冷页原样还原，不缩小或重采样。"""

    def __init__(self, owner):
        super().__init__()
        self.owner = ref(owner)
        self.timer = QTimer(owner)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._compact_one)
        self._pending = []

    def clear(self):
        self.timer.stop()
        self._pending.clear()
        super().clear()

    def image(self, key):
        entry = self.get(key)
        if entry is None:
            return None
        if isinstance(entry, _Packed):
            restored = entry.unpack()
            if restored is None:
                del self[key]
                return None
            self.store(key, restored)
            return restored
        # 缓存命中也可能来自连续翻页。等视口真的停下来再压缩，避免来回解压。
        if key != next(reversed(self)):
            self.move_to_end(key)
            self._schedule()
        return entry

    def store(self, key, image):
        self[key] = image
        self.move_to_end(key)
        while len(self) > 1 and (len(self) > 5 or sum(v.sizeInBytes() for v in self.values()) > 16 * 1024**2):
            self.popitem(last=False)
        self._schedule()

    def _schedule(self):
        # 频繁翻页、缩放时只做原有 LRU 淘汰。停下来后才分帧压缩。
        if len(self) > 2:
            self._pending = list(self)[:-2]
            self.timer.start(420)

    def _compact_one(self):
        if not self._pending:
            return
        key = self._pending.pop(0)
        if self._pending:
            self.timer.start(24)
        owner = self.owner()
        if not owner or key not in self or key in list(self)[-2:] or key[0] in owner.visible_pages():
            return
        image = self[key]
        if (
            isinstance(image, _Packed)
            or image.sizeInBytes() < 256 * 1024
            or image.format() != QImage.Format.Format_ARGB32
            or image.devicePixelRatio() != 1
            or image.colorSpace().isValid()
            or image.bytesPerLine() != 4 * image.width()
        ):
            return
        codec = _codec()
        if codec is None:
            return
        try:
            source = image.constBits().asarray(image.sizeInBytes())
            data = codec.compress(source, mode="fast", acceleration=8, store_size=False)
        except (codec.LZ4BlockError, ValueError, MemoryError):
            return
        if len(data) * 4 < image.sizeInBytes() * 3:
            self[key] = _Packed(data, image.width(), image.height(), image.dotsPerMeterX(), image.dotsPerMeterY())
