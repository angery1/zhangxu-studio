"""真实 DOCX 回归。图表编号、交叉引用、原生数学、横竖分节与保留边界。"""

from __future__ import annotations

from docx import Document
from docx.enum.section import WD_SECTION_START
from docx.shared import Cm
from lxml import etree as ET
import pytest

from studio.analysis import analyze, caption
from studio.docxio import W, M, read_package
from studio.formatter import format_document
from studio.presets import ENGINEERING, from_data, preset
from studio.recognition import inspect_source
from studio.session import create_source, State


@pytest.mark.parametrize(
    "text",
    [
        "表2-1",
        "表2-1 实测误差",
        "表 2-1  实测误差",
        "表2.1 信号质量",
        "表 2 – 1　输出",
        "表2－1典型参数",
        "表（２－１） 接收通道",
        "表2-1（续）",
        "续表2-1",
        "附表 A.2 站点",
        "表Ⅰ　采样序列",
        "Table 2-1. Power levels",
        "Tab. IV Response",
        "表2-1 中心频率",
        "表二·一 频带条件",
    ],
)
def test_table_captions(text):
    assert caption(text) == "tabcap"


@pytest.mark.parametrize(
    "text",
    [
        "图1接收机",
        "图1 总体设计",
        "图1-1 轨迹",
        "图 1 - 2 分组",
        "图1.2(a) 波束",
        "图二 频谱",
        "图１－１（ａ）　频率分布",
        "附图B-2 模型",
        "Fig. 1. Model",
        "Figure 2–1: Test bed",
    ],
)
def test_figure_variants(text):
    assert caption(text) == "figcap"


@pytest.mark.parametrize(
    "text",
    [
        "表2-1中的数据可知",
        "表2-1中列出的结果",
        "表2-1中每行代表不同站点",
        "表2-1可知",
        "表2-1 所列参数",
        "表 2-1 和表2-2均采用该格式",
        "表2-1至表2-4",
        "由表2-1可得",
        "表2-1为实验参数",
        "图1-1和图1-2",
        "Table 2-1 shows the result.",
        "表2-1列出了门限",
        "图1所示",
        "图2.1显示接收时间",
        "表2-1数据表明",
        "图像1 仅为示例",
        "图1中各符号的含义",
        "图1至图4",
        "图1、图2",
        "图2-1 的数据",
        "图1可见",
        "表格1高度",
    ],
)
def test_caption_discards_references(text):
    assert not caption(text, nearby=True)


def eq(p, group=False):
    parent = ET.SubElement(p._p, M + "oMathPara") if group else p._p
    if group:
        ET.SubElement(ET.SubElement(parent, M + "oMathParaPr"), M + "jc", {M + "val": "left"})
    m = ET.SubElement(parent, M + "oMath")
    for token in ("x", "=", "α", "−", "β"):
        ET.SubElement(ET.SubElement(m, M + "r"), M + "t").text = token
    return m


def field(p, code, result):
    def char(kind):
        ET.SubElement(p.add_run()._r, W + "fldChar", {W + "fldCharType": kind})

    char("begin")
    for s in (code[:2], code[2:]):
        ET.SubElement(p.add_run()._r, W + "instrText").text = s
    char("separate")
    p.add_run(result)
    char("end")


def save(d, tmp_path):
    src = tmp_path / "study.docx"
    d.save(src)
    return src


def plan():
    p = preset(ENGINEERING)
    o = p.settings
    o.tabcap_label_gap = "none"
    o.tabcap_title_gap = "one"
    o.tabcap_join = "-"
    o.figcap_label_gap = "one"
    o.figcap_title_gap = "wide"
    o.figcap_join = "."
    o.space_equations = True
    o.space_image_equations = False
    o.equation_keep = True
    o.equation_align = "center"
    o.equation_minimum = 16
    o.equation_number_right = True
    o.equation_size = 12
    return from_data(p.data())


def _body(path):
    return read_package(path).document.find(W + "body")


def test_edit_split_runs_table21_bookmarks_fields_and_idempotence(tmp_path):
    d = Document()
    p = d.add_paragraph()
    for part in ("表", "　", "2", ".", "1", "  ", "条件"):
        p.add_run(part)
    d.add_table(2, 2)
    d.add_paragraph("表2-1中的数据用于计算。")
    d.add_paragraph("图1-2结果")
    p = d.add_paragraph()
    ET.SubElement(p._p, W + "bookmarkStart", {W + "name": "T", W + "id": "2"})
    p.add_run("表 2-")
    field(p, "SEQ 表", "1")
    ET.SubElement(p._p, W + "bookmarkEnd", {W + "id": "2"})
    p.add_run("　　基带带宽")
    p = d.add_paragraph()
    field(p, r"REF T \h", "表2-1")
    p.add_run(" 工程报告中的引用")
    src = save(d, tmp_path)
    before = _body(src)
    result = format_document(src, tmp_path / "out.docx", plan())
    after = _body(result.path)
    assert result.blocks[0].role == "tabcap" and result.blocks[0].caption_text == "表2-1 条件"
    assert after[0].find(f"{W}pPr/{W}keepNext") is not None
    assert after[0].find(f"{W}pPr/{W}autoSpaceDN").get(W + "val") == "0"
    assert [b.role for b in result.blocks[-4:]] == ["body", "figcap", "tabcap", "body"]
    assert ["".join(n.text or "" for n in node.iter(W + "t")) for node in after if node.tag == W + "p"] == [
        "表2-1 条件",
        "表2-1中的数据用于计算。",
        "图 1.2　结果",
        "表2-1 基带带宽",
        "表2-1 工程报告中的引用",
    ]
    for tag in ("instrText", "fldChar", "bookmarkStart", "bookmarkEnd"):
        assert list(map(ET.tostring, before.iter(W + tag))) == list(map(ET.tostring, after.iter(W + tag)))
    assert result.stats["caption_gaps"] == 3
    second = format_document(result.path, tmp_path / "again.docx", plan())
    assert not second.stats["changed"]


def test_separate_math_number_tabs_and_groups(tmp_path):
    d = Document()
    p = d.add_paragraph("测量值为")
    eq(p)
    p.add_run("，单位为秒。")
    p = d.add_paragraph()
    eq(p)
    p.add_run("（2-1）")
    eq(d.add_paragraph(), True)
    sec = d.add_section(WD_SECTION_START.NEW_PAGE)
    sec.page_width, sec.page_height = Cm(29.7), Cm(21)
    p = d.add_paragraph()
    eq(p)
    p.add_run("\t（2-")
    field(p, " SEQ 式 ", "2")
    p.add_run("）")
    src = save(d, tmp_path)
    result = format_document(src, tmp_path / "out.docx", plan())
    a, b = _body(src), _body(result.path)
    assert result.stats["inline_math"] == 1 and result.stats["numbered_math"] == 2
    assert result.stats["math_formatted"] == 3
    assert [t.text for t in a.iter(M + "t")] == [t.text for t in b.iter(M + "t")]
    assert list(map(ET.tostring, a[0].iter(M + "oMath"))) == list(map(ET.tostring, b[0].iter(M + "oMath")))
    assert b[2].find(f".//{M}jc").get(M + "val") == "center"
    assert all(e.get(W + "val") == "24" for e in b[2].iter(W + "sz"))
    positions = []
    for i in (1, 4):
        tabs = b[i].findall(f"{W}pPr/{W}tabs/{W}tab")
        assert [e.get(W + "val") for e in tabs] == ["center", "right"]
        assert len(b[i].findall(f"{W}r/{W}tab")) == 2
        assert int(tabs[0].get(W + "pos")) == int(tabs[1].get(W + "pos")) // 2
        positions.append(int(tabs[1].get(W + "pos")))
    assert positions[1] > positions[0]
    assert list(map(ET.tostring, a.iter(W + "instrText"))) == list(map(ET.tostring, b.iter(W + "instrText")))
    second = format_document(result.path, tmp_path / "again.docx", plan())
    assert second.stats["changed"] == 0
    assert ET.tostring(b) == ET.tostring(_body(second.path))


def test_text_equation_requires_confirmation_and_can_skip_native(tmp_path):
    d = Document()
    d.add_paragraph("y = ax + b")
    d.add_paragraph("f = 1.1 GHz")
    eq(d.add_paragraph())
    source = create_source(save(d, tmp_path), tmp_path)
    book = inspect_source(source, State(plan()))
    assert book.pending == {"0"}
    assert book.by_code["0"].proposed == "equation"
    assert book.decide([book.by_code["0"]], "accept")
    assert book.decide([book.by_code["2"]], "keep")
    state = book.confirmed()
    r = format_document(source.snapshot, tmp_path / "ok.docx", state.profile, state.overrides, state.kept)
    assert r.blocks[0].role == "equation" and r.blocks[0].modified
    assert r.blocks[1].role == "body"
    assert r.blocks[2].skipped and not r.blocks[2].modified


def test_prose_data_table_is_not_equation_grid(tmp_path):
    d = Document()
    t = d.add_table(2, 3)
    t.cell(0, 0).text = "序号"
    t.cell(1, 0).text = "(1)"
    eq(t.cell(1, 1).paragraphs[0])
    assert analyze(read_package(save(d, tmp_path))).blocks[0].role == "table"


def test_second_chapter_new_table_label(tmp_path):
    d = Document()
    d.add_paragraph("一、方案说明")
    d.add_paragraph("本章建立测距模型。")
    d.add_paragraph("二、试验验证")
    d.add_table(2, 2)
    profile = plan()
    profile.settings.add_table = True
    profile.settings.chapter = True
    result = format_document(save(d, tmp_path), tmp_path / "out.docx", profile)
    after = _body(result.path)
    cap = after.find(W + "tbl").getprevious()
    assert "".join(t.text or "" for t in cap.iter(W + "t")) == "表2-1"
    assert "SEQ 表章2 " in "".join(t.text or "" for t in cap.iter(W + "instrText"))
    assert cap.find(f"{W}pPr/{W}autoSpaceDN").get(W + "val") == "0"
    next_doc = format_document(result.path, tmp_path / "again.docx", profile)
    assert len(list(_body(next_doc.path).iter(W + "instrText"))) == 1
    assert [b.role for b in next_doc.blocks].count("tabcap") == 1


def test_word_eq_in_sentence_stays_inline(tmp_path):
    d = Document()
    p = d.add_paragraph("测量偏差为")
    field(p, r" EQ \f(1,2) ", "1/2")
    p.add_run("米。")
    field(d.add_paragraph(), r" EQ \f(1,2) ", "1/2")
    p = d.add_paragraph("时间步长为")
    fld = ET.SubElement(p._p, W + "fldSimple", {W + "instr": r" EQ \f(1,2) "})
    ET.SubElement(ET.SubElement(fld, W + "r"), W + "t").text = "1/2"
    p.add_run("秒。")
    result = format_document(save(d, tmp_path), tmp_path / "out.docx", plan())
    assert [b.role for b in result.blocks] == ["body", "equation", "body"]
    assert result.stats["eq_fields"] == 3 and result.stats["inline_math"] == 2
    assert result.stats["math_formatted"] == 0
    assert len(list(_body(result.path).iter(W + "fldChar"))) == 6
    assert len(list(_body(result.path).iter(W + "fldSimple"))) == 1


def test_simple_number_table_has_no_formula(tmp_path):
    d = Document()
    d.add_table(1, 1).cell(0, 0).text = "(1)"
    assert analyze(read_package(save(d, tmp_path))).blocks[0].role == "table"
