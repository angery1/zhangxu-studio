"""为内置两页练习稿生成可离线浏览的逐项对照，只读取随包样稿。"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
ASSETS = FOLDER.parent / "studio" / "resources"
# 高亮坐标来自这一对已核验的 Word 分页。替换分页后须核对标注范围。
PAGES = {
    "exercise-before.pdf": "88e7a713d744feabb9c5f26ee35f3e9dd3cc2a6a841c3f10c447da317f4c3b3b",
    "exercise-after.pdf": "a9d0e22b7bdbdb100e8c8353d84bb8e77151fd4414e429c9916ae89c2167aaf4",
}


def exercise_guide(version):
    import fitz

    pictures = []
    for name, stamp in PAGES.items():
        raw = (ASSETS / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != stamp:
            raise ValueError("混排练习分页已改变，请重新核对标注")
        with fitz.open(stream=raw, filetype="pdf") as doc:
            if len(doc) != 2:
                raise ValueError("混排练习页数与示例不符")
            pictures.append(
                [
                    "data:image/png;base64,"
                    + base64.b64encode(p.get_pixmap(dpi=216, alpha=False).tobytes("png")).decode("ascii")
                    for p in doc
                ]
            )
    return (
        (FOLDER / "exercise.html")
        .read_text(encoding="utf8")
        .replace("{{pictures}}", json.dumps(pictures, separators=(",", ":")))
        .replace("{{logo}}", (ASSETS / "logo.svg").read_text(encoding="utf8"))
        .replace("{{version}}", version)
    )
