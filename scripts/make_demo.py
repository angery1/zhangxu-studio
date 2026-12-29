"""构造中文工程样稿。仅开发时依赖绘图库、MathML 转换器和 Office。"""

from pathlib import Path
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import argparse
import json
import sys
import shutil
import hashlib

import xlsxwriter
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
import numpy as np
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.shared import Pt, Cm, RGBColor
from docx.enum.table import WD_TABLE_ALIGNMENT
from latex2mathml.converter import convert
from lxml import etree as ET

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from studio.formatter import format_document
from studio.presets import preset, ENGINEERING, LIGHT, DEFAULT, ENGINEERING_MATH
from studio.proof import make_job, run_job
from studio.docxio import W, R, WP, C, digest

ASSETS = BASE / "studio" / "resources"
MML = Path(r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL")
XFORM = ET.XSLT(ET.parse(str(MML)))
GRAY, BLUE = "000000", "203557"
CENTER, RIGHT = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT


def math(tex):
    return XFORM(ET.fromstring(convert(tex).encode("utf8"))).getroot()


def font(run, size=11, cn="宋体", bold=False, color="000000", en="Times New Roman"):
    run.font.size = Pt(size)
    run.bold = bold
    run.font.name = en
    run._r.get_or_add_rPr().rFonts.set(W + "eastAsia", cn)
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def prop(element, tag, **attrs):
    e = OxmlElement("w:" + tag)
    for k, v in attrs.items():
        e.set(W + k, str(v))
    element.append(e)
    return e


def field(p, code, visible, size=10):
    prop(p.add_run()._r, "fldChar", fldCharType="begin")
    instr = prop(p.add_run()._r, "instrText")
    instr.text = " " + code + " "
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    prop(p.add_run()._r, "fldChar", fldCharType="separate")
    font(p.add_run(visible), size)
    prop(p.add_run()._r, "fldChar", fldCharType="end")


def chart():
    buf = BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    sh = wb.add_worksheet("Data")
    sh.write_row(0, 0, ["站点", "单星", "协同"])
    for i, row in enumerate([["A", 42, 66], ["B", 53, 84], ["C", 48, 79], ["D", 39, 64], ["E", 57, 87]], 1):
        sh.write_row(i, 0, row)
    ch = wb.add_chart({"type": "column"})
    for column, color in [(1, "#A7B9D6"), (2, "#4867C8")]:
        ch.add_series(
            {
                "name": ["Data", 0, column],
                "categories": ["Data", 1, 0, 5, 0],
                "values": ["Data", 1, column, 5, column],
                "fill": {"color": color},
                "border": {"none": True},
                "gap": 75,
            }
        )
    ch.set_chartarea({"border": {"none": True}})
    ch.set_legend({"position": "top", "font": {"size": 9}})
    ch.set_y_axis(
        {
            "min": 0,
            "max": 100,
            "major_unit": 25,
            "num_font": {"size": 9},
            "num_format": '0"%"',
            "major_gridlines": {"visible": True, "line": {"color": "#E6EBF4"}},
        }
    )
    ch.set_x_axis({"num_font": {"size": 9}})
    sh.insert_chart("G1", ch)
    wb.close()
    data = buf.getvalue()
    root = ET.fromstring(ZipFile(BytesIO(data)).read("xl/charts/chart1.xml"))
    for axis in root.iter(C + "catAx", C + "valAx"):
        axis.insert(2, ET.Element(C + "delete", val="0"))
    settings = root.find(C + "printSettings")
    if settings is not None:
        root.remove(settings)
    ext = ET.SubElement(root, C + "externalData", {R + "id": "rId1"})
    ET.SubElement(ext, C + "autoUpdate", val="0")
    return ET.tostring(root, xml_declaration=True, encoding="UTF-8"), data


def graph():
    """三条合成的仰角曲线。"""
    buf = BytesIO()
    fig, ax = plt.subplots(figsize=(6.48, 2.10), dpi=240)
    fig.subplots_adjust(left=0.079, right=0.975, top=0.79, bottom=0.21)
    f = FontProperties(fname=r"C:\Windows\Fonts\msyh.ttc", size=8)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_facecolor("#F7F9FD")
    ax.grid(axis="y", color="#DFE5F1", lw=0.6)
    ax.axvspan(-25, 50, color="#DCE6FE", alpha=0.9)
    ax.set_xlim(-180, 180)
    ax.set_ylim(0, 90)
    ax.set_yticks(range(0, 91, 30), ["0°", "30°", "60°", "90°"])
    ax.tick_params(axis="both", labelsize=8, length=0, pad=5, colors="#5B677F")
    ax.set_xticks(range(-180, 181, 60))
    ax.text(-180, 105, "卫星仰角", fontproperties=f, color="#263859", va="center")
    ax.text(180, -20, "t / s", fontsize=8, color="#5B677F", va="center", ha="right")
    t = np.linspace(-180, 180, 240)
    for name, peak, offset, span, clr in (
        ("Sat A", 69, -76, 78, "#1D9B91"),
        ("Sat B", 82, 6, 69, "#425DCD"),
        ("Sat C", 56, 96, 74, "#DB8338"),
    ):
        v = peak * np.exp(-(((t - offset) / span) ** 2))
        ax.plot(t, v, lw=1.8, color=clr, label=name, solid_capstyle="round")
        ax.scatter([offset], [peak], s=15, zorder=5, c=clr, edgecolors="white", linewidths=0.8)
    ax.legend(
        frameon=False,
        ncol=3,
        loc="upper right",
        bbox_to_anchor=(1.015, 1.31),
        fontsize=8,
        labelcolor="#344460",
        handlelength=1.6,
        handletextpad=0.4,
        columnspacing=1.6,
    )
    fig.savefig(buf, format="png", facecolor="#FFFFFF")
    plt.close(fig)
    buf.seek(0)
    return buf


def add_chart(doc):
    p = doc.add_paragraph()
    p.alignment = CENTER
    drawing = OxmlElement("w:drawing")
    inline = OxmlElement("wp:inline")
    ET.SubElement(inline, WP + "extent", cx=str(int(Cm(14.7))), cy=str(int(Cm(5))))
    ET.SubElement(inline, WP + "docPr", id="22", name="站点可见率对比")
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    g = ET.SubElement(inline, a + "graphic")
    data = ET.SubElement(g, a + "graphicData", uri=C[1:-1])
    ET.SubElement(data, C + "chart", {R + "id": "rIdSampleChart"}, nsmap={"c": C[1:-1]})
    drawing.append(inline)
    p.add_run()._r.append(drawing)


def package(doc, path):
    src = BytesIO()
    doc.save(src)
    c, xlsx = chart()
    ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    typ = R[1:-1] + "/"
    with ZipFile(src) as old, ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        for name in old.namelist():
            data = old.read(name)
            if name == "[Content_Types].xml":
                types = ET.fromstring(data)
                n = "{http://schemas.openxmlformats.org/package/2006/content-types}"
                ET.SubElement(
                    types,
                    n + "Override",
                    PartName="/word/charts/chart1.xml",
                    ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                )
                ET.SubElement(
                    types,
                    n + "Override",
                    PartName="/word/embeddings/Sample.xlsx",
                    ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
                data = ET.tostring(types, encoding="utf-8", xml_declaration=True)
            elif name == "word/_rels/document.xml.rels":
                rels = ET.fromstring(data)
                ET.SubElement(
                    rels,
                    ns + "Relationship",
                    Id="rIdSampleChart",
                    Type=typ + "chart",
                    Target="charts/chart1.xml",
                )
                data = ET.tostring(rels, encoding="utf-8", xml_declaration=True)
            z.writestr(name, data)
        z.writestr("word/charts/chart1.xml", c)
        z.writestr("word/embeddings/Sample.xlsx", xlsx)
        rels = ET.Element(ns + "Relationships", nsmap={None: ns[1:-1]})
        ET.SubElement(
            rels, ns + "Relationship", Id="rId1", Type=typ + "package", Target="../embeddings/Sample.xlsx"
        )
        z.writestr(
            "word/charts/_rels/chart1.xml.rels", ET.tostring(rels, encoding="utf-8", xml_declaration=True)
        )


def make(path):
    doc = Document()
    # 演示稿的页眉和标题无主题装饰，便于核对纯黑打印版。
    title_props = doc.styles["Title"].element.find(W + "pPr")
    if title_props is not None:
        for border in title_props.findall(W + "pBdr"):
            title_props.remove(border)
    doc.core_properties.author = "章序 Studio"
    doc.core_properties.title = "低轨星座协同观测研究 · 排版示例"
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.top_margin, s.bottom_margin = Cm(2.35), Cm(2.05)
    s.left_margin, s.right_margin = Cm(2.6), Cm(2.6)
    s.header_distance, s.footer_distance = Cm(1.22), Cm(1.03)
    header = s.header.paragraphs[0]
    header.style = "Normal"
    header.paragraph_format.tab_stops.add_tab_stop(Cm(15.8), WD_TAB_ALIGNMENT.RIGHT)
    font(header.add_run("研究样稿    /    低轨卫星通信"), 9, "微软雅黑", False, GRAY, "Calibri")
    font(header.add_run("\tORBITAL RESEARCH"), 9, "微软雅黑", True, "000000", "Calibri")
    prop(prop(header._p.get_or_add_pPr(), "pBdr"), "bottom", val="single", sz=7, space=5, color="909090")
    footer = s.footer.paragraphs[0]
    footer.style = "Normal"
    footer.paragraph_format.tab_stops.add_tab_stop(Cm(15.8), WD_TAB_ALIGNMENT.RIGHT)
    font(footer.add_run("章序 Studio    ·    数据仅供排版演示"), 8, "微软雅黑", False, GRAY, "Calibri")
    footer.add_run("\t")
    field(footer, "PAGE", "1", 9)

    def para(text="", size=11, cn="宋体", style=None, align=None, bold=False, color="212B3B", line=1.12):
        p = doc.add_paragraph(style=style)
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(2), Pt(5)
        p.paragraph_format.line_spacing = line
        if align is not None:
            p.alignment = align
        if text:
            font(p.add_run(text), size, cn, bold, color, "Calibri")
        return p

    def h(t, level=1, size=12, cn="宋体", **kw):
        return para(t, size, cn, f"Heading {level}", bold=level % 2 == 0, color=BLUE, **kw)

    def displayed(tex, num):
        p = para()
        p.paragraph_format.tab_stops.add_tab_stop(Cm(7.9), WD_TAB_ALIGNMENT.CENTER)
        p.paragraph_format.tab_stops.add_tab_stop(Cm(15.6), WD_TAB_ALIGNMENT.RIGHT)
        p.paragraph_format.space_after = Pt(7)
        p.add_run("\t")
        p._p.append(math(tex))
        p.add_run("\t")
        font(p.add_run(f"({num})"), 11)

    para("低轨星座协同观测方法研究", 16, "宋体", "Title", bold=False, color="132343")
    para("摘要", 11, "楷体", bold=True)
    para(
        "针对低轨卫星过境时间短、单星观测易中断的问题，本文以三颗卫星为例，建立基于仰角和时间窗口的协同观测模型，分析站点可见性及多星联合观测的影响。",
        11,
        "微软雅黑",
    )
    para("关键词：低轨星座；协同观测；可见时间窗；仰角", 10, "宋体", bold=True)
    h("1  协同观测模型", 1, 13, "楷体")
    h("1.1  星地链路几何关系", 2, 11, "宋体")
    p = para("设第 ", 11)
    p._p.append(math("i"))
    font(p.add_run(" 颗卫星在地心坐标系中的位置为 "), 11)
    p._p.append(math(r"\mathbf{r}_i(t)"))
    font(p.add_run("，地面站位置为 "), 11)
    p._p.append(math(r"\mathbf{r}_g"))
    font(p.add_run("。卫星与地面站之间的瞬时斜距可写为"), 11)
    displayed(
        r"d_i(t)=\left\|\mathbf{r}_i(t)-\mathbf{r}_g\right\|_2=\sqrt{\sum_{k=1}^{3}(r_{i,k}(t)-r_{g,k})^2}",
        "1",
    )
    para(
        "在同一时间基准下比较不同卫星的仰角曲线。图 1 给出三颗卫星先后过境的示意，蓝色阴影标出用于联合分析的观测区间。",
        11,
        "宋体",
    )
    fig = para()
    fig.alignment = CENTER
    fig.add_run().add_picture(graph(), width=Cm(15.7))
    p = para()
    prop(p._p, "bookmarkStart", id="12", name="FigOrbit")
    font(p.add_run("图 "), 10)
    field(p, r"SEQ 图 \* ARABIC", "1", 10)
    prop(p._p, "bookmarkEnd", id="12")
    font(p.add_run("   三颗卫星的仰角变化与联合观测区间"), 11, "楷体")
    h("1.2  观测窗口选取", 2, 10)
    para(
        "根据任务的最低仰角要求筛选可用卫星，记录每个采样时刻满足条件的卫星数量。对于窗口边缘的短时波动，保留原始时间戳以便复核。",
        10,
        "楷体",
    )
    doc.add_page_break()
    h("2  多星观测与参数估计", 1, 14)
    h("2.1  观测方程", 2, 11, "楷体")
    para(
        "将多颗卫星的测量结果按照时间戳对齐，使用统一坐标系描述待估参数。在每个采样时刻，保留对应的可见卫星集合与观测向量。"
    )
    displayed(
        r"\mathbf{y}(t)=\mathbf{H}(t)\mathbf{x}(t)+\mathbf{n}(t),\qquad \mathbf{n}(t)\sim\mathcal{N}(\mathbf{0},\mathbf{R})",
        "2",
    )
    h("2.1.1  观测矩阵构造", 3)
    para(
        "将每一颗可见卫星的视线方向作为一行。若可用观测数量不足，则将本次采样标记为缺测，不以零值参与后续运算。",
        10,
        "微软雅黑",
    )
    h("2.1.1.1  权重分配", 4, 11)
    para(
        "在独立噪声假设下，按观测方差的倒数确定各行权重。下式给出加权最小二乘估计的形式，适用于法矩阵可逆的情形。"
    )
    tbl = doc.add_table(rows=1, cols=3)
    tbl.autofit = False
    for i, width in enumerate([1.45, 12.8, 1.55]):
        tbl.columns[i].width = Cm(width)
        tbl.cell(0, i).width = Cm(width)
    p = tbl.cell(0, 1).paragraphs[0]
    p.alignment = CENTER
    p._p.append(
        math(
            r"\hat{\mathbf{x}}=(\mathbf{H}^{\mathsf T}\mathbf{R}^{-1}\mathbf{H})^{-1}\mathbf{H}^{\mathsf T}\mathbf{R}^{-1}\mathbf{y}"
        )
    )
    p = tbl.cell(0, 2).paragraphs[0]
    p.alignment = RIGHT
    font(p.add_run("(3)"))
    h("2.1.1.1.1  边界样本处理", 5, 10)
    para("检查接入和离开观测窗口的两个时刻。将窗口外的样本设置为缺测，避免滞后观测对联合估计造成干扰。")
    para("2.1.1.1.1.1  缺测标记", 11, "楷体")
    para("缺测时刻仅保留时间戳和原因。结果表同时记录有效采样数量，便于区分观测缺失和估计误差。")
    para("表 1   不同观测站点的采样配置", 11, "微软雅黑")
    data = [
        ("地面站", "采样周期 / s", "最低仰角", "卫星数"),
        ("站点 A", "1.0", "10°", "3"),
        ("站点 B", "0.5", "15°", "4"),
        ("站点 C", "2.0", "20°", "3"),
    ]
    tbl = doc.add_table(rows=len(data), cols=4)
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(data):
        for j, t in enumerate(row):
            p = tbl.cell(i, j).paragraphs[0]
            p.alignment = CENTER
            font(p.add_run(t), 9 if i else 10, "微软雅黑", not i)
            if not i:
                prop(tbl.cell(i, j)._tc.get_or_add_tcPr(), "shd", fill="F0F0F0")
    doc.add_page_break()
    h("3  观测结果与讨论", 1)
    h("3.1  站点可见性对比", 2, 11)
    p = para("以 ")
    field(p, r"REF FigOrbit \h", "图 1")
    font(
        p.add_run(
            " 的时间窗为例，分别计算单星与协同条件下的可见时间占比。下图使用合成数据演示站点间的比较方法。"
        )
    )
    add_chart(doc)
    para("图 2   五个地面站的可见时间占比（模拟数据）", 11, "楷体", align=RIGHT)
    para("图 2 显示了五个站点的模拟观测结果。各站点的可见时间占比受仰角门限、卫星数量与观测窗口共同影响。")
    h("3.2  误差统计", 2, 12)
    para(
        "对有效采样点按时间顺序求均方根误差，并同时报告缺测数量。对于不同时间窗的结果，采用相同的采样间隔和筛选标准。"
    )
    displayed(
        r"\mathrm{RMSE}=\sqrt{\frac{1}{N}\sum_{k=1}^{N}\left\|\hat{\mathbf{x}}_k-\mathbf{x}_k\right\|_2^2}",
        "4",
    )
    para("待核对的观测条件", 14, "黑体", bold=True, color="000000")
    para("（1）核对地面站坐标、观测时间和仰角门限。", color="000000")
    para("（2）确认轨道数据的时间系统及采样间隔。", color="000000")
    h("4  结论", 1, 11)
    para(
        "联合观测的效果需要在相同的时间基准和几何条件下比较。本文档仅用于验证排版，文中曲线和参数不作为真实实验结论。"
    )
    para("参考文献", 12, "宋体", bold=True)
    para("[1] 作者甲，作者乙. 观测模型示例[J]. 示例期刊，2025，1(1)：1–6.", 11)
    para("[2] 作者丙. 星地链路测量示例[C]//示例会议. 2025：12–18.", 11)
    package(doc, path)


def bake(folder):
    """只烘制本脚本生成的示例。每组 PDF 都关联原稿和实际排版的 XML 摘要。"""
    folder = folder.resolve()
    folder.mkdir(exist_ok=True, parents=True)
    stems = {
        "typeset": DEFAULT,
        "engineering": ENGINEERING,
        "headings": LIGHT,
        "engineering-math": ENGINEERING_MATH,
    }
    src = folder / "original.docx"
    files = {stem: folder / (stem + ".docx") for stem in stems}
    if any(p.exists() for p in [src, *files.values()]):
        raise SystemExit("请使用全新的演示稿构建目录。")
    make(src)
    meta = {"source": digest(src), "views": {}}
    for stem, name in stems.items():
        out = files[stem]
        result = format_document(src, out, preset(name))
        with ZipFile(out) as archive:
            main_hash = hashlib.sha256(archive.read("word/document.xml")).hexdigest()
        meta["views"][stem] = main_hash
        print(name, result.stats, flush=True)
    views = {}
    for batch in (
        [src, files["typeset"]],
        [files["engineering"], files["headings"]],
        [files["engineering-math"]],
    ):
        job = make_job(folder, batch)
        if run_job(job):
            raise SystemExit((job / "events.jsonl").read_text(encoding="utf8"))
        for path in batch:
            views[path.stem] = job / (path.stem + ".pdf")
    ASSETS.mkdir(parents=True, exist_ok=True)
    for stem, path in views.items():
        shutil.copyfile(path, ASSETS / (stem + ".pdf"))
    shutil.copyfile(src, ASSETS / "demo.docx")
    (ASSETS / "demo.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    bake(parser.parse_args().folder)
