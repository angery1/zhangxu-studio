"""从零生成混排压力稿，所有信号、数据、标题、图表均为本地合成。

在项目根目录运行 python scripts/make_field_report.py <新的输出目录>。
仅生成样稿时需要开发依赖和 Microsoft Word。不会读取其他文稿。
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import argparse
import re
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_TAB_ALIGNMENT
from docx.enum.style import WD_STYLE_TYPE
from lxml import etree as ET
import xlsxwriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.make_demo import font, prop, math, field, CENTER, RIGHT, W, R, C, WP, OxmlElement

TITLE = "多站遥测数据的时钟校正与回放评估"
N, WLEN, FS = 4800, 600, 2
STATIONS = ("A1", "A2", "B1", "B2", "C1", "C2")
SCENES = ("恒定偏差", "缓慢漂移", "温变起伏", "短时突跳", "成段缺测", "脉冲干扰")
WINDOWS = N // WLEN
M = ("原始", "单次校正", "全段拟合", "分窗拟合")
TIME = np.arange(N) / FS
FIGFONT = r"C:\Windows\Fonts\msyh.ttc"


def robust_fit(t, y, x):
    """局部一次回归。以秒为自变量，输出毫秒。"""
    center = t.mean()
    a = np.column_stack((np.ones(len(t)), t - center))
    coef = np.linalg.lstsq(a, y, rcond=None)[0]
    for _ in range(4):
        z = y - a @ coef
        scale = max(float(np.median(np.abs(z - np.median(z)))) * 1.4826, 0.01)
        w = np.sqrt(np.minimum(1, 1.5 * scale / np.maximum(abs(z), 1e-10)))
        coef = np.linalg.lstsq(a * w[:, None], y * w, rcond=None)[0]
    return coef[0] + (x - center) * coef[1]


def score(z):
    z = z[np.isfinite(z)]
    return (
        len(z),
        np.mean(z),
        np.sqrt(np.mean(z * z)),
        np.percentile(abs(z), 95),
        np.max(abs(z)),
        sum(abs(z) > 2),
    )


class Trial:
    def __init__(self, k):
        self.code = STATIONS[k]
        rng = np.random.default_rng(2601 + k)
        self.base = (8.0, -6.0, 3.0, -4.0, 5.0, -2.0)[k]
        self.slope = (0.0, 5.0, -2.0, 1.0, -3.0, 2.0)[k]
        self.sigma = (0.20, 0.27, 0.34, 0.30, 0.28, 0.36)[k]
        self.y = self.base + self.slope * TIME / 1000 + rng.normal(0, self.sigma, N)
        if k == 2:
            self.y += 2.4 * np.sin(2 * np.pi * TIME / 850)
        elif k == 3:
            self.y += 6.0 * ((TIME >= 1060) & (TIME < 1510))
        elif k == 4:
            self.y[((TIME >= 665) & (TIME < 815)) | ((TIME >= 1820) & (TIME < 1910))] = np.nan
        elif k == 5:
            self.y[::53] += 8
            self.y[17::83] -= 5
        train = np.isfinite(self.y) & (np.arange(N) % 2 == 0)
        self.test = np.isfinite(self.y) & ~train
        self.errors = np.full((4, N), np.nan)
        self.errors[0] = self.y
        self.errors[1] = self.y - np.median(self.y[train & (TIME < 60)])
        self.errors[2] = self.y - robust_fit(TIME[train], self.y[train], TIME)
        for j in range(WINDOWS):
            a = self.mask(j)
            self.errors[3, a] = self.y[a] - robust_fit(TIME[a & train], self.y[a & train], TIME[a])
        self.errors[:, ~self.test] = np.nan
        self.stats = [score(z) for z in self.errors]
        self.grid = [score(self.errors[3, self.mask(j)]) for j in range(WINDOWS)]

    def mask(self, j):
        return (np.arange(N) // WLEN) == j


def drawing(trials, key, idx=None):
    f = FontProperties(fname=FIGFONT, size=9)
    colors = ["#222222", "#686868", "#242424", "#0A0A0A"]
    if key == "matrix":
        fig, ax = plt.subplots(figsize=(10, 3.34), dpi=230)
        fig.subplots_adjust(left=0.06, right=0.99, top=0.91, bottom=0.177)
        z = np.array([[x[3] for x in t.grid] for t in trials])
        cmap = LinearSegmentedColormap.from_list("greys", ["#f8f8f8", "#989898"])
        ax.imshow(z, aspect="auto", cmap=cmap, vmin=0, vmax=z.max())
        for (i, j), v in np.ndenumerate(z):
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=10)
        ax.set_xticks(range(WINDOWS), [f"W{j + 1:02d}" for j in range(WINDOWS)])
        ax.set_yticks(range(len(trials)), STATIONS)
        ax.set_xlabel("回放窗口  /  每窗 300 s", fontproperties=f)
        ax.set_title("绝对残差的第 95 百分位数  /  ms", fontproperties=f, loc="left")
        for j in np.arange(0.5, WINDOWS, 1):
            ax.axvline(j, color="white", lw=1.8)
        for j in np.arange(0.5, len(trials), 1):
            ax.axhline(j, color="white", lw=1.8)
    elif key == "overview":
        fig, axes = plt.subplots(3, 2, figsize=(6.35, 4.52), dpi=230, sharex=True)
        fig.subplots_adjust(left=0.084, bottom=0.116, right=0.971, top=0.925, hspace=0.6, wspace=0.26)
        for i, (ax, t) in enumerate(zip(axes.flat, trials)):
            ax.plot(TIME[1::2], t.y[1::2], color="#464646", lw=0.45)
            ax.set_title(t.code + "   " + SCENES[i], loc="left", fontproperties=f, pad=3)
            ax.set_xlim(0, 2400)
            ax.set_xticks(np.arange(0, 2401, 600))
            ax.set_ylabel("ms", size=8, labelpad=1)
        for ax in axes[-1]:
            ax.set_xlabel("t / s", size=8, labelpad=1)
    elif key == "detail":
        t = trials[idx]
        fig, axes = plt.subplots(2, 1, figsize=(6.3, 2.98), dpi=230, sharex=True)
        fig.subplots_adjust(left=0.091, bottom=0.155, right=0.968, top=0.91, hspace=0.48)
        for ax, a in zip(axes, (2, 3)):
            for j in range(1, WINDOWS, 2):
                ax.axvspan(j * 300, (j + 1) * 300, facecolor="#f2f2f2")
            data = t.errors[a, 1::2]
            ax.axhline(0, lw=0.55, color="#999999")
            ax.plot(TIME[1::2], data, color=colors[a], lw=0.5)
            ax.set_xlim(0, 2400)
            ax.set_xticks(np.arange(0, 2401, 300))
            ax.set_ylabel("ms", size=8, labelpad=1)
            ax.set_title(t.code + "   " + M[a], loc="left", fontproperties=f, pad=3)
        upper = max(1.0, np.max(np.abs(t.errors[2:, t.test])) * 1.06)
        for ax in axes:
            ax.set_ylim(-upper, upper)
        axes[-1].set_xlabel("t / s", size=8, labelpad=1)
    elif key == "cdf":
        fig, ax = plt.subplots(figsize=(6.35, 2.96), dpi=230)
        fig.subplots_adjust(left=0.12, bottom=0.18, right=0.976, top=0.94)
        for j, style in enumerate((":", "-.", "--", "-")):
            z = np.sort(np.abs(np.concatenate([t.errors[j, t.test] for t in trials])))
            ax.step(z, np.arange(1, len(z) + 1) / len(z), lw=1.37, color=colors[j], linestyle=style, label=M[j])
        ax.legend(loc="lower right", prop=f, frameon=False)
        ax.set(xlim=(0, 12), ylim=(0, 1.02))
        ax.set_ylabel("累计占比", fontproperties=f)
        ax.set_xlabel("绝对残差  /  ms", fontproperties=f)
    for ax in fig.axes:
        for s in ax.spines.values():
            s.set_visible(False)
        if key != "matrix":
            ax.set_axisbelow(True)
            ax.grid(axis="y", lw=0.55, c="#dddddd")
        ax.tick_params(length=0, pad=3, labelsize=8.5)
    buf = BytesIO()
    fig.savefig(buf, format="png", facecolor="white", metadata={"Software": "ZhangXu Studio"})
    plt.close(fig)
    buf.seek(0)
    return buf


def native_chart(trials):
    data = BytesIO()
    wb = xlsxwriter.Workbook(data, {"in_memory": True})
    wb.set_properties({"author": "ZhangXu Studio"})
    sh = wb.add_worksheet("Replay")
    sh.write_row(0, 0, ["站号", *M[2:]])
    for k, t in enumerate(trials, 1):
        sh.write_row(k, 0, [t.code, *[round(float(x[3]), 4) for x in t.stats[2:]]])
    sh.set_column(0, 2, 16)
    chart = wb.add_chart({"type": "column"})
    for n, c in enumerate(["#B9B9B9", "#333333"], 1):
        chart.add_series(
            {
                "name": ["Replay", 0, n],
                "categories": ["Replay", 1, 0, 6, 0],
                "values": ["Replay", 1, n, 6, n],
                "fill": {"color": c},
                "border": {"none": True},
                "gap": 75,
            }
        )
    chart.set_chartarea({"border": {"none": True}})
    chart.set_legend({"position": "top", "font": {"size": 9, "color": "black"}})
    chart.set_y_axis(
        {
            "min": 0,
            "major_tick_mark": "none",
            "minor_tick_mark": "none",
            "num_font": {"size": 9, "color": "black"},
            "major_gridlines": {"visible": True, "line": {"color": "#DEDEDE"}},
        }
    )
    chart.set_x_axis({"num_font": {"size": 9, "color": "black"}})
    sh.insert_chart("E1", chart)
    wb.close()
    sheet = data.getvalue()
    with ZipFile(BytesIO(sheet)) as x:
        root = ET.fromstring(x.read("xl/charts/chart1.xml"))
    for axis in root.iter(C + "catAx", C + "valAx"):
        if axis.find(C + "delete") is None:
            axis.insert(2, ET.Element(C + "delete", val="0"))
    ps = root.find(C + "printSettings")
    if ps is not None:
        root.remove(ps)
    ext = ET.SubElement(root, C + "externalData", {R + "id": "rId1"})
    ET.SubElement(ext, C + "autoUpdate", val="0")
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True), sheet


def save_package(doc, path, trials):
    buf = BytesIO()
    doc.save(buf)
    c, data = native_chart(trials)
    ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    ct = "{http://schemas.openxmlformats.org/package/2006/content-types}"
    with ZipFile(buf) as src, ZipFile(path, "x", compression=ZIP_DEFLATED) as out:
        for name in src.namelist():
            blob = src.read(name)
            if name == "[Content_Types].xml":
                t = ET.fromstring(blob)
                for part, kind in [
                    ("charts/chart1.xml", "drawingml.chart+xml"),
                    ("embeddings/Replay.xlsx", "spreadsheetml.sheet"),
                ]:
                    ET.SubElement(
                        t,
                        ct + "Override",
                        PartName="/word/" + part,
                        ContentType="application/vnd.openxmlformats-officedocument." + kind,
                    )
                blob = ET.tostring(t, encoding="UTF-8", xml_declaration=True)
            elif name == "word/_rels/document.xml.rels":
                t = ET.fromstring(blob)
                ET.SubElement(
                    t, ns + "Relationship", Id="rIdChart", Type=R[1:-1] + "/chart", Target="charts/chart1.xml"
                )
                blob = ET.tostring(t, encoding="UTF-8", xml_declaration=True)
            out.writestr(name, blob)
        out.writestr("word/charts/chart1.xml", c)
        out.writestr("word/embeddings/Replay.xlsx", data)
        rel = ET.Element(ns + "Relationships", nsmap={None: ns[1:-1]})
        ET.SubElement(
            rel, ns + "Relationship", Id="rId1", Type=R[1:-1] + "/package", Target="../embeddings/Replay.xlsx"
        )
        out.writestr("word/charts/_rels/chart1.xml.rels", ET.tostring(rel, encoding="UTF-8", xml_declaration=True))


def units(text):
    return re.sub(r"(?<=\d) (?=(?:\d{3}(?!\d)|ms\b|s\b|μs\b))", "\u00a0", text)


class Report:
    def __init__(self):
        self.d = d = Document()
        self.trials = [Trial(k) for k in range(6)]
        self.total = [score(np.concatenate([t.errors[j] for t in self.trials])) for j in range(4)]
        self.wide = False
        self.books = {}
        self.numbers = {"图": 0, "表": 0, "式": 0}
        self.hnums = [0] * 6
        d.core_properties.author = "章序 Studio"
        d.core_properties.last_modified_by = "章序 Studio"
        d.core_properties.title = TITLE
        d.core_properties.comments = "所有站点、采样与统计均为合成。"
        d.core_properties.subject = "工程报告排版回归样稿"
        for name in (
            "Normal",
            "Title",
            *(f"Heading {i}" for i in range(1, 7)),
            "Caption",
            "TOC 1",
            "TOC 2",
            "TOC 3",
            "Hyperlink",
            "FollowedHyperlink",
        ):
            if name in d.styles:
                st = d.styles[name]
            else:
                st = d.styles.add_style(
                    name, WD_STYLE_TYPE.CHARACTER if "yperlink" in name else WD_STYLE_TYPE.PARAGRAPH
                )
            st.font.color.rgb = RGBColor(0, 0, 0)
            st.font.name = "Times New Roman"
            st.font.size = Pt(11)
            st.element.get_or_add_rPr().rFonts.set(W + "eastAsia", "宋体")
            if "yperlink" in name:
                st.font.underline = False
            if name.startswith("TOC"):
                st.paragraph_format.space_before = Pt(3 if name.endswith("1") else 0)
                st.paragraph_format.space_after = Pt(1.5)
                st.paragraph_format.line_spacing = 1.08
                st.paragraph_format.left_indent = Cm((int(name[-1]) - 1) * 0.58)
                st.paragraph_format.tab_stops.add_tab_stop(Cm(14.55), WD_TAB_ALIGNMENT.RIGHT, 1)
                st.font.bold = name.endswith("1")
        for el in d.styles["Title"].element.findall(".//" + W + "pBdr"):
            el.getparent().remove(el)
        self.layout(d.sections[0])
        s = d.sections[0]
        head = s.header.paragraphs[0]
        head.style = "Normal"
        head.alignment = CENTER
        font(
            head.add_run(
                "分布式采集系统     /     遥测回放评估                                      合成试验    ·    R01"
            ),
            9,
            "宋体",
        )
        prop(prop(head._p.get_or_add_pPr(), "pBdr"), "bottom", val="single", sz="4", space="5", color="666666")
        foot = s.footer.paragraphs[0]
        foot.style = "Normal"
        foot.alignment = CENTER
        font(foot.add_run("第  "), 9)
        field(foot, "PAGE", "1", 9)
        font(foot.add_run("  页    /    共  "), 9)
        field(foot, "NUMPAGES", "1", 9)
        font(foot.add_run("  页"), 9)

    def layout(self, s):
        s.orientation = WD_ORIENT.LANDSCAPE if self.wide else WD_ORIENT.PORTRAIT
        s.page_width, s.page_height = (Cm(29.7), Cm(21)) if self.wide else (Cm(21), Cm(29.7))
        s.top_margin, s.bottom_margin = Cm(2.3), Cm(2.3)
        s.left_margin = s.right_margin = Cm(2 if self.wide else 2.52)
        s.header_distance = s.footer_distance = Cm(1.12)
        s.different_first_page_header_footer = False

    def section(self, wide):
        self.wide = wide
        s = self.d.add_section(WD_SECTION.NEW_PAGE)
        self.layout(s)
        p = self.d.paragraphs[-1]
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = Pt(1)

    def para(self, txt="", size=11, cn="宋体", style=None, bold=False, center=False, **kw):
        p = self.d.add_paragraph(style=style)
        pf = p.paragraph_format
        pf.line_spacing = kw.get("line", 1.24)
        pf.space_before = Pt(kw.get("before", 0))
        pf.space_after = Pt(kw.get("after", 5))
        if kw.get("next"):
            pf.keep_with_next = True
        if kw.get("break_page"):
            pf.page_break_before = True
        if center:
            p.alignment = CENTER
        if txt:
            font(p.add_run(units(txt)), size, cn, bold)
        return p

    def begin(self, p, key, label):
        assert key not in self.books
        self.books[key] = label
        n = len(self.books) + 50
        prop(p._p, "bookmarkStart", id=n, name=key)
        return n

    @staticmethod
    def end(p, n):
        prop(p._p, "bookmarkEnd", id=n)

    def h(self, level, title, key=None, page=False, plain=False):
        self.hnums[level - 1] += 1
        self.hnums[level:] = [0] * (6 - level)
        code = ".".join(map(str, self.hnums[:level]))
        label = code + "  " + title
        p = self.para(
            size=12, style=None if plain else "Heading " + str(level), break_page=page, next=True, before=6
        )
        n = self.begin(p, key, label) if key else None
        font(
            p.add_run(label),
            [15, 13, 12, 11, 11, 10.5][level - 1],
            ["黑体", "宋体", "楷体"][level % 3],
            level <= 3,
        )
        if key:
            self.end(p, n)

    def ref(self, *parts):
        p = self.para()
        for s in parts:
            if s.startswith("@"):
                k = s[1:]
                field(p, "REF " + k + r" \h", self.books[k], 11)
            elif s.startswith("#"):
                field(p, "PAGEREF " + s[1:] + r" \h", "1", 11)
            elif s.startswith("$"):
                p._p.append(math(s[1:]))
            else:
                font(p.add_run(units(s)), 11)
        return p

    def label(self, p, kind, key):
        self.numbers[kind] += 1
        num = str(self.numbers[kind])
        a, b = ("（", "）") if kind == "式" else (kind + " ", "")
        n = self.begin(p, key, a + num + b)
        font(p.add_run(a), 11)
        field(p, "SEQ " + kind + r" \* ARABIC", num, 11)
        if b:
            font(p.add_run(b), 11)
        self.end(p, n)

    def caption(self, kind, txt, key):
        p = self.para(style="Caption", before=3, after=5, center=False)
        self.label(p, kind, key)
        font(p.add_run("  " + txt), 10.5, "宋体")
        return p

    def eq(self, tex, key, table=False):
        if table:
            tbl = self.d.add_table(rows=1, cols=3)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            tbl.autofit = False
            for i, w in enumerate((1.8, 11, 1.8)):
                c = tbl.cell(0, i)
                tbl.columns[i].width = c.width = Cm(w)
                c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p = tbl.cell(0, 1).paragraphs[0]
            p.alignment = CENTER
            p._p.append(math(tex))
            p = tbl.cell(0, 2).paragraphs[0]
            p.alignment = RIGHT
            self.label(p, "式", key)
        else:
            p = self.para(line=1.0, before=4, after=7)
            p.paragraph_format.tab_stops.add_tab_stop(Cm(7.32), WD_TAB_ALIGNMENT.CENTER)
            p.paragraph_format.tab_stops.add_tab_stop(Cm(14.52), WD_TAB_ALIGNMENT.RIGHT)
            p.add_run("\t")
            p._p.append(math(tex))
            p.add_run("\t")
            self.label(p, "式", key)

    def fig(self, source, title, key, idx=None):
        p = self.para(line=1.0, before=5, after=1, center=True)
        if source != "chart":
            p.add_run().add_picture(drawing(self.trials, source, idx), width=Cm(25.55 if self.wide else 15.72))
        else:
            drawing_node = OxmlElement("w:drawing")
            inline = OxmlElement("wp:inline")
            ET.SubElement(inline, WP + "extent", cx=str(int(Cm(15.6))), cy=str(int(Cm(6.42))))
            ET.SubElement(inline, WP + "docPr", id="102", name="各站校正结果")
            a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
            graphic = ET.SubElement(inline, a + "graphic")
            data = ET.SubElement(graphic, a + "graphicData", uri=C[1:-1])
            ET.SubElement(data, C + "chart", {R + "id": "rIdChart"}, nsmap={"c": C[1:-1]})
            drawing_node.append(inline)
            p.add_run()._r.append(drawing_node)
        self.caption("图", title, key)

    def table(self, rows, widths, title, key, repeat=False):
        self.caption("表", title, key)
        table = self.d.add_table(rows=len(rows), cols=len(widths))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        borders = prop(table._tbl.tblPr, "tblBorders")
        for tag in ("top", "bottom", "insideH", "insideV", "left", "right"):
            prop(
                borders,
                tag,
                val="single",
                sz=6 if tag in ("top", "bottom") else 4,
                color="222222" if tag in ("top", "bottom") else "C0C0C0",
            )
        for c, x in enumerate(widths):
            table.columns[c].width = Cm(x)
        for i, (contents, row) in enumerate(zip(rows, table.rows)):
            assert len(contents) == len(widths)
            if i == 0 and repeat:
                prop(row._tr.get_or_add_trPr(), "tblHeader", val=1)
            for j, (c, v) in enumerate(zip(row.cells, contents)):
                c.width = Cm(widths[j])
                c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                p = c.paragraphs[0]
                p.paragraph_format.line_spacing = 1.12
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(2)
                p.alignment = CENTER
                font(p.add_run(str(v)), 10, "宋体", not i)
        return table

    def cover(self):
        p = self.para
        p("工  程  验  证  报  告", 15, "黑体", center=True, before=62, after=44)
        p(TITLE, 20, "黑体", "Title", bold=True, center=True, after=10, line=1.65)
        p("六站同步采集与离线重建试验", 14, "楷体", center=True, after=100)
        p("项目名称    分布式遥测回放平台", 12, center=True, after=12)
        p("版本号    R01    /    公开合成样稿", 12, center=True, after=12)
        p("编制    章序 Studio 验证组", 12, center=True, after=80)
        p("全部站点、观测序列和误差场景均为模拟数据，仅供版式与分析流程验证。", 10.5, center=True)
        p("目  录", 16, "黑体", bold=True, center=True, break_page=True, after=10)
        field(p(), r'TOC \o "1-3" \h \z \u', "目录待更新")
        p("摘要", 14, "黑体", center=True, break_page=True, bold=True)
        a, b, c, d = self.total
        p(
            f"六个采集站共用一条参考时间轴。回放程序每隔半秒取一个时标，把整秒样本用于校正，把半秒样本留作检验。扣除两段缺测后，共有 {d[0]:,} 个检验点。全段拟合的绝对残差第 95 百分位数为 {c[3]:.2f} ms，改用五分钟分窗拟合后降至 {d[3]:.2f} ms。"
        )
        p(
            f"大部分改善来自周期起伏和短时突跳两类信号。分窗方案仍有 {d[5]} 个检验点的误差超过 2 ms，最大绝对误差为 {d[4]:.2f} ms。若只看总体百分位数，脉冲干扰会被低估。本文建议将超限计数、可用样本数和最大残差与百分位数一起交付。"
        )
        p("关键词：遥测回放，时钟漂移，鲁棒回归，分窗估计，缺测标记")
        self.h(1, "试验设计", "Design")
        self.h(2, "回放任务与判据")
        p(
            "两套记录仪给同一个事件打上时间戳，文件合并后，先后次序可能被几毫秒的时差颠倒。回放端需要还原各站相对于参考时钟的偏移，并给出每一段结论可用的时间范围。本试验把参考时标视为已知量，以便逐点复核校正结果。"
        )
        p(
            "本次选用 2 ms 作为比较门槛。它只是这组模拟数据的统计分界，不能据此判定实际设备是否合格。阈值内的记录照常输出，超限记录保留时间戳和站号。缺少观测值时单独登记，禁止把空值计作零误差。"
        )
        self.h(3, "参考时间轴与留出样本")
        self.ref(
            "用 ",
            r"$t_i=i/f_s",
            " 表示第 i 次采样时刻，其中 ",
            r"$f_s=2\,\mathrm{Hz}",
            "。起点取零，终点取 2 399.5 s。偶数下标对应整秒采样，奇数下标对应两个整秒之间的检验点。相邻检验点间隔为一秒。",
        )
        self.eq(r"\mathcal{E}=\{i\mid i=2k\},\qquad\mathcal{V}=\{i\mid i=2k+1\}", "Split")
        self.ref(
            "式",
            "@Split",
            " 中的两个集合均限于本次记录范围。各站先去除缺测，再按下标求交。缺测发生前后的整秒与半秒关系不变，因而能够按原始时标重新合并。",
        )
        self.h(3, "随机信号与时钟读数")
        p(
            "每站使用独立的伪随机序列，种子按站号顺序从 2601 递增。正态扰动叠加在偏置、漂移和附加项之上。数据生成阶段允许非线性变化，估计阶段只拟合一次函数，便于观察模型失配。"
        )
        self.eq(r"y_s(t_i)=b_s+\frac{d_s}{1000}t_i+u_s(t_i)+\varepsilon_{s,i}", "Signal")
        self.ref(
            "式",
            "@Signal",
            " 的因变量单位为毫秒。偏置 b 以毫秒记录，漂移 d 以微秒每秒记录，时间 t 以秒计。附加项 u 包括周期项、突跳和脉冲，缺测由另一个掩码控制。",
        )
        self.h(2, "站点配置与原始波形", "Stations")
        rows = [["站号", "主要特征", "偏置 / ms", "漂移 / (μs/s)", "噪声标准差 / ms"]]
        for k, t in enumerate(self.trials):
            rows.append([t.code, SCENES[k], f"{t.base:.1f}", f"{t.slope:.1f}", f"{t.sigma:.2f}"])
        self.table(rows, [1.75, 3.1, 3.05, 3.45, 4.38], "各站基础参数与附加扰动类型", "Params")
        self.ref(
            "@Params",
            " 中的基础参数决定各曲线的起始高度和线性变化率。A1 与 A2 提供稳定基线，B1 与 B2 检验模型失配，C1 与 C2 用于区分记录缺失和异常观测。",
        )
        self.fig("overview", "各站未经校正的时差随时间的变化", "Overview")
        self.ref(
            "@Overview",
            " 中每幅子图保留自身纵轴刻度。A2 的斜线经过零点，整段均值接近零。B2 中间出现一段平台。C1 有两处空白，C2 的密集竖线对应仅持续一个采样点的扰动。",
        )

    def model(self):
        p = self.para
        self.h(1, "校正模型与检验办法", "Model")
        self.h(2, "一次函数的估计")
        p(
            "单次校正只取首分钟内整秒读数的中位数。全段拟合使用全部整秒点估计一条直线。分窗拟合每五分钟重算一次截距和斜率。三种方法都在同一组半秒时刻计算误差，并保留未经校正的一组统计值。"
        )
        self.h(3, "中心化与设计矩阵")
        p(
            "在每个参与拟合的区间，先从采样时刻中减去区间内有效训练点的均值。这样处理后，设计矩阵第二列的和接近零。计算出的截距对应区间中心，在窗口首尾求预测值时仍要减去同一个中心时刻。"
        )
        self.eq(
            r"\mathbf X=\left[\begin{matrix}1&t_1-\bar t\\1&t_2-\bar t\\\vdots&\vdots\\1&t_n-\bar t\end{matrix}\right],\qquad\boldsymbol\beta=\left[\begin{matrix}\beta_0\\\beta_1\end{matrix}\right]",
            "Matrix",
        )
        self.ref(
            "式",
            "@Matrix",
            " 省略站号和窗口下标。训练点的时标使用原始秒数，遇到缺测时保留时间间隔。若先把空白行删掉再按行号计时，估出的斜率会跨过缺口继续累积误差。",
        )
        self.h(4, "迭代加权")
        p(
            "初值由普通最小二乘得到。每轮根据当前残差计算尺度，降低远离直线的样本对下一次求解的影响。训练时允许降权，评估时所有有效检验点权重相同。"
        )
        self.eq(
            r"\hat{\boldsymbol\beta}^{(k+1)}=\underset{\boldsymbol b}{\mathrm{arg\,min}}\sum_{i=1}^{n} w_i^{(k)}(y_i-\mathbf x_i^\mathsf{T}\boldsymbol b)^2",
            "Fit",
            True,
        )
        self.h(5, "尺度下限与权重更新")
        p(
            "用残差中位数作为中心，取绝对偏差中位数的 1.4826 倍并设置 0.01 ms 的下限。权重与当前绝对残差成反比，超过一的部分截为一。保护项只用于避免除零，数值单位与残差一致。"
        )
        self.eq(r"w_i=\min\left(1,\frac{1.5\,\hat\sigma}{\max(|r_i|,10^{-10})}\right)", "Weight")
        self.h(6, "零残差与重复时标", "ZeroCase")
        p(
            "若一组读数恰好落在同一条直线上，尺度会触及下限，所有点权重接近一。若记录只剩一个不重复的时标，矩阵的两列无法区分，此窗应停止拟合。本组八个窗口在去除缺测后仍有充分的整秒点。"
        )
        self.h(6, "窗口边缘的归属", "EdgeCase")
        p(
            "用左闭右开的区间指定窗口。正好落在 300 s 的整秒点归入第二窗，299.5 s 的检验点归入第一窗。各窗独立求解，交界处不强制连续。该规则保留了模型切换可能带来的偏差。"
        )
        self.eq(r"I_j=[300(j-1),300j),\quad j=1,\ldots,8", "Window")
        self.h(5, "求解与停止条件")
        self.ref(
            "对式",
            "@Fit",
            " 执行四轮加权求解。程序将矩阵各行和观测向量各元素乘以权重的平方根，直接求解最小二乘问题。额外的稳健化只影响回归系数，未对检验点做裁剪。",
        )
        self.h(4, "残差的回填顺序")
        self.ref(
            "针对每个检验时标，在同一站号和式",
            "@Window",
            " 指定的窗口内找到估计系数。计算预测值时，采样时刻仍减去训练时的时间中心。保存的残差为观测值减去预测值，因此正数表示估计偏低。",
        )
        self.eq(r"e_{s,i}=y_s(t_i)-\left[\hat\beta_{s,j,0}+(t_i-\bar t_{s,j})\hat\beta_{s,j,1}\right]", "Residual")
        self.h(2, "统计量的分母与单位")
        p(
            "各站分别报告偏差均值、均方根、绝对残差第 95 百分位数、最大绝对误差和超限次数。前四个量以毫秒为单位。超限次数取严格超过 2 ms 的点数。若一个站点记录较少，合并统计中的权重也相应较低。"
        )
        self.eq(r"\mathrm{RMSE}=\sqrt{\frac{1}{|\mathcal V_s|}\sum_{i\in\mathcal V_s}e_{s,i}^{\,2}}", "Rms")
        self.eq(r"\hat F_s(x)=\frac{\sum_{i\in\mathcal V_s}\mathbf 1\{|e_{s,i}|\leq x\}}{|\mathcal V_s|}", "Cdf")
        self.ref(
            "式",
            "@Rms",
            " 衡量大残差对整体结果的影响。式",
            "@Cdf",
            " 给出累计占比，P95 按排序后相邻位置线性插值。曲线到达 0.95 附近时读出的横坐标应与表中 P95 接近，有限样本的阶梯会产生小幅差异。",
        )
        self.h(3, "缺测与异常点的区别")
        p(
            "空值不属于有效检验集合，既不进入误差平方和，也不计入分母。脉冲点仍有明确的采样时标和读数，应保留在检验集合中。仅报告误差分布而省略缺测率，会让停机时间更长的方案看起来更稳定。"
        )
        self.ref(
            "后续逐站分析按第 ",
            "#Stations",
            " 页的配置顺序展开。先检查有效点数，再对照曲线和统计表，最后将窗口明细与站点合计复算。",
        )

    def profiles(self):
        p = self.para
        self.h(1, "逐站回放结果", "PerStation")
        p(
            "每组图上半幅是全段结果，下半幅是分窗结果。两幅图共用时间范围和纵轴量程，浅灰底每隔一个窗口出现一次。图中断线表示缺测。表格中的偏差、均方根、P95 和极值均以毫秒为单位。"
        )
        cases = [
            (
                "恒定偏差能否由一个常数消除",
                "整段信号的理论偏置为 8 ms，未注入漂移或额外异常。它给出当前噪声条件下可达到的误差水平，也是判断分窗是否过度拟合的对照组。",
                "首分钟估计与全段结果",
                "单次校正用较少的训练点就能消除大部分偏置。全段拟合略微降低了均值的绝对值，却没有明显改变均方根。各窗重新估计斜率会带入有限样本波动，稳定时钟无需频繁校准。",
                "在原始曲线中均值远离零，检验点全部越过门槛。校正后的尖峰仍小于 1 ms。若换一条噪声较强的记录，应重新测量基线，避免把本次的噪声水平当成设备固有精度。",
            ),
            (
                "线性漂移为何被总体均值掩盖",
                "A2 从负偏置起步，每秒增加 5 μs。记录中部穿过零点，首尾偏差方向相反。只观察全段有符号均值，容易把仍有明显漂移的站点判为同步。",
                "斜率对末端时标的影响",
                "单次校正把起点拉回零附近，之后误差沿同一方向增加。末段与起点之间相隔接近 2 400 s，漂移量累计约 12 ms，解释了单次校正后 P95 反而上升的现象。",
                "直线模型与该站信号生成方式一致。全段和分窗估计的残差接近，说明划短窗口在这类数据上没有额外收益。需要复核的是末端误差和斜率符号，而非校正后的平均值是否恰好为零。",
            ),
            (
                "周期项与分窗长度的关系",
                "B1 在线性趋势上叠加振幅 2.4 ms、周期 850 s 的正弦波。一次全段拟合只能消除斜坡的一部分，残差里可以辨认出多个完整波峰和波谷。",
                "窗口中央与两端的误差",
                "五分钟只覆盖一个周期的约三分之一。靠近过零点时，正弦波的局部形状接近斜线。靠近极值时，曲率使一次函数在窗口首尾产生同向误差，图中的拱形残差正由此形成。",
                "在本组数据中缩短拟合区间有效减小了周期项带来的误差。下一轮若调整窗口长度，应使用新的检验时段，看短窗口的估计波动是否抵消了曲率减小的收益。",
            ),
            (
                "平台突变对相邻窗口的影响",
                "从 1 060 s 起增加 6 ms，在 1 510 s 恢复。两个变化时刻都落在窗口内部。上升沿将第四窗分成长度相近的两部分，下降沿只占第六窗开头十秒。",
                "同一突跳产生的两类残差",
                "第四窗的直线被两侧平台共同牵引，边缘多个检验点超过门槛。第六窗主要沿低平台拟合，开头一小段残差接近完整的突跳幅度。两种情形会在 P95 与最大值之间留下不同差距。",
                "若按固定百分位数判断，每窗只有少数点越界时很难发出提示。应将连续超限段的起止时标与原始波形对齐，先确认平台切换位置，再决定是否需要增加分段边界。",
            ),
            (
                "缺测会不会扭曲时间基准",
                "C1 在第 665 至 815 秒和第 1 820 至 1 910 秒之间停止记录，两段都包含左端点并排除右端点。合计缺失 240 个检验点，缺口两边的时标仍属同一条参考轴。",
                "按绝对时间保留空白",
                "第三窗只保留一半检验样本，第七窗保留七成。图上两条曲线都在同一位置断开。统计值与完整区间接近，只能说明剩余观测的质量相似，缺口内部没有足够信息估计误差。",
                "回放导出时将缺测登记在独立的可用性列。按时标拼接时，缺口两侧分别使用已保存的原始时间。以有效记录号代替时间会把第二段观测向前移动，也会把缺测误认为突然的斜率变化。",
            ),
            (
                "低频脉冲如何影响尾部指标",
                "C2 从下标零开始每隔 53 点叠加 8 ms 正脉冲，从下标 17 开始每隔 83 点叠加 5 ms 负脉冲。若二者重合，先相加再记录。脉冲同时出现在训练集与检验集。",
                "回归降权与实测风险",
                "迭代权重降低孤立脉冲对拟合直线的影响，但检验点仍保留原值。P95 主要反映占绝大多数的普通读数，最大值和均方根对这些强脉冲更敏感，三个指标应并排阅读。",
                "把脉冲点从检验结果移除会人为缩小尾部误差。若系统另有脉冲剔除功能，应同时报告剔除比例和被剔除记录的时间范围，保留一份未经筛选的检验结果作为对照。",
            ),
        ]
        for i, t in enumerate(self.trials):
            title, summary, second, mechanism, action = cases[i]
            self.h(2, f"{t.code}  {title}", key=f"Site{t.code}")
            p(summary)
            if i == 2:
                self.eq(r"u_{\mathrm{B1}}(t)=2.4\sin\left(\frac{2\pi t}{850}\right)", "Wave")
            if i == 3:
                self.eq(r"u_{\mathrm{B2}}(t)=6\cdot\mathbf{1}\{1060\leq t<1510\}", "Step")
            if i == 4:
                self.eq(r"\eta_{\mathrm{C1}}=\frac{2400-150-90}{2400}=90\%", "Availability")
            self.fig("detail", f"{t.code} 全段拟合与分窗拟合的检验残差", f"Trace{t.code}", i)
            self.h(3, second)
            p(mechanism)
            rows = [["方法", "偏差", "均方根", "P95", "极值", "超限数"]]
            for label, (_, bias, rms, q, mx, over) in zip(M, t.stats):
                rows.append([label, f"{bias:+.3f}", f"{rms:.3f}", f"{q:.3f}", f"{mx:.3f}", over])
            self.table(
                rows, [3.12, 2.6, 2.55, 2.35, 2.48, 2.55], f"{t.code} 有效检验点的四组对照结果", f"Stats{t.code}"
            )
            z = t.stats[-1]
            j = max(range(WINDOWS), key=lambda j: t.grid[j][3])
            self.ref(
                "@Stats" + t.code,
                f" 汇总了 {z[0]:,} 个检验点。分窗后的 P95 为 {z[3]:.3f} ms，其中 W{j + 1:02d} 的窗内 P95 最高，达到 {t.grid[j][3]:.3f} ms。对应区间可在",
                "@Trace" + t.code,
                f" 下半幅的 {j * 300} 至 {(j + 1) * 300} s 之间找到。",
            )
            p(action)

    def matrix(self):
        self.section(True)
        self.h(1, "跨站窗口明细", "GridChapter")
        self.h(2, "分窗检验台账")
        self.ref(
            "每行对应一个站点在一个窗口内的检验结果，窗口边界按式",
            "@Window",
            " 取值。时间列以秒为单位，偏差、均方根、P95 和极值均以毫秒为单位。超限列只计有效检验点。",
        )
        rows = [["站号", "窗口", "起点", "终点", "有效", "缺测", "偏差", "均方根", "P95", "极值", "超限"]]
        for t in self.trials:
            for j, (n, b, r, q, x, c) in enumerate(t.grid):
                rows.append(
                    [
                        t.code,
                        f"W{j + 1:02d}",
                        300 * j,
                        300 * (j + 1),
                        n,
                        300 - n,
                        f"{b:+.3f}",
                        f"{r:.3f}",
                        f"{q:.3f}",
                        f"{x:.3f}",
                        c,
                    ]
                )
        self.table(
            rows,
            [1.93, 2, 2.02, 2.02, 2, 2, 2.88, 2.85, 2.65, 2.75, 2.2],
            "六个站点的逐窗误差与样本完整性",
            "Ledger",
            repeat=True,
        )
        self.ref(
            "按站号累加",
            "@Ledger",
            " 中的有效列与缺测列，两者合计应等于每站 2 400 点。若需要恢复整站均方根，应按有效点数加权组合各窗平方和。P95 不能通过对各窗 P95 直接平均得到。",
        )
        self.h(2, "高误差窗口分布")
        self.fig("matrix", "分站分窗的 P95 矩阵，底色越深表示误差越大", "Heatmap")
        self.ref(
            "@Heatmap",
            " 的最深单元格出现在 B2 的第四窗。该窗跨过突跳上升沿。B1 的各窗也存在明显的深浅变化，符合局部曲率随相位变化的特征。C1 的第三窗与第七窗虽然颜色较浅，仍需同时查看有效点数。",
        )

    def summary(self):
        p = self.para
        self.section(False)
        self.h(1, "总体误差与交付判据", "Overall")
        self.h(2, "合并检验点的分布")
        self.ref(
            "将第 ",
            "#Ledger",
            " 页开始的窗口记录与原始检验点逐一配对，按方法汇总。合并前保留各站读数的符号，计算 P95 和极值时再取绝对值。由于 C1 少了 240 个点，其统计权重小于其他站。",
        )
        self.eq(r"R_{\mathrm{all}}=\sqrt{\frac{\sum_s n_s R_s^2}{\sum_s n_s}}", "Combined", True)
        self.ref(
            "式",
            "@Combined",
            " 中的 R 表示均方根。各站均方根先平方乘以检验点数，累加后除以所有站的有效点数，再开平方。若只保留三位小数的站级数据，复算结果可能与直接从原序列计算的数值相差末位。",
        )
        self.fig("cdf", "四种处理方式的绝对残差累计分布", "Distribution")
        self.ref(
            "@Distribution",
            " 中，分窗曲线在低误差区间上升最快。单次校正对部分负偏差站点改善明显，但漂移较快的 A2 在记录尾部出现新的高值。图仅展示到 12 ms，完整极值见下表。",
        )
        rows = [["方法", "有效", "均方根", "P95", "极值", "超限数"]]
        for name, (n, b, r, q, m, c) in zip(M, self.total):
            rows.append([name, n, f"{r:.3f}", f"{q:.3f}", f"{m:.3f}", c])
        self.table(rows, [3.24, 2.5, 2.6, 2.33, 2.47, 2.55], "合并检验点的统计结果，误差单位为毫秒", "Totals")
        a, b, c, d = self.total
        self.ref(
            "由",
            "@Totals",
            f" 可得，分窗法共有 {d[5]} 个点超限，约占所有有效点的 {100 * d[5] / d[0]:.2f}%。全段拟合的超限点为 {c[5]} 个，两者的差异主要集中在 B1 和 B2。",
        )
        self.h(2, "回到站点判断改进来自哪里")
        p(
            "按站点分组能排除记录长度对结果的影响。各柱对应一个站点在整个回放期的绝对误差 P95。工作簿记录到四位小数，图中两组柱分别来自全段拟合和分窗拟合。"
        )
        self.fig("chart", "全段与分窗方案在六个站点的绝对误差 P95，单位为毫秒", "Bars")
        self.ref(
            "在",
            "@Bars",
            " 中，B1 与 B2 的两组柱高差最明显。对照第 ",
            "#SiteB2",
            " 页的 B2 曲线可见，分窗处理把高误差集中在平台边缘。若仅关注整段平均值，容易忽略这些持续时间很短的异常。",
        )
        self.h(3, "同时看中心位置与尾部")
        self.ref(
            "以 C2 为例，",
            "@StatsC2",
            " 的分窗 P95 小于 1 ms，但其最大误差仍超过 8 ms。结合",
            "@TraceC2",
            " 的脉冲分布，可把实际需要检查的时标缩小到短时尖峰附近。",
        )
        p(
            "若交付对象需要逐事件对齐，优先保留超限时标和相邻原始记录。若只用于长期趋势分析，可将分窗均方根与缺测率作为检索条件。两类使用场景应共享底层序列，以便相互复核。"
        )
        self.h(3, "不可从本轮试验外推的结果")
        p(
            "本试验将参考时标视为无误差，训练集和检验集沿同一条时间轴交错排列。它衡量的是离线插值效果。实际在线系统不能提前取得当前窗口后半段的观测，因此不能直接套用上述数字估计实时跟踪性能。"
        )
        self.h(2, "超过门槛的连续区间")
        p(
            "在检验序列上逐秒扫描，同一站相邻两个超限点的间隔恰好为一秒时归入同一区间。遇到缺测或恢复正常即关闭当前区间。将起始时标、终止时标和最大值保留到回放索引。"
        )
        runs = []
        for t in self.trials:
            ix = np.flatnonzero(np.abs(t.errors[-1]) > 2)
            if not len(ix):
                continue
            for part in np.split(ix, np.flatnonzero(np.diff(ix) != 2) + 1):
                runs.append((len(part), t.code, TIME[part[0]], TIME[part[-1]], np.max(np.abs(t.errors[3, part]))))
        runs.sort(key=lambda v: (-v[0], -v[-1], v[1], v[2]))
        rows = [["站号", "首点 / s", "末点 / s", "点数", "极值 / ms"]]
        for n, k, a, b, m in runs[:8]:
            rows.append([k, f"{a:.1f}", f"{b:.1f}", n, f"{m:.3f}"])
        self.table(rows, [2, 3.65, 3.65, 2.35, 3.45], "按连续点数降序排列的前八段超限记录", "Runs")
        n, k, a, b, m = runs[0]
        self.ref(
            "从",
            "@Runs",
            f" 可以定位最长的一组记录。{k} 从 {a:.1f} s 到 {b:.1f} s 连续出现 {n} 个超限点，区间最大绝对误差为 {m:.3f} ms。相同长度的记录按最大误差降序排列。",
        )
        p(
            "首末时标指实际检验点，统计点数时应计入两个端点。对于只有一个点的区间，首末时标相同。由点数乘以检验间隔得到的是离散覆盖时长，不能据此断言脉冲在两个采样点之间持续存在。"
        )

    def repeatability(self):
        p = self.para
        self.section(True)
        self.h(1, "复核清单与异常追踪", "Check")
        self.h(2, "按现象定位到原始记录")
        self.ref(
            "按站号沿表格从左到右核对。先从原始波形判断成因，再按",
            "@Ledger",
            " 选择对应窗口，最后回到检验序列查看单点残差。表中所有时间均从同一回放起点算起。",
        )
        rows = [
            ["站号", "优先复核区间", "图形特征", "交叉核对项", "不应采取的处理"],
            ["A1", "全时段", "平稳噪声带", "初始偏置与均方根", "按每次波动重定时标"],
            ["A2", "末窗", "缓慢上升的斜线", "漂移单位与斜率符号", "仅用整段均值下结论"],
            ["B1", "多个相邻窗口", "残差弯曲且变号", "窗口长度与起伏周期", "按线性漂移解释全部误差"],
            ["B2", "第四窗与第六窗", "短平台前后两级跳变", "最大值与连续超限点数", "删除平台边缘的记录"],
            ["C1", "第三窗与第七窗", "两个无记录区间", "有效点数与缺测点数", "用零填补未记录时标"],
            ["C2", "全时段", "正负尖峰交替出现", "超限次数与单点极值", "用降权后的值替代实测值"],
        ]
        self.table(rows, [2, 4.5, 5.4, 5.95, 6.62], "逐站复核入口与易混淆的处理方式", "Checklist")
        self.ref(
            "@Checklist",
            " 的最后一列列出会改变判读的操作。保留原始序列与校正结果后，可以在不重复采集的情况下重算指标。更改采样间隔、窗口长度或缺测掩码时，应同步更新所有区间和有效点数。",
        )
        self.section(False)
        self.sensitivity()
        self.h(1, "结论与复现实验", "Conclusion")
        self.h(2, "建议交付的校正结果")
        self.ref(
            "对当前离线回放，建议保留分窗拟合结果作为主要输出，并同时交付全段拟合基线。由",
            "@Totals",
            " 可知，分窗明显改善了整体 P95。A1 和 A2 的对照结果则说明，在稳定或近似线性变化的信号上，较简单的模型已能达到相近水平。",
        )
        self.ref(
            "建议优先处理 B2 的突跳和 C2 的脉冲。两站合计占据本轮分窗结果的全部超限点。复核时先对照第 ",
            "#Runs",
            " 页的连续记录，再根据第 ",
            "#Checklist",
            " 页的分站清单，分别判断平台切换和瞬时尖峰。",
        )
        self.h(2, "复算步骤")
        self.h(3, "从采样下标恢复时间轴")
        self.ref(
            "依次生成六站的 4 800 个采样时标，按",
            "@Params",
            " 取偏置、斜率和标准差，加入各站附加项。先生成完整长度的扰动，再对 C1 施加缺测掩码。若提前删去缺测点，后续随机样本将与时标错位。",
        )
        self.h(3, "分离估计与检验")
        self.ref(
            "按式",
            "@Split",
            " 划分整秒点和半秒点，对每个窗口检查拟合矩阵的秩。边界条件见第 ",
            "#EdgeCase",
            " 页。用于计算权重的残差来自训练点，最终误差只使用检验点。",
        )
        self.h(4, "核对分母")
        p(
            "完整信号每站提供 2 400 个检验点。六站合计 14 400 个候选点，减去缺测的 240 个后得到 14 160 个有效点。三种校正和原始序列必须使用同一组检验时标。"
        )
        self.h(5, "对照异常记录")
        p(
            "把每窗超限数相加后，与按原始时标直接统计的结果比较。若两者不同，先检查窗口末点是否重复计入，再核对比较符号是否为严格大于。"
        )
        self.h(6, "末窗与首窗的端点检查", plain=True)
        p(
            "首个检验点位于 0.5 s，最后一个检验点位于 2 399.5 s。末窗的右端点为 2 400 s，超出本次记录范围。禁止在尾部额外插入一个预测点补齐显示区间。"
        )
        self.h(3, "记录复现实验所需的输入")
        p(
            "随结果保存随机种子、采样频率、各站参数、附加项定义、缺测区间和回归迭代次数。表内数值用于阅读，复算要从完整精度的序列开始。若比较软件版本，应先核对样本数，再逐窗核对误差和题注所指对象。"
        )
        self.h(2, "后续验证范围")
        p(
            "下一轮可固定本次参数，替换随机种子，观察窗口末端的误差分布是否稳定。若目标转为在线同步，需要重新定义允许读取的历史区间，在相同延迟限制下比较不同模型。本报告只覆盖离线回放。"
        )

    def sensitivity(self):
        d, p = self.d, self.para
        numbers = d.part.numbering_part.element
        seq = prop(numbers, "abstractNum", abstractNumId=81)
        numbers.remove(seq)
        numbers.insert(0, seq)
        prop(seq, "multiLevelType", val="multilevel")
        for level in range(3):
            lvl = prop(seq, "lvl", ilvl=level)
            prop(lvl, "start", val=1 if level else 7)
            prop(lvl, "numFmt", val="decimal")
            prop(lvl, "suff", val="space")
            prop(lvl, "lvlText", val=".".join("%" + str(i + 1) for i in range(level + 1)))
            prop(lvl, "lvlJc", val="left")
            rp = prop(lvl, "rPr")
            prop(rp, "rFonts", ascii="Times New Roman", eastAsia="黑体")
            prop(rp, "b", val=1)
            prop(rp, "color", val="000000")
        prop(prop(numbers, "num", numId=81), "abstractNumId", val=81)
        self.hnums[0] += 1

        def auto(level, text):
            row = p(
                text, 13 if level == 1 else 12, "宋体", "Heading " + str(level), bold=True, before=6, next=True
            )
            num = row._p.get_or_add_pPr().get_or_add_numPr()
            num.get_or_add_ilvl().val = level - 1
            num.get_or_add_numId().val = 81

        auto(1, "窗口长度的敏感性试验")
        p(
            "前六章统一以 300 s 为回放窗口。本章保持每一条观测及其训练、检验分组不变，单独改变拟合窗口长度，检查结论是否依赖某一组边界。每个候选长度都能整除总时长，各站使用相同的起始时标。"
        )
        auto(2, "复用原始序列")
        p(
            "窗口从 60 s 增加到 2 400 s。最短一档每个站点有 40 个候选区间，最长一档只有一个。C1 的缺测区间可能完全覆盖一个短窗，此时该窗没有检验点，不计入拟合次数。若窗内有检验点，必须先确认至少有两个不同的整秒时标。"
        )
        self.eq(r"\hat e_{s,i}(L)=y_s(t_i)-\hat y_{s,\lfloor t_i/L\rfloor}(t_i)", "Length")
        self.ref(
            "式",
            "@Length",
            " 中的窗口从零开始编号，L 为候选窗长。计算时将每个检验点放回原始下标。分窗前后检查检验掩码是否完全相同，再对有效残差求分位数。",
        )
        rows = [["窗长 / s", "A1", "A2", "B1", "B2", "C1", "C2"]]
        totals = [["窗长 / s", "拟合次数", "均方根", "P95", "最大值", "超限点"]]
        series = []
        for length in (60, 120, 240, 300, 600, 1200, 2400):
            zs = []
            fits = 0
            for t in self.trials:
                z = np.full_like(TIME, np.nan)
                for start in range(0, 2400, length):
                    win = (TIME >= start) & (TIME < start + length)
                    train = win & np.isfinite(t.y) & ~t.test
                    test = win & t.test
                    if not test.any():
                        continue
                    assert train.sum() >= 2
                    z[test] = t.y[test] - robust_fit(TIME[train], t.y[train], TIME[test])
                    fits += 1
                assert np.array_equal(np.isfinite(z), t.test)
                zs.append(z)
            series.append([score(z)[3] for z in zs])
            rows.append([length, *[f"{q:.3f}" for q in series[-1]]])
            n, b, r, q, m, c = score(np.concatenate(zs))
            totals.append([length, fits, f"{r:.3f}", f"{q:.3f}", f"{m:.3f}", c])
        self.table(rows, [2.95] + [2.12] * 6, "不同窗长下各站绝对误差 P95，单位为毫秒", "Widths")
        self.ref(
            "@Widths",
            " 的末行应与全段基线一致。300 s 一行对应第三章的逐站结果。C1 各档的 P95 相差很小，说明在目前的缺测分布下，保留绝对时标足以恢复线性趋势。",
        )
        auto(2, "窗口划分与跳变时刻")
        auto(3, "比较两个接近的窗长")
        p(
            "选择 240 s 与 300 s 两档单独比较。若误差只由局部曲率决定，缩短窗口往往有利。B2 的结果却不同。两种划分把恢复时刻放到了不同位置，因此同一段低平台在窗内所占的比例也不同。"
        )
        p(
            "按 240 s 分窗，1 510 s 的恢复发生在区间 [1 440, 1 680) 内，左侧保留 70 s 的高平台。改用 300 s 后，恢复发生在 [1 500, 1 800) 内，只有前 10 s 仍处于高平台。后者更容易把直线拟合到恢复后的稳定状态。"
        )
        self.ref(
            "从",
            "@Widths",
            f" 读取 B2 的两档数值，P95 由 {series[2][3]:.3f} ms 变为 {series[3][3]:.3f} ms。将这一差值与",
            "@Heatmap",
            " 的第四窗、第六窗对应起来，可以区分上升沿和恢复沿分别产生的影响。",
        )
        auto(3, "比较纯漂移与周期变化")
        p(
            "A2 的一次模型与观测趋势相符，长窗可以使用更多整秒点，斜率估计更稳定。B1 的周期项会让长窗覆盖完整的峰谷，回归直线难以同时贴合两端。两个站点的最优方向不同，单一窗长很难对每种信号都占优势。"
        )
        self.table(totals, [2.7, 2.85, 2.6, 2.4, 2.55, 2.45], "六站合并的计算次数与误差，误差单位为毫秒", "Counts")
        self.ref(
            "@Counts",
            " 按所有有效半秒点重新汇总。拟合次数只计有可用检验点且实际执行的回归，每次均包含初始求解和四轮权重更新。该列可用于比较求解规模，实际运行时间还受单次矩阵规模与实现影响。",
        )
        auto(2, "短窗口的收益与代价")
        self.ref(
            "把 300 s 缩短到 60 s，合并 P95 从 ",
            str(totals[4][3]),
            " ms 降到 ",
            str(totals[1][3]),
            " ms。对应的拟合次数从 ",
            str(totals[4][1]),
            " 次增加到 ",
            str(totals[1][1]),
            " 次。该比较使用了同一段检验数据，得到的是本段记录的描述性结果。",
        )
        p(
            "针对明显的突跳，可以先在原始信号中定位变化时刻，再在每个平台内分别拟合。针对缓慢变化的周期项，可以保留短窗口。两种选择均需在独立记录上重新比较，尤其要关注方法切换引入的边界误差。"
        )
        auto(3, "独立复核的最小记录")
        self.ref(
            "保存窗口起点、窗长、站号、训练点数和检验点数。接着保存前后两轮的拟合系数，以及式",
            "@Weight",
            " 使用的尺度。若需要追踪某个超限点，先按原始下标反算其所在区间，再选用对应的回归系数。",
        )
        p(
            "对没有观测的窗口保留一条缺测状态记录，不为其填入虚构的系数。输出图像时保留缺口，合并窗口统计时跳过空窗。这样既能复原时间轴，也能与缺测清单逐项核对。"
        )

    def build(self, path):
        self.cover()
        self.model()
        self.profiles()
        self.matrix()
        self.summary()
        self.repeatability()
        save_package(self.d, path, self.trials)


def populate_generated_fields(raw, filled):
    """仅用于上面新生成的模拟稿，绝不向 Studio 或用户文稿开放通用更新。"""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = doc = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        if app.Visible or app.Documents.Count:
            app = None
            raise RuntimeError("未取得独立 Word 实例。")
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 3
        m = pythoncom.Missing
        doc = app.Documents.Open(str(raw), False, False, False, m, m, False, m, m, m, m, False, False, m, True)
        doc.Fields.Update()
        assert doc.TablesOfContents.Count == 1
        doc.TablesOfContents(1).Update()
        for _ in range(2):
            doc.Repaginate()
            doc.Fields.Update()
            doc.TablesOfContents(1).UpdatePageNumbers()
        doc.RemovePersonalInformation = True
        doc.SaveAs2(str(filled), 12, False, m, False)
        print(
            "Word", app.Version, doc.ComputeStatistics(2), "页", doc.OMaths.Count, "公式", doc.Fields.Count, "域"
        )
    finally:
        if doc is not None:
            doc.Close(0)
        if app is not None and not app.Visible and not app.Documents.Count:
            app.Quit(0)
        pythoncom.CoUninitialize()


def generate(folder):
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    target = folder / (TITLE + ".docx")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        raw, filled = Path(tmp) / "generated.docx", Path(tmp) / "filled.docx"
        Report().build(raw)
        print("已生成模拟数据与工程稿，正在计算内部引用。", flush=True)
        populate_generated_fields(raw, filled)
        with (
            ZipFile(raw) as origin,
            ZipFile(filled) as word,
            ZipFile(target, "x", compression=ZIP_DEFLATED) as out,
        ):
            for name in word.namelist():
                data = word.read(name)
                if name in ("docProps/core.xml", "docProps/app.xml"):
                    data = origin.read(name)
                if name.endswith((".xml", ".rels")):
                    text = data.decode("utf-8")
                    if re.search(r"file:/|[A-Za-z]:\\|TargetMode=.External.|Error!|错误!|错误！", text, re.I):
                        raise ValueError("样稿包含外部路径或失效的引用，停止输出。" + name)
                out.writestr(name, data)
    print(target)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    generate(ap.parse_args().folder)
