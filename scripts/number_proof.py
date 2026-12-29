"""组合只读 Word 分页及其编号框，输出可放大的中英文对照 PDF。

用法：python scripts/number_proof.py OUTPUT.pdf --font NotoSansSC-VF.ttf
附加依赖为 reportlab、fonttools 和 pymupdf。只接受内置练习稿的两份实际分页。
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import sys

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
import pymupdf as pdf
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont as ReportFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio import VERSION

ASSETS = ROOT / "studio" / "resources"
WIDTH = 1260
PAD = 36
GUTTER = 24
PAPER = (WIDTH - 2 * PAD - GUTTER) / 2
OFFSET = 136
DARK = "#102543"
MUTED = "#475D77"
COLORS = ("#005BC9", "#00745C")
LABELS = ("原稿    /    ORIGINAL", "重排编号与引用    /    RENUMBERED")
SCENES = (
    (
        "第一章的图、表和公式从 1 开始",
        "Chapter 1 starts three separate sequences",
        "看图题、下一段的手打图号、独立公式和第一张表。",
        "Compare the figure caption, typed reference, equation label and first table.",
        4,
    ),
    (
        "两章都有表1，正文引用哪一张？",
        "Two tables share the same original number",
        "手打引用选第二章的测距误差表。下一句的图号与表号由各自的 Word 书签定位。",
        "The typed reference points to the ranging errors. The next sentence follows two Word bookmarks.",
        8,
    ),
    (
        "横向页的续表沿用主表号",
        "The continuation keeps its parent table number",
        "核对续表2-1、正文中的式（2-2）和表2-2，再看右侧的式（2-3）。",
        "Check the continued table, the two references below it and the final equation number.",
        4,
    ),
)
_PATTERN = re.compile(r"(?:续?[图表]\s*\d+(?:-\d+)?|式?[（(]\d+(?:-\d+)?[)）])")


def highlights(page):
    result = []
    for block in page.get_text("rawdict", flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES)["blocks"]:
        for line in block.get("lines", ()):
            chars = [c for span in line["spans"] for c in span["chars"]]
            text = "".join(c["c"] for c in chars)
            for m in _PATTERN.finditer(text):
                rect = pdf.Rect()
                for c in chars[m.start() : m.end()]:
                    rect.include_rect(c["bbox"])
                result.append((m[0], rect))
    return result


def fonts(path):
    # 只嵌入这三页边注所需的字形。原文的字体及矢量对象随原始 PDF 页面一起置入。
    vocabulary = (
        "".join(str(s) for s in SCENES)
        + "".join(LABELS)
        + "章序 Studio 处改动CHANGES0123456789. / ·  +  CtrlEnter"
    )
    f = TTFont(path)
    s = subset.Subsetter()
    s.populate(text=vocabulary)
    s.subset(f)
    for name, weight in (("Book", 450), ("BoldSC", 700)):
        out = BytesIO()
        face = instantiateVariableFont(f, {"wght": weight}, inplace=False) if "fvar" in f else f
        face.save(out)
        out.seek(0)
        pdfmetrics.registerFont(ReportFont(name, out))
    f.close()


def layout(sources):
    stream = BytesIO()
    c = canvas.Canvas(stream, pagesize=(WIDTH, 1080), invariant=1)
    c.setTitle("章序 Studio · Chapter numbering")
    c.setAuthor("ZhangXu Studio")
    rects = []
    for i, (cn, en, caption, explanation, count) in enumerate(SCENES):
        paper_h = PAPER * float(sources[0][i].rect.height) / float(sources[0][i].rect.width)
        page_h = OFFSET + paper_h + 82
        c.setPageSize((WIDTH, page_h))
        c.setFillColorRGB(0.956, 0.970, 0.989)
        c.rect(0, 0, WIDTH, page_h, stroke=0, fill=1)

        def text(value, x, top, size, tone=DARK, bold=False, right=False):
            c.setFillColor(tone)
            c.setFont("BoldSC" if bold else "Book", size)
            (c.drawRightString if right else c.drawString)(x, page_h - top, value)

        text("章序 Studio   /   " + VERSION, PAD, 32, 14, COLORS[0], True)
        text(f"0{i + 1}   /   03", WIDTH - PAD, 32, 15, MUTED, True, True)
        text(cn, PAD, 72, 29, DARK, True)
        text(en, WIDTH - PAD, 71, 18, MUTED, right=True)
        pair = []
        for side in range(2):
            x = PAD + side * (PAPER + GUTTER)
            color = COLORS[side]
            c.setFillColor(color)
            c.circle(x + 6, page_h - 111, 5, stroke=0, fill=1)
            text(LABELS[side], x + 21, 116, 15, color, True)
            if side:
                text(f"{count} 处改动   /   {count} CHANGES", x + PAPER, 116, 13, color, False, True)
            c.setFillColorRGB(1, 1, 1)
            c.setStrokeColorRGB(0.82, 0.86, 0.92)
            c.setLineWidth(0.9)
            c.rect(x - 0.8, page_h - OFFSET - paper_h - 0.8, PAPER + 1.6, paper_h + 1.6, fill=1, stroke=1)
            pair.append(pdf.Rect(x, OFFSET, x + PAPER, OFFSET + paper_h))
        rects.append(pair)
        text(caption, PAD, page_h - 46, 15, DARK, True)
        text(explanation, PAD, page_h - 22, 13, MUTED)
        c.showPage()
    c.save()
    return pdf.open(stream=stream.getvalue(), filetype="pdf"), rects


def generate(dest, font):
    if dest.exists():
        raise FileExistsError(dest)
    checks = json.loads((ASSETS / "renumber.json").read_text("utf8"))
    sources = []
    for suffix in ("before", "after"):
        name = "renumber-" + suffix + ".pdf"
        payload = (ASSETS / name).read_bytes()
        if hashlib.sha256(payload).hexdigest() != checks[name]:
            raise ValueError(name)
        sources.append(pdf.open(stream=payload, filetype="pdf"))
    fonts(font)
    doc, rects = layout(sources)
    for i, scene in enumerate(SCENES):
        page = doc[i]
        for j, src in enumerate(sources):
            rect = rects[i][j]
            scale = rect.width / src[i].rect.width
            marks = highlights(src[i])
            if len(marks) != scene[-1]:
                raise ValueError((i, j, [z[0] for z in marks]))
            page.show_pdf_page(rect, src, i, keep_proportion=True)
            color = pdf.sRGB_to_pdf(int(COLORS[j][1:], 16))
            for _, area in marks:
                frame = pdf.Rect(*(x * scale for x in area)) + (rect.x0, rect.y0, rect.x0, rect.y0)
                frame = frame + (-1.8, -0.7, 1.8, 0.7)
                page.draw_rect(
                    frame, color=color, fill=color, width=1.12, fill_opacity=0.07, overlay=True, radius=0.20
                )
    doc.set_toc([[1, row[0], i + 1] for i, row in enumerate(SCENES)])
    doc.save(dest, deflate=True, garbage=4, no_new_id=True)
    doc.close()
    for source in sources:
        source.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--font",
        type=Path,
        default=Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "NotoSansSC-VF.ttf",
    )
    args = p.parse_args()
    generate(args.output, args.font)
