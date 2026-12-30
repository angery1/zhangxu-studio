"""用 capture_studio.py 拍摄的原生窗口生成演示影片。额外需要 imageio-ffmpeg。"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess
import sys

from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QLinearGradient,
)
from PyQt6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio import VERSION

W, H = 1920, 1080
FPS = 24
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
RIGHT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
ALL = (1.0, 0.5, 0.5)
NAVY = "#102645"
BLUE = "#0063D5"
MUTED = "#3E5677"


@dataclass(frozen=True)
class Scene:
    source: str
    seconds: float
    section: int
    title: str
    sub: str
    start: tuple = ALL
    stop: tuple = ()
    target: str = ""
    key: str = ""
    dark: bool = False


SECTIONS = (
    ("章序", "STUDIO"),
    ("识别", "CLASSIFY"),
    ("编号", "RENUMBER"),
    ("校对", "COMPARE"),
    ("导出", "EXPORT"),
)
SCENES = (
    Scene("symbol", 3.5, 0, "图，还是字母？", "What if this letter is an image?"),
    Scene(
        "start",
        2.9,
        1,
        "先打开「识别练习」，看一份混合图形报告。",
        "Start with the built-in exercise on mixed graphics.",
        ALL,
        (1.58, 0.57, 0.22),
        "practice",
    ),
    Scene(
        "review",
        2.7,
        1,
        "先看全文结构，再检查每张图片的用途。",
        "Review the document structure, then open the media list.",
        ALL,
        (1.38, 0.28, 0.46),
        "all_media",
    ),
    Scene(
        "symbol",
        3.9,
        1,
        "这个 α 是一张 PNG。让它跟着句子走。",
        "This alpha is a PNG. It stays in the line of text.",
        (1.1, 0.55, 0.42),
        (1.75, 0.79, 0.29),
    ),
    Scene(
        "image-math",
        3.7,
        1,
        "看所在的句子和图片尺寸，确认这是一条行内公式。",
        "Check the sentence and image size before confirming inline math.",
        (1.19, 0.586, 0.44),
        (1.21, 0.59, 0.44),
    ),
    Scene(
        "vector",
        2.6,
        1,
        "同一篇报告里还有一张 SVG 曲线图。",
        "The same report also contains an SVG plot.",
        (1.21, 0.59, 0.44),
    ),
    Scene(
        "floating",
        3.0,
        1,
        "环绕插图保留锚点，位置交给你核对。",
        "Floating figures keep their anchors for your review.",
        (1.21, 0.59, 0.44),
    ),
    Scene(
        "measurement",
        3.0,
        1,
        "1.1 GHz 是频率，这一行留在正文里。",
        "The unit GHz keeps this numbered line in body text.",
        (1.3, 0.55, 0.33),
        (1.37, 0.55, 0.33),
    ),
    Scene(
        "decide-2",
        3.5,
        1,
        "扁长的图片拿不准？看过原图，再确认分类。",
        "When a wide image is ambiguous, inspect it before deciding.",
        (1.3, 0.62, 0.34),
        ALL,
        "accept",
    ),
    Scene(
        "decided",
        2.4,
        1,
        "逐项确认后，进入排版。",
        "Resolve the remaining questions and apply a layout.",
        ALL,
        (1.35, 0.70, 0.72),
        "proceed",
    ),
    Scene(
        "mixed",
        2.5,
        1,
        "看原稿和排版稿，符号仍然在句子里。",
        "Compare the Word pages. Inline symbols stay with their text.",
        ALL,
        (1.48, 0.48, 0.39),
    ),
    Scene(
        "cross-chapter",
        3.7,
        2,
        "换一份练习稿。第一章和第二章各有一个「表1」。",
        "In this second exercise, two chapters each have a Table 1.",
        (1.4, 0.38, 0.40),
        ALL,
        "proceed",
    ),
    Scene(
        "number-lab",
        2.6,
        2,
        "打开「重排编号与引用」。",
        "Open the numbering and reference review.",
        ALL,
        (1.46, 0.36, 0.27),
        "number",
        "Ctrl + 6",
    ),
    Scene(
        "renumber",
        3.6,
        2,
        "按章计数，图、表、公式各自从 1 开始。",
        "Restart figures, tables and equations separately in each chapter.",
        (1.28, 0.41, 0.39),
        ALL,
    ),
    Scene(
        "renumber",
        4.0,
        2,
        "手打的「表1」指哪张表？先读原句和两个候选表题。",
        "A typed Table 1 has two matches. Read the sentence and both captions.",
        ALL,
        (1.95, 0.80, 0.44),
        "second",
    ),
    Scene(
        "choose-table",
        3.0,
        2,
        "这里说的是测距误差，选第二章的「表2-1」。",
        "The sentence is about ranging errors. Choose Table 2-1.",
        (1.95, 0.80, 0.44),
        (1.65, 0.78, 0.62),
        "accept",
    ),
    Scene(
        "resolved",
        3.6,
        2,
        "核对新旧编号，再一次应用到题注和引用。",
        "Review the mapping, then apply it to captions and references together.",
        ALL,
        (1.18, 0.59, 0.61),
        "apply",
    ),
    Scene(
        "applied",
        2.7,
        3,
        "打开「逐项校对改动」，对照修改前后的文稿。",
        "Open the comparison and step through actual changes.",
        ALL,
        (1.45, 0.69, 0.74),
        "focus",
        "Ctrl + 7",
    ),
    Scene(
        "focus",
        3.9,
        3,
        "上方是原句，下方的手打引用已变成「表2-1」。",
        "The typed reference now says Table 2-1. Compare the two highlights.",
        (1.22, 0.55, 0.52),
        ALL,
        "confirm",
        "Ctrl + Enter",
    ),
    Scene(
        "focus-links",
        3.9,
        3,
        "同一句里，两处 Word 交叉引用分别标出。",
        "Both Word cross-references in this sentence are highlighted.",
        (1.22, 0.57, 0.52),
        ALL,
        "full",
    ),
    Scene(
        "focus-page",
        2.8,
        3,
        "切到整页，检查表题和表格有没有分开。",
        "Check the full pages for a caption separated from its table.",
        ALL,
    ),
    Scene(
        "focus-math",
        3.5,
        3,
        "公式改了编号，根号、求和与上下标也要逐个看。",
        "Check the new number alongside the radical, sum and indices.",
        ALL,
        (1.23, 0.61, 0.51),
    ),
    Scene(
        "focus-text",
        2.9,
        3,
        "分页还没准备好时，也能先看文字差异。",
        "Review the text changes even before pagination finishes.",
        (1.15, 0.51, 0.48),
    ),
    Scene(
        "themes",
        2.7,
        4,
        "六套工作台外观，随时切换。",
        "Choose one of six workspace themes.",
        ALL,
        (),
        "graphite",
        "Ctrl + Shift + T",
    ),
    Scene(
        "themes-dark",
        1.7,
        4,
        "预览石墨，随时恢复原来的外观。",
        "Preview Graphite or go back to the previous theme.",
        dark=True,
    ),
    Scene(
        "studio-dark",
        3.5,
        4,
        "纸张和正文颜色随排版方案。导出时另存副本。",
        "Page colors follow your layout profile. Export a separate copy.",
        ALL,
        (1.5, 0.74, 0.21),
        "export",
        "Ctrl + S",
        True,
    ),
    Scene("studio-dark", 3.4, 0, "试试跨章编号", "Try the built-in numbering exercise.", dark=True),
)


def ease(t):
    t = max(0, min(1, t))
    return t * t * (3 - 2 * t)


def mix(a, b, u):
    return a + (b - a) * u


@lru_cache(80)
def font(px, bold=False, en=False):
    names = QFontDatabase.families()
    order = (
        ("Segoe UI", "Arial")
        if en
        else ("MiSans", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC")
    )
    f = QFont(next((n for n in order if n in names), QGuiApplication.font().family()))
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def typ(p, text, x, y, width, h, size, color, bold=False, en=False, align=CENTER):
    f = font(size, bold, en)
    while size > 16 and QFontMetricsF(f).horizontalAdvance(text) > width - 4:
        size -= 1
        f = font(size, bold, en)
    p.setPen(QColor(color))
    p.setFont(f)
    p.drawText(QRectF(x, y, width, h), align, text)


def rect(p, box, r, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(box, r, r)


@lru_cache(4)
def screen(file):
    im = QImage(file)
    if im.isNull():
        raise ValueError("找不到演示素材 " + file)
    return im.convertToFormat(QImage.Format.Format_RGB32)


def surface(p, frame, image, source, rad=18):
    for i in range(15, 0, -1):
        k = i * 2
        rect(p, frame.adjusted(-k, -k + 11, k, k + 11), k + rad, QColor(13, 47, 90, 1 + (15 - i) // 4))
    rect(p, frame.adjusted(-1, -1, 1, 1), rad + 1, QColor(255, 255, 255, 125))
    mask = QPainterPath()
    mask.addRoundedRect(frame, rad, rad)
    p.save()
    p.setClipPath(mask)
    p.drawImage(frame, image, source)
    p.restore()


def pointer(p, x, y, t):
    p.save()
    p.translate(x, y)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 105, 255, 36))
    p.drawEllipse(QPointF(), 29, 29)
    if t > 0:
        s = 26 + 39 * ease(t)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(15, 118, 255, int(228 * (1 - ease(t)))), 5))
        p.drawEllipse(QPointF(), s, s)
    p.setPen(
        QPen(
            QColor("#FFFFFF"), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        )
    )
    p.setBrush(QColor("#101C33"))
    p.scale(
        1 - 0.15 * math.sin(math.pi * min(1, max(0, t) * 2)),
        1 - 0.15 * math.sin(math.pi * min(1, max(0, t) * 2)),
    )
    path = QPainterPath()
    path.moveTo(0, 0)
    for a, b in ((3, 34), (11, 26), (19, 40), (26, 36), (18, 22), (31, 21)):
        path.lineTo(a, b)
    path.closeSubpath()
    p.drawPath(path)
    p.restore()


def floor_color(dark):
    g = QLinearGradient(0, 30, W * 0.68, H)
    g.setColorAt(0, QColor("#142948" if dark else "#EFF7FF"))
    g.setColorAt(0.6, QColor("#101D32" if dark else "#DCEAFF"))
    g.setColorAt(1, QColor("#0B1828" if dark else "#ECF0FD"))
    return g


class Story:
    def __init__(self, root):
        self.root = root
        self.media = json.loads((root / "frames.json").read_text(encoding="utf8"))
        self.logo = QSvgRenderer(str(ROOT / "studio/resources/logo.svg"))
        self.total = sum(round(s.seconds * FPS) for s in SCENES)

    def frame(self, scene, t, number):
        surface_image = QImage(W, H, QImage.Format.Format_RGB32)
        p = QPainter(surface_image)
        try:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing
                | QPainter.RenderHint.SmoothPixmapTransform
                | QPainter.RenderHint.TextAntialiasing
            )
            p.fillRect(0, 0, W, H, floor_color(scene.dark))
            img = screen(str(self.root / (scene.source + ".png")))
            if scene.section == 0:
                self.cover(p, scene, t, img)
            else:
                self.scene(p, scene, t, img, number)
        finally:
            p.end()
        return surface_image

    def cover(self, p, s, t, img):
        end = s.dark
        title = "#F6FAFF" if end else NAVY
        note = "#B4CBEA" if end else MUTED
        fg = "#7FBDFF" if end else BLUE
        p.save()
        p.translate(104, 0)
        self.logo.render(p, QRectF(0, 161, 90, 90))
        typ(p, "章序 Studio", 118, 158, 480, 90, 52, title, True, align=LEFT)
        typ(p, "WINDOWS   /   " + VERSION, 3, 296, 600, 40, 26, fg, True, True, LEFT)
        typ(p, s.title, 0, 370, 685, 115, 86, title, True, align=LEFT)
        typ(p, s.sub, 4, 506, 680, 65, 38, note, False, True, LEFT)
        if end:
            body = ("打开文档   ›   示例与练习   ›   编号练习", "github.com/angery1/zhangxu-studio")
        else:
            body = ("为 Word 科研论文和工程报告排版", "Local layout and review for Word reports")
        typ(p, body[0], 4, 683, 720, 60, 34, title, True, align=LEFT)
        typ(p, body[1], 4, 743, 690, 60, 30, note, False, True, LEFT)
        p.restore()
        prog = ease(t)
        if end:
            width = 1260 - 60 * prog
            bounds = QRectF(842, 540 - width * 0.3, width, width * 0.6)
            source = QRectF(img.rect())
        else:
            # 两个节选来自同一帧的图形列表和检查器，保持原始宽高比。
            media = QRectF(
                img.width() * 0.145, img.height() * 0.071, img.width() * 0.549, img.height() * 0.791
            )
            pane = QRectF(817 - 18 * prog, 127, 864, 864 * media.height() / media.width())
            surface(p, pane, img, media, 26)
            source = QRectF(
                img.width() * 0.697, img.height() * 0.072, img.width() * 0.302, img.height() * 0.577
            )
            width = 566 + 14 * prog
            bounds = QRectF(1270, 313, width, width * source.height() / source.width())
        surface(p, bounds, img, source, 31)

    def scene(self, p, s, t, img, number):
        light = "#F6FAFF" if s.dark else NAVY
        accent = "#98C9FF" if s.dark else BLUE
        sub = "#BAD2F1" if s.dark else MUTED
        self.logo.render(p, QRectF(71, 18, 44, 44))
        typ(p, "章序 Studio", 130, 12, 320, 54, 30, light, True, align=LEFT)
        for j, (cn, en) in enumerate(SECTIONS[1:], 1):
            cur = s.section == j
            x = 498 + (j - 1) * 236
            if cur:
                rect(p, QRectF(x, 17, 215, 47), 23, "#124274" if s.dark else "#FFFFFF")
            typ(p, cn + "   " + en, x, 17, 215, 47, 20, accent if cur else sub, cur)
        if s.key:
            f = font(23, True, True)
            width = QFontMetricsF(f).horizontalAdvance(s.key) + 54
            rect(p, QRectF(1840 - width, 16, width, 48), 12, light)
            typ(p, s.key, 1840 - width, 16, width, 48, 23, "#0B1F38" if s.dark else "#FFFFFF", True, True)
        else:
            typ(p, VERSION, 1600, 15, 240, 50, 23, sub, True, True, RIGHT)
        a = ease((t - 0.06) / 0.68)
        zoom, cx, cy = (mix(k, j, a) for k, j in zip(s.start, s.stop or s.start))
        view_h = 818
        aspect = img.width() / img.height()
        aspect = mix(aspect, max(aspect, 1.945), ease((zoom - 1) / 0.28))
        sw = img.width() / zoom
        sh = sw / aspect
        ox = max(0, min(img.width() - sw, img.width() * cx - sw / 2))
        oy = max(0, min(img.height() - sh, img.height() * cy - sh / 2))
        vw = aspect * view_h
        view = QRectF((W - vw) / 2, 86, vw, view_h)
        surface(p, view, img, QRectF(ox, oy, sw, sh))
        if s.target and t > 0.39:
            u, v = self.media[s.source]["points"][s.target]
            x = view.x() + vw * (u * img.width() - ox) / sw
            y = view.y() + view_h * (v * img.height() - oy) / sh
            move = ease((t - 0.39) / 0.37)
            x += (-1 if u > 0.5 else 1) * 147 * (1 - move)
            y += (-1 if v > 0.5 else 1) * 66 * (1 - move)
            p.setOpacity(ease((t - 0.39) * 9))
            pointer(p, x, y, (t - 0.77) / 0.23)
            p.setOpacity(1)
        typ(p, s.title, 64, 923, W - 128, 63, 40, light, True)
        typ(p, s.sub, 84, 982, W - 168, 52, 30, sub, False, True)
        rect(p, QRectF(73, 1056, W - 146, 6), 3, "#233C5D" if s.dark else "#C6D6EF")
        rect(p, QRectF(73, 1056, (W - 146) * (number + 1) / self.total, 6), 3, accent)


def render(story, path, stills=False):
    if path.exists():
        raise FileExistsError("请指定新的输出位置。")
    if stills:
        path.mkdir(parents=True)
    else:
        import imageio_ffmpeg

        pipe = subprocess.Popen(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-v",
                "error",
                "-n",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgra",
                "-s",
                f"{W}x{H}",
                "-r",
                str(FPS),
                "-i",
                "pipe:0",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "5",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(path),
            ],
            stdin=subprocess.PIPE,
        )
    number = 0
    previous = None
    try:
        for index, scene in enumerate(SCENES):
            length = round(scene.seconds * FPS)
            print(f"{index + 1:02d}   {number / FPS:5.1f}s   {scene.source}", flush=True)
            if stills:
                im = story.frame(scene, 0.82, number + round(length * 0.82))
                im.save(str(path / f"{index + 1:02d}.png"))
            else:
                for i in range(length):
                    im = story.frame(scene, i / (length - 1), number + i)
                    if i < 5 and previous is not None:
                        p = QPainter(im)
                        p.setOpacity(1 - ease((i + 1) / 6))
                        p.drawImage(0, 0, previous)
                        p.end()
                    data = im.constBits()
                    data.setsize(im.sizeInBytes())
                    pipe.stdin.write(memoryview(data))
                previous = im
            number += length
    finally:
        if not stills:
            pipe.stdin.close()
            if pipe.wait() != 0:
                raise RuntimeError("视频编码失败。")
    print(f"{number} frames   {number / FPS:.2f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("frames", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--stills", action="store_true", help="只输出各场景的预览帧，指定新文件夹")
    args = ap.parse_args()
    app = QGuiApplication([])
    render(Story(args.frames), args.output, args.stills)
    app.quit()


if __name__ == "__main__":
    main()
