"""只在界面停止翻页后收纳离屏位图。当前视口和原始 PDF 保持不变。"""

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
        self._rush = False

    def clear(self):
        self.timer.stop()
        self._pending.clear()
        super().clear()

    def reserve(self, key, amount):
        """在分配新页面前移除必然超出预算的旧页，避免同时保留第六张大图。"""
        if key in self:
            self.move_to_end(key)
            count = len(self) - 1
        else:
            count = len(self)
        total = amount + sum(v.sizeInBytes() for k, v in self.items() if k != key)
        while count and (count >= 5 or total > 16 * 1024**2):
            old = self.popitem(last=False)[1]
            count -= 1
            total -= old.sizeInBytes()

    def image(self, key):
        entry = self.get(key)
        if entry is None:
            return None
        if isinstance(entry, _Packed):
            self.reserve(key, entry.width * entry.height * 4)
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
        self.reserve(key, image.sizeInBytes())
        self[key] = image
        self.move_to_end(key)
        self._schedule()

    def _schedule(self):
        # 小图及两张最近在用的页面优先保留。冷页超过 8 MiB 时，在帧间
        # 先压一张较远的页面；连续快速滚动会自动延后，空闲后再收纳大图。
        self.timer.stop()
        self._pending = []
        if len(self) < 2:
            return
        raw = [k for k, v in self.items() if not isinstance(v, _Packed)]
        if len(raw) < 2:
            return
        amount = sum(self[k].sizeInBytes() for k in raw)
        self._rush = amount > 8 * 1024**2 and len(raw) >= 3
        warm = 2 if self._rush or self[raw[-2]].sizeInBytes() <= 1024**2 else 1
        self._pending = raw[:-warm]
        if self._pending:
            self.timer.start(26 if self._rush else 450)

    def _compact_one(self):
        if not self._pending:
            return
        key = self._pending.pop(0)
        if self._pending:
            self.timer.start(32)
        elif self._rush and len(self) >= 2:
            self._rush = False
            tail = list(self)[-2]
            if self[tail].sizeInBytes() > 1024**2:
                self._pending = [tail]
                self.timer.start(450)
        owner = self.owner()
        if not owner or key not in self or key == next(reversed(self)) or key[0] in owner.visible_pages():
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
            self[key] = _Packed(
                data, image.width(), image.height(), image.dotsPerMeterX(), image.dotsPerMeterY()
            )
