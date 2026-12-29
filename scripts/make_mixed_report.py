"""从零生成一份无标题样式的短工程稿。数据和图形全部为合成示例。"""

from __future__ import annotations
import argparse
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.shared import Pt, Mm
from lxml import etree as ET

WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
DML = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
VML = "{urn:schemas-microsoft-com:vml}"
OLE = "{urn:schemas-microsoft-com:office:office}"
ASVG = "{http://schemas.microsoft.com/office/drawing/2016/SVG/main}"


def formula(tex):
    from matplotlib.mathtext import math_to_image

    stream = BytesIO()
    math_to_image("$" + tex + "$", stream, dpi=420, format="png", color="#000000")
    stream.seek(0)
    return stream


def graph():
    from PIL import Image, ImageDraw, ImageFont
    import math
    from matplotlib.font_manager import findfont

    f = ImageFont.truetype(findfont("DejaVu Sans"), 23)
    im = Image.new("RGB", (800, 330), "white")
    d = ImageDraw.Draw(im)
    d.line([(60, 16), (60, 285), (780, 285)], "black", 3)
    for y in (50, 125, 200):
        d.line([(61, y), (776, y)], "#dedede", 1)
    for value in range(0, 101, 20):
        x = 60 + 7 * value
        d.line([(x, 285), (x, 292)], "black", 2)
        d.text((x, 293), str(value), "black", font=f, anchor="mt")

    def wave(x):
        return math.cos(0.21 * x) * math.exp(-x / 38)

    d.line([(60 + x, 154 - 120 * wave(x / 7)) for x in range(710)], "black", 5)
    d.text((785, 16), "e(t)  /  ms", "black", font=f, anchor="rt")
    buf = BytesIO()
    im.save(buf, format="PNG")
    buf.seek(0)
    return buf


def floating(p, kind="wrapSquare", behind=False):
    t = p.add_run().add_picture(graph(), width=Mm(44))._inline
    t.tag = WP + "anchor"
    t.attrib.update(
        dict(
            distT="0",
            distB="0",
            distL="114300",
            distR="0",
            simplePos="0",
            relativeHeight="251658240",
            behindDoc=str(int(behind)),
            locked="0",
            layoutInCell="1",
            allowOverlap="1",
        )
    )
    t.insert(0, ET.Element(WP + "simplePos", x="0", y="0"))
    h = ET.Element(WP + "positionH", relativeFrom="column")
    ET.SubElement(h, WP + "align").text = "right"
    t.insert(1, h)
    v = ET.Element(WP + "positionV", relativeFrom="paragraph")
    ET.SubElement(v, WP + "posOffset").text = "0"
    t.insert(2, v)
    wrap = ET.Element(WP + kind)
    if kind in ("wrapSquare", "wrapThrough", "wrapTight"):
        wrap.set("wrapText", "bothSides")
        if kind != "wrapSquare":
            polygon = ET.SubElement(wrap, WP + "wrapPolygon", edited="0")
            for i, (x, y) in enumerate(((0, 0), (0, 21600), (21600, 21600), (21600, 0), (0, 0))):
                ET.SubElement(polygon, WP + ("lineTo" if i else "start"), x=str(x), y=str(y))
    t.insert(4, wrap)
    return t


def vector(p):
    raw = b'<svg width="800" height="330" viewBox="0 0 800 330" xmlns="http://www.w3.org/2000/svg"><path d="M60 16V285 H780" fill="none" stroke="black" stroke-width="3"/><path d="M60 34 C118 32 110 240 165 236 S220 90 265 101 S328 199 373 190 S437 120 490 130 S560 173 611 166 S693 137 764 154" fill="none" stroke="black" stroke-width="5"/></svg>'
    # Word 2016 兼容用的位图和 SVG 只代表一个图形。
    from PyQt6.QtCore import QByteArray, QBuffer, QIODevice
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    rgba = QImage(800, 330, QImage.Format.Format_RGB32)
    rgba.fill(0xFFFFFF)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    # 无 QApplication 的批量生成也能运行，字体信息由图题提供。
    painter = QPainter(rgba)
    QSvgRenderer(QByteArray(raw)).render(painter)
    painter.end()
    rgba.save(buf, "PNG")
    t = p.add_run().add_picture(BytesIO(bytes(buf.data())), width=Mm(82))._inline
    part = Part(PackURI("/word/media/residual.svg"), "image/svg+xml", raw, p.part.package)
    svg = p.part.relate_to(part, REL + "image")
    blip = t.find(".//" + DML + "blip")
    ext = ET.SubElement(
        ET.SubElement(blip, DML + "extLst"), DML + "ext", uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
    )
    ET.SubElement(ext, ASVG + "svgBlip", nsmap={"asvg": ASVG[1:-1]}).set(qn("r:embed"), svg)


def pdf_object(p):
    """静态 PDF 文件和图形预览。生成和识别过程不需要 Acrobat。"""
    import fitz

    preview = graph()
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=165)
        page.insert_image(page.rect, stream=preview.getvalue())
        pdf = doc.tobytes(garbage=4, deflate=True, no_new_id=True)
    rid, _ = p.part.get_or_add_image(preview)
    file = Part(PackURI("/word/embeddings/residual.pdf"), "application/pdf", pdf, p.part.package)
    payload = p.part.relate_to(file, REL + "package")
    obj = ET.SubElement(p.add_run()._r, qn("w:object"), nsmap={"v": VML[1:-1], "o": OLE[1:-1]})
    shape = ET.SubElement(
        obj,
        VML + "shape",
        id="_x0000_i1089",
        style="width:128pt;height:52.8pt",
        coordsize="21600,21600",
        path="m,l,21600r21600,l21600,xe",
        stroked="f",
    )
    ET.SubElement(shape, VML + "imagedata").set(qn("r:id"), rid)
    data = ET.SubElement(
        obj,
        OLE + "OLEObject",
        Type="Embed",
        ProgID="AcroExch.Document.DC",
        ShapeID="_x0000_i1089",
        DrawAspect="Content",
        ObjectID="_1693324192",
    )
    data.set(qn("r:id"), payload)


def make_mixed_report(path, with_pdf=True):
    d = Document()
    d.core_properties.author = "ZhangXu Studio"
    d.core_properties.title = "采样时差与收敛检查"
    d.core_properties.comments = "Simulated data"
    normal = d.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    section = d.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(26)
    section.top_margin = section.bottom_margin = Mm(24)
    p = d.add_paragraph
    p("一 采样时差与收敛检查")
    p("1.1 记录窗口")
    p("本例使用计算生成的时差序列。每轮保留原始峰值，分别检查单次跳变、记录间隙和稳定区间的均值。")
    p("1.1 GHz 参考频率")
    p("1.1.1时标约定")
    a = p("记录开始时刻记为 ")
    a.add_run().add_picture(formula(r"\alpha"), width=Pt(8))
    a.add_run("，结束时刻记为 ")
    a.add_run().add_picture(formula(r"\beta"), height=Pt(11))
    a.add_run("。两个时标采用同一单位。")
    p("１．１．１．１　偏移估计")
    a = p("把相邻时标的差值 ")
    a.add_run().add_picture(formula(r"\Delta t=t_k-t_{k-1}"), height=Pt(12))
    a.add_run(" 代入递推式，每轮记录一次结果。")
    p("1 . 1 . 1 . 1 . 1 归一化方法")
    p("以首个有效样本为参考，后续样本按式（1）计算标准化残差。")
    a = p()
    a.alignment = WD_ALIGN_PARAGRAPH.CENTER
    a.add_run().add_picture(
        formula(r"\varepsilon_k=\frac{t_k-\bar{t}}{\sqrt{\frac{1}{n}\sum_{i=1}^{n}(t_i-\bar{t})^2}}"),
        height=Pt(44),
    )
    a.add_run("\t（1）")
    p("1.1.1.1.1.1 边界与复核")
    a = p("若方差为零则保留原值。下式使用有效样本数计算均值。")
    a = p()
    a.alignment = WD_ALIGN_PARAGRAPH.CENTER
    a.add_run().add_picture(formula(r"\bar{t}=\frac{1}{n}\sum_{i=1}^{n} t_i\,,\qquad n>0"), height=Pt(28))
    p("二、记录回放与比对").paragraph_format.page_break_before = True
    p("2.1 矢量插图")
    a = p()
    a.alignment = WD_ALIGN_PARAGRAPH.CENTER
    vector(a)
    p("图 1  归一化时差变化趋势")
    a = p(
        "缩略图与正文采用四周型环绕。记录起点附近的偏差较大，随采集持续时间增加而逐步收敛。图形的锚点与所在段绑定。"
    )
    floating(a)
    p("记录后半段分成连续的五个区间，每个区间分别统计均值和最大偏差，用来验证收敛趋势。")
    p("2.2 结果判定")
    p("1、复核时间戳")
    p("2、核对原始记录")
    if with_pdf:
        p("附带一份静态 PDF，便于比较原始曲线和矢量简图。")
        a = p()
        a.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pdf_object(a)
    p("表 1  末段时差统计")
    t = d.add_table(rows=3, cols=3)
    t.style = "Table Grid"
    for cell, txt in zip(t._cells, ("区间", "有效样本", "均值（ms）", "A", "48", "0.021", "B", "50", "0.016")):
        cell.text = txt
    p("所有曲线和数值均为演示数据。")
    with Path(path).open("xb") as stream:
        d.save(stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--no-pdf", action="store_true")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    make_mixed_report(args.output, not args.no_pdf)
