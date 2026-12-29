"""从内置模拟轨迹和原生 Word 公式构造题注与公式练习稿。无需读取用户文档。"""

from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION_START
from docx.shared import Cm, Pt
from lxml import etree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.docxio import W, M, read_package


def field(p, code, text):
    for token in ("begin", "separate", "end"):
        if token == "separate":
            i = ET.SubElement(
                p.add_run()._r, W + "instrText", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}
            )
            i.text = f" {code} "
        if token == "end":
            p.add_run(text)
        ET.SubElement(p.add_run()._r, W + "fldChar", {W + "fldCharType": token})


def mark(p, idx, name, text):
    ET.SubElement(p._p, W + "bookmarkStart", {W + "id": str(idx), W + "name": name})
    p.add_run(text)
    ET.SubElement(p._p, W + "bookmarkEnd", {W + "id": str(idx)})


def table(d, head, rows):
    t = d.add_table(rows=1, cols=len(head))
    t.style = "Table Grid"
    for c, v in zip(t.rows[0].cells, head):
        c.paragraphs[0].add_run(v).bold = True
    for row in rows:
        for c, v in zip(t.add_row().cells, row):
            c.text = v
    return t


def create(path: Path, *, renumber=False):
    if path.exists():
        raise FileExistsError(path)
    demo = ROOT / "studio" / "resources" / "demo.docx"
    math = list(read_package(demo).document.iter(M + "oMath"))
    with ZipFile(demo) as z:
        image = z.read("word/media/image1.png")
    d = Document()
    d.core_properties.author = "章序 Studio"
    d.core_properties.title = "低轨观测窗与测距试验 · 合成样例"
    d.core_properties.last_modified_by = "章序 Studio"
    d.core_properties.comments = ""
    n = d.styles["Normal"]
    n.font.size = Pt(11)
    n.font.name = "Times New Roman"
    n.element.rPr.rFonts.set(W + "eastAsia", "宋体")
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.7)
    field(sec.footer.paragraphs[0], "PAGE", "1")
    p = d.add_paragraph
    title = p("低轨观测窗与测距试验")
    title.alignment = 1
    title.runs[0].bold = True
    title.runs[0].font.size = Pt(17)
    p("一、观测条件")
    p("1.1 可见弧段")
    p("本例采用三条合成轨迹。每 10 秒记录一次仰角，取同一时刻仰角最大的可见卫星作为参考星。")
    d.add_picture(BytesIO(image), width=Cm(13.2))
    t = p()
    mark(t, 1, "FigOne", "图1")
    t.add_run("   三颗卫星的仰角随时间变化")
    p("图1中的峰值分布在不同观测时刻。为避免边界抖动，进入和退出观测窗使用不同的仰角门限。")
    p("1.2 距离计算")
    t = p("第 ")
    t._p.append(deepcopy(math[0]))
    t.add_run(" 颗卫星的位置记为 ")
    t._p.append(deepcopy(math[1]))
    t.add_run("，地面站位置记为 ")
    t._p.append(deepcopy(math[2]))
    t.add_run("。两者之间的距离按下式计算。")
    t = p()
    t._p.append(deepcopy(math[3]))
    t.add_run("（1-1）")
    p("表1    统一观测条件")
    table(
        d,
        ["项目", "取值", "说明"],
        [
            ("采样间隔", "10 s", "各站同步"),
            ("进入门限", "15°", "连续两次有效"),
            ("退出门限", "12°", "低于门限退出"),
        ],
    )
    t = p("二、测距结果")
    t.paragraph_format.page_break_before = True
    p("2.1 观测窗统计")
    p("下表采用分章编号。A 站和 B 站使用同一套校正参数，C 站独立估计慢变偏差。")
    t = p()
    mark(t, 2, "TabTwoOne", "表2-1")
    t.add_run("  各站测距误差统计")
    table(
        d,
        ["站点", "样本数", "均值 / m", "标准差 / m"],
        [("A", "130", "0.24", "0.63"), ("B", "126", "−0.08", "0.78"), ("C", "124", "0.12", "0.51")],
    )
    p("表2-1中的数据只包含有效样本。均值按带符号误差计算，负值表示测量结果小于参考值。")
    t = p("交叉核对时，先由")
    field(t, r" REF FigOne \h", "图1")
    t.add_run("确定重叠窗口，再与")
    field(t, r" REF TabTwoOne \h", "表2-1")
    t.add_run("给出的有效样本数对照。")
    p("2.2 参数估计")
    p("将同一时刻的观测值写成向量。观测模型包含状态量、观测矩阵以及零均值噪声。")
    t = p()
    t._p.append(deepcopy(math[4]))
    t.add_run("\t（2-")
    field(t, r"SEQ 式 \* ARABIC", "1")
    t.add_run("）")
    p("当观测矩阵列满秩且协方差矩阵正定时，可按下式计算加权最小二乘估计。")
    t = p()
    t._p.append(deepcopy(math[5]))
    t.add_run("（2-2）")
    p("表 2.2　复核记录")
    table(
        d,
        ["对象", "复核项", "结果"],
        [("矩阵", "列秩", "满足"), ("编号", "书签引用", "对应"), ("正文", "行内变量", "保留")],
    )
    wide = d.add_section(WD_SECTION_START.NEW_PAGE)
    wide.orientation = WD_ORIENT.LANDSCAPE
    wide.page_width, wide.page_height = Cm(29.7), Cm(21)
    p("2.3 分窗检查")
    p("横向分节列出各站的分窗复核数据。时刻以统一参考历元为零点，误差单位为米。")
    p("续表2-1　各站测距误差统计（按观测窗拆分）")
    table(
        d,
        ["站点", "观测窗", "起点 / s", "终点 / s", "样本数", "均值 / m", "标准差 / m", "复核状态"],
        [
            (station, str(j + 1), str(480 * j), str(480 * j + 470), str(count), avg, sd, "已核对")
            for station, counts, avg, sd in (
                ("A", [44, 44, 42], "0.24", "0.63"),
                ("B", [42, 43, 41], "−0.08", "0.78"),
                ("C", [40, 42, 42], "0.12", "0.51"),
            )
            for j, count in enumerate(counts)
        ],
    )
    p("按各时刻的位置误差计算均方根误差，校验结果不参与模型拟合。")
    t = p()
    t._p.append(deepcopy(math[6]))
    t.add_run("(2-3)")
    if renumber:
        # 故意让两章各有一个表1。相同的手打引用需要判断，书签引用可以直接定位。
        d.core_properties.title = "分章编号与引用 · 合成样例"
        ps = d.paragraphs
        assert ps[14].text.startswith("表2-1") and ps[26].text.startswith("续表2-1")
        ps[13].text = "A 站和 B 站使用同一套校正参数，C 站独立估计慢变偏差。"
        ps[14].runs[0].text = "表1"
        ps[15].clear()
        ps[15].add_run("表")
        ps[15].add_run("1")
        ps[15].add_run("中的数据只包含测距有效样本。正值表示测量结果大于参考值。")
        for r in ps[16].runs:
            if r.text == "表2-1":
                r.text = "表1"
        ps[22].text = "表 2   复核记录"
        ps[26].text = "续表1　各站测距误差统计（按观测窗拆分）"
        ps[9].runs[-1].text = "（1）"
        ps[19].runs[0].text = "\t（"
        for r in ps[19].runs:
            if r.text == "1":
                r.text = "2"
            if (code := r._r.find(W + "instrText")) is not None:
                code.text = r" SEQ 式 \r 2 \* ARABIC "
        ps[21].runs[-1].text = "（3）"
        ps[28].runs[-1].text = "(4)"
        ps[20].text = "式（2）中的观测矩阵列满秩且协方差矩阵正定时，按下式计算加权最小二乘估计。"
        ps[27].text = "利用式（3）的估计结果计算均方根误差，表2记录了复核结论。"
        ps[6].text = "图1中的峰值对应不同观测时刻。接收机工作频率为 1.1 GHz。"
    d.save(path)


if __name__ == "__main__":
    create(Path(sys.argv[1]), renumber="--renumber" in sys.argv)
