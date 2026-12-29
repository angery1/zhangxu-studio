"""5.1 纸面格式、隐私边界与多节排版。仅使用合成数据和仓库自带示例。"""

from dataclasses import asdict
from zipfile import ZipFile
import json
from lxml import etree as ET
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.shared import Cm, Pt, RGBColor

from studio.analysis import analyze, sample_document
from studio.changes import compare_results
from studio.docxio import W, VAL, read_package, digest
from studio.formatter import format_document
from studio.presets import BUILTINS, ENGINEERING, MANUAL, HEADINGS, from_data, preset
from studio.session import create_source, calculate, State
from studio.visual import ASSETS


def test_black_text_and_heading_measurements(tmp_path):
    d = Document()
    for i in range(1, 10):
        p = d.add_heading("测试标题", i)
        rp = p.runs[0]._r.get_or_add_rPr()
        color = ET.SubElement(rp, W + "color")
        color.set(VAL, "DD3300")
        color.set(W + "themeColor", "accent1")
        color.set(W + "themeTint", "28")
        fill = ET.SubElement(rp, "{http://schemas.microsoft.com/office/word/2010/wordml}textFill")
        ET.SubElement(fill, "{http://schemas.microsoft.com/office/word/2010/wordml}noFill")
    p = d.add_paragraph()
    p.add_run("这段正文需要规范字体。").font.color.rgb = RGBColor(90, 50, 10)
    p.add_run("保留加粗强调。").bold = True
    d.add_paragraph("图 1  仿真结果", style="Caption")
    d.add_paragraph("表 1  观测参数", style="Caption")
    d.add_paragraph("（1）列表内容。")
    table = d.add_table(rows=2, cols=2)
    table.cell(1, 0).text = "下一组"
    table.cell(1, 1).text = "4"
    table.cell(0, 0).text = "数据"
    table.cell(0, 1).text = "2"
    source = tmp_path / "input.docx"
    d.save(source)
    dest = tmp_path / "out.docx"
    result = format_document(source, dest, preset(ENGINEERING))
    out = analyze(read_package(dest))
    assert result.stats["headings"] == 9
    for i, (block, node) in enumerate(zip(out.blocks[:9], out.nodes[:9])):
        assert block.role == list(HEADINGS)[i]
        assert block.original["size"] == (14 if i < 3 else 12)
        assert block.original["bold"]
        pp = node.find(W + "pPr")
        assert pp.find(W + "keepNext") is not None and pp.find(W + "keepLines") is not None
        space = pp.find(W + "spacing")
        assert space.get(W + "line") == ("578" if not i else "415" if i < 3 else "360")
        if i == 0:
            assert space.get(W + "beforeLines") == space.get(W + "afterLines") == "50"
        assert not node.findall(".//{http://schemas.microsoft.com/office/word/2010/wordml}textFill")
    for r in read_package(dest).document.iter(W + "r"):
        if r.find(W + "t") is not None:
            assert r.find(W + "rPr/" + W + "color").attrib == {VAL: "000000"}
    body = out.blocks[9].original
    assert (body["cn"], body["en"], body["size"], body["indent"], body["align"], body["line"]) == (
        "宋体",
        "Times New Roman",
        12,
        2,
        "both",
        1.5,
    )
    assert Document(dest).paragraphs[9].runs[1].bold
    for b in out.blocks[10:12]:
        q = b.original
        assert (q["cn"], q["size"], q["align"], q["line_mode"], q["line"]) == (
            "黑体",
            12,
            "center",
            "exact",
            30,
        )
    again = format_document(dest, tmp_path / "again.docx", preset(ENGINEERING))
    assert again.path.read_bytes() == dest.read_bytes()


def test_landscape_margin_roundtrip(tmp_path):
    d = Document()
    d.sections[0].page_width = Cm(21)
    d.sections[0].page_height = Cm(29.7)
    d.add_paragraph("竖排版面。")
    landscape = d.add_section()
    landscape.orientation = WD_ORIENT.LANDSCAPE
    landscape.page_width = Cm(29.7)
    landscape.page_height = Cm(21)
    d.add_paragraph("宽表及横向正文。")
    src = tmp_path / "mix.docx"
    d.save(src)
    out = format_document(src, tmp_path / "rotated.docx", preset(ENGINEERING))
    pkg = read_package(out.path)
    dims = [
        tuple(int(e.get(W + k)) for k in ("top", "bottom", "left", "right"))
        for e in pkg.document.iter(W + "pgMar")
    ]
    assert dims == [(1440, 1440, 1800, 1800), (1800, 1800, 1440, 1440)]
    assert list(pkg.document.iter(W + "pgSz"))[-1].get(W + "orient") == "landscape"
    learned = sample_document(out.path)
    assert learned.rotate_margins and learned.margins == {
        "top": 2.54,
        "bottom": 2.54,
        "left": 3.175,
        "right": 3.175,
    }


def test_extraction_does_not_remember_file_or_prose(tmp_path):
    d = Document()
    d.core_properties.author = "FakeAuthor7712"
    d.core_properties.title = "ExampleHidden8374"
    for _ in range(2):
        p = d.add_paragraph()
        t = p.add_run("本行只含测试词 SyntheticBody9202。")
        t.font.size = Pt(12)
    src = tmp_path / "SyntheticFile5527.docx"
    d.save(src)
    before = digest(src)
    got = sample_document(src)
    assert got.profile.name == "样稿方案"
    data = json.dumps(asdict(got), ensure_ascii=False, default=list)
    for v in (src.stem, str(tmp_path), "FakeAuthor7712", "ExampleHidden8374", "SyntheticBody9202", before):
        assert v not in data
    assert list(tmp_path.iterdir()) == [src] and digest(src) == before


def test_manual_mode_keeps_whole_package_intact(tmp_path):
    original = ASSETS / "demo.docx"
    p = preset(MANUAL)
    result = format_document(original, tmp_path / "copy.docx", p)
    assert result.path.read_bytes() == original.read_bytes()
    p.rules["h6"].enabled = True
    changed = format_document(original, tmp_path / "one.docx", p)
    revision = compare_results(result, changed, MANUAL, MANUAL)
    assert revision.ids == (28,) and not revision.page_change
    again = format_document(original, tmp_path / "same.docx", p)
    assert not compare_results(changed, again, MANUAL, MANUAL).ids


def test_reference_pairing_excludes_protected_items(tmp_path):
    doc = Document()
    doc.add_paragraph("参考文献")
    for i in range(1, 7):
        doc.add_paragraph(f"[{i}] 某作者. 样例[J]. 期刊, 2025.")
    src = tmp_path / "refs.docx"
    doc.save(src)
    result = format_document(src, tmp_path / "refs-done.docx", preset())
    assert [b.id for b in result.blocks if "末两条文献同页" in b.modified] == [5]
    other = format_document(src, tmp_path / "exclude.docx", preset(), skip={6})
    assert all("末两条文献同页" not in b.modified for b in other.blocks)


def test_cached_demo_matches_actual_styles_and_objects(tmp_path):
    src = create_source(ASSETS / "demo.docx", tmp_path, True)
    protected = []
    for name, file in zip(
        BUILTINS, ("typeset", "engineering", "headings", "original", "engineering-math"), strict=True
    ):
        profile = preset(name)
        assert from_data(profile.data()) == profile
        result, cache = calculate(src, src.next_path(), State(profile), lambda *_: None)
        assert cache == (ASSETS / "original.pdf", ASSETS / (file + ".pdf"), "Word")
        protected.append(result.integrity)
        with ZipFile(src.original) as a, ZipFile(result.path) as b:
            assert all(a.read(k) == b.read(k) for k in a.namelist() if k != "word/document.xml")
    assert len(set(protected)) == 1
    profile = preset(ENGINEERING)
    profile.rules["h6"].size = 23
    _, cache = calculate(src, src.next_path(), State(profile), lambda *_: None)
    assert cache is None
