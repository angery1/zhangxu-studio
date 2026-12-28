"""离线生成窗口图标、验证随包旧版模板。不会扫描本机用户配置。"""

import os
from pathlib import Path
import struct
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtWidgets import QApplication
from studio.visual import ASSETS, LOGO, pixmap, svg_bytes
from studio.presets import read_templates

app = QApplication([])
ASSETS.mkdir(exist_ok=True, parents=True)
(ASSETS / "logo.svg").write_text(LOGO, encoding="utf8")
(ASSETS / "down.svg").write_bytes(svg_bytes("down"))
(ASSETS / "check.svg").write_bytes(svg_bytes("check", "#ffffff", 2.4))
images = []
for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap("logo", size=size, scale=1).toImage().save(buf, "PNG"):
        raise RuntimeError("无法渲染应用图标。")
    images.append((size, bytes(data)))
block = struct.pack("<HHH", 0, 1, len(images))
offset = 6 + 16 * len(images)
for size, img in images:
    block += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(img), offset)
    offset += len(img)
(ASSETS / "studio.ico").write_bytes(block + b"".join(data for _, data in images))
# 直接使用仓库里已经过检查的通用预置。个人模板在界面中单独导入。
print([p.name for p in read_templates(ASSETS / "legacy.json")])
