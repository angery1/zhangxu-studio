"""真实 DOCX 包级回归测试，不需要安装 Word。"""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.shared import Pt, Cm
from lxml import etree as ET
import pytest

from studio.analysis import analyze, caption, learn
from studio.docxio import MAIN, M, W, VAL, DocumentError, xml, read_package, atomic_output, digest, snapshot
from studio.formatter import format_document, fingerprint
from studio.presets import preset, ENGINEERING, LIGHT, from_data, read_templates, HEADINGS

BASE = Path(__file__).resolve().parents[1]
DEMO = BASE / "studio" / "resources" / "demo.docx"


def prop(node, tag, v=None, **attrs):
    e = ET.SubElement(node, W + tag)
    if v is not None:
        e.set(VAL, str(v))
    for k, v in attrs.items():
        e.set(W + k, str(v))
    return e


def equation():
    return ET.fromstring(f"""<m:oMath xmlns:m="{M[1:-1]}"><m:f>
    <m:num><m:r><m:t>α</m:t></m:r></m:num><m:den><m:r><m:t>τ</m:t></m:r></m:den>
    </m:f></m:oMath>""")


def store(d, tmp, name="source.docx"):
    p = tmp / name
    d.save(p)
    return p


def rewrite(source, target, rewrite_fn):
    with ZipFile(source) as z, ZipFile(target, "w") as o:
        for f in z.namelist():
            o.writestr(f, rewrite_fn(f, z.read(f)))
    return target


def test_demo_integrity_and_roundtrip(tmp_path):
    before = digest(DEMO)
    r = format_document(DEMO, tmp_path / "v.docx", preset())
    assert digest(DEMO) == before
    assert r.stats["headings"] == 13 and r.stats["max_level"] == 6
    assert [r.stats[k] for k in ("formulas", "charts", "tables", "bookmarks", "fields")] == [7, 1, 2, 1, 2]
    assert r.blocks[22].role == "equation" and r.blocks[22].locked
    assert r.blocks[28].role == "h6" and r.blocks[54].role == "body"
    assert r.blocks[58].review and not r.blocks[58].modified
    assert r.blocks[6].formula == 3 and r.blocks[6].modified
    assert all(b.locked for b in r.blocks if b.role == "equation")
    with ZipFile(DEMO) as a, ZipFile(r.path) as b:
        assert a.namelist() == b.namelist()
        assert all(a.read(f) == b.read(f) for f in a.namelist() if f != MAIN)
        assert fingerprint(xml(a.read(MAIN))) == fingerprint(xml(b.read(MAIN))) == r.integrity
    doc = Document(r.path)
    assert len(doc.tables) == 2
    assert doc.paragraphs[0].runs[0].font.size.pt == 18
    result2 = format_document(r.path, tmp_path / "twice.docx", preset())
    assert result2.stats["changed"] == 0
    assert r.path.read_bytes() == result2.path.read_bytes()


def test_template_limits(tmp_path):
    for name in (LIGHT, ENGINEERING, "科研论文"):
        p = preset(name)
        assert from_data(p.data()) == p
    bundled = {p.name: p for p in read_templates(DEMO.with_name("legacy.json"))}
    legacy = bundled["本科毕设论文"]
    assert legacy.name == "本科毕设论文" and legacy.rules["h4"].size == 12
    assert not legacy.rules["h5"].enabled
    opt = bundled["系统默认"].settings
    assert not opt.add_table and not opt.add_figure
    d = preset().data()
    d["rules"]["body"]["size"] = float("nan")
    with pytest.raises(ValueError):
        from_data(d)
    d = preset().data()
    d["rules"]["cell"]["enabled"] = "false"
    with pytest.raises(ValueError):
        from_data(d)


def test_levels_and_not_decimals(tmp_path):
    d = Document()
    for i in range(1, 10):
        d.add_heading(f"样式标题 {i}", i)
    st = d.styles.add_style("自定义任务标题", WD_STYLE_TYPE.PARAGRAPH)
    st.base_style = d.styles["Heading 7"]
    d.add_paragraph("自定义样式", st)
    pp = d.add_paragraph("直接设置大纲")._p.get_or_add_pPr()
    prop(pp, "outlineLvl", 8)
    for i in range(1, 10):
        d.add_paragraph(".".join(["1"] * i) + " 方法与条件")
    for text in (
        "0.05 误差上限",
        "1.25 GHz 采样频率",
        "3.14 是圆周率的近似值。",
        "2026.05.01 试验记录",
        "图 1 显示了采样值。",
        "表 1 给出了参数。",
        "1.2 kg 设备质量",
        "2.5 倍过采样",
        "式（2）为基础模型。",
    ):
        d.add_paragraph(text)
    d.add_paragraph("第十二章 误差分析")
    d.add_paragraph("Chapter 2 System Model")
    d.add_paragraph("1.2.3.4.5.6节标题")
    r = analyze(read_package(store(d, tmp_path)))
    roles = [b.role for b in r.blocks]
    assert roles[:9] == list(HEADINGS)
    assert roles[9:11] == ["h7", "h9"]
    assert roles[11:20] == list(HEADINGS)
    assert set(roles[20:-3]) == {"body"}
    assert roles[-3:] == ["h1", "h1", "h6"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("图 2-1   频谱分布", "figcap"),
        ("表4.1 设备参数", "tabcap"),
        ("表 1 中的数据可知", ""),
        ("图 3 给出了两条曲线。", ""),
        ("Table II Measurement settings", "tabcap"),
        ("Fig. 3. Link model", "figcap"),
        ("Figure 1 shows the case.", ""),
        ("续表 3-1 信道参数", "tabcap"),
        ("附表 A-2 样例", "tabcap"),
        ("按图 1 计算", ""),
    ],
)
def test_caption_classifier(text, expected):
    assert caption(text) == expected


def test_high_confidence_opt_in_captioning(tmp_path, legacy_docs):
    src = legacy_docs / "功能测试_题注测试.docx"
    p = preset()
    p.settings.add_figure = p.settings.add_table = True
    p.settings.three_line = p.settings.repeat_header = True
    first = format_document(src, tmp_path / "one.docx", p)
    second = format_document(first.path, tmp_path / "two.docx", p)
    assert first.stats["added"] == 11 and second.stats["added"] == 0
    assert second.stats["changed"] == 0
    root = read_package(first.path).document
    assert len([e for e in root.iter(W + "instrText") if "SEQ" in e.text]) == 11
    doc = Document(first.path)
    assert len(doc.inline_shapes) == 7
    # 旧稿直接 outlineLvl 偏大一档。Word 对内置 Heading 1–4 实测仍采用 1–4 级。
    assert [b.role for b in first.blocks[:4]] == ["h1", "h2", "h3", "h4"]
    assert first.blocks[3].original["outline"] == 4


def test_protect_toc_revision_fields_and_math(tmp_path):
    d = Document()
    toc = d.add_paragraph()
    prop(toc.add_run()._r, "fldChar", fldCharType="begin")
    prop(toc.add_run()._r, "instrText").text = r' TOC \o "1-9" \h '
    prop(toc.add_run()._r, "fldChar", fldCharType="separate")
    d.add_paragraph("1 绪论\t1")
    p = d.add_paragraph("2 分析\t2")
    prop(p.add_run()._r, "fldChar", fldCharType="end")
    p = d.add_paragraph("修订前")
    prop(prop(prop(p._p, "ins", id=44, author="A"), "r"), "t").text = "修订后"
    p = d.add_paragraph("公式如下 ")
    p._p.append(equation())
    p.add_run("，由下式求得。")
    p = d.add_paragraph()
    p._p.append(equation())
    p.add_run("\t(2-1)")
    p = d.add_paragraph("参见")
    prop(p.add_run()._r, "fldChar", fldCharType="begin")
    prop(p.add_run()._r, "instrText").text = r" REF _Ref123 \h "
    prop(p.add_run()._r, "fldChar", fldCharType="separate")
    p.add_run("表 1").italic = True
    prop(p.add_run()._r, "fldChar", fldCharType="end")
    p.add_run("的数值。")
    p.add_run("2").font.superscript = True
    p.add_run("保留强调").bold = True
    p = d.add_paragraph()
    obj = prop(p.add_run()._r, "object")
    ET.SubElement(obj, "{urn:schemas-microsoft-com:office:office}OLEObject", ProgID="Equation.DSMT4")
    profile = preset()
    profile.rules["body"].line_mode = "exact"
    profile.rules["body"].line = 13
    src = store(d, tmp_path)
    r = format_document(src, tmp_path / "formatted.docx", profile)
    assert [b.role for b in r.blocks] == ["toc", "toc", "toc", "locked", "body", "equation", "body", "equation"]
    assert all(not b.modified for b in r.blocks if b.locked)
    doc = Document(r.path)
    for i in [0, 1, 2, 3, 5, 7]:
        assert doc.paragraphs[i]._p.xml == Document(src).paragraphs[i]._p.xml
    assert doc.paragraphs[4]._p.pPr.spacing.get(W + "lineRule") == "atLeast"
    assert doc.paragraphs[6].runs[4]._r.xml == d.paragraphs[6].runs[4]._r.xml
    assert doc.paragraphs[6].runs[-2].font.superscript and doc.paragraphs[6].runs[-2].font.size is None
    assert doc.paragraphs[6].runs[-1].bold


def test_separate_table_and_body_layout(tmp_path):
    d = Document()
    d.add_paragraph("主文正文段落")
    simple = d.add_table(rows=3, cols=3)
    for i, c in enumerate(simple._cells):
        c.text = f"数据 {i}"
    merged = d.add_table(rows=3, cols=3)
    merged.cell(0, 0).merge(merged.cell(0, 1)).text = "合并表头"
    formula = d.add_table(rows=1, cols=3)
    formula.cell(0, 1).paragraphs[0]._p.append(equation())
    formula.cell(0, 2).text = "(1)"
    p = preset()
    p.settings.three_line = True
    p.settings.table_align = "center"
    p.settings.no_split = True
    p.settings.repeat_header = True
    src = store(d, tmp_path)
    r = format_document(src, tmp_path / "formatted.docx", p)
    doc = Document(r.path)
    assert doc.paragraphs[0].runs[0].font.size.pt == 12
    assert doc.tables[0].cell(0, 0).paragraphs[0].runs[0].font.size.pt == 10.5
    assert doc.tables[0]._tbl.find(".//" + W + "tblHeader") is not None
    assert doc.tables[0]._tbl.find(".//" + W + "tblBorders") is not None
    assert doc.tables[1]._tbl.find(".//" + W + "tblBorders") is None
    assert doc.tables[2]._tbl.xml == Document(src).tables[2]._tbl.xml
    assert any("合并" in b.review for b in r.blocks)


def test_overrides_and_margins(tmp_path):
    p = preset()
    p.settings.margins = True
    p.settings.left = 2.84
    p.rules["h3"].after_unit = "line"
    p.rules["h3"].after = 0.5
    r = format_document(DEMO, tmp_path / "p.docx", p, {58: "h3"}, {8, 31})
    assert r.stats["review"] == 0 and r.blocks[58].role == "h3"
    assert not r.blocks[8].modified and r.blocks[8].skipped
    assert not any(b.modified for b in r.blocks if b.table == 31)
    assert r.stats["margins"] == 1
    d = Document(r.path)
    assert abs(d.sections[0].left_margin.cm - 2.84) < 0.002
    ppr = next(p for p in d.paragraphs if "待核对的观测条件" in p.text)._p.pPr
    assert ppr.spacing.get(W + "afterLines") == "50" and ppr.spacing.get(W + "after") is None
    assert ppr.find(W + "outlineLvl").get(VAL) == "2"
    p.settings.left = 24
    with pytest.raises(DocumentError):
        format_document(DEMO, tmp_path / "bad.docx", p)
    assert not (tmp_path / "bad.docx").exists()


def test_source_no_overwrite_or_double_create(tmp_path):
    d = Document()
    d.add_paragraph("要保护的原稿")
    src = store(d, tmp_path)
    data = src.read_bytes()
    dst = tmp_path / "copy.docx"
    assert snapshot(src, dst) == digest(src)
    with pytest.raises(DocumentError):
        format_document(src, src, preset())
    with pytest.raises(DocumentError):
        atomic_output(b"test", src, src, True)
    with pytest.raises(FileExistsError):
        atomic_output(b"test", dst, src)
    assert src.read_bytes() == dst.read_bytes() == data
    bad = tmp_path / "invalid.docx"
    bad.write_text("not a docx")
    with pytest.raises(DocumentError):
        read_package(bad)


def test_inactive_is_byte_identical(tmp_path):
    p = preset()
    p.settings.bind_caption = False
    for r in p.rules.values():
        r.enabled = False
    res = format_document(DEMO, tmp_path / "clean.docx", p)
    assert res.stats["changed"] == 0
    assert digest(res.path) == digest(DEMO)


def test_learn_reference_and_legacy(tmp_path):
    p = preset()
    p.rules["body"].cn = "仿宋"
    p.rules["body"].size = 13.5
    p.rules["body"].line = 1.75
    p.rules["h5"].size = 11.5
    result = format_document(DEMO, tmp_path / "conv.docx", p)
    learned, counts = learn(result.path)
    assert counts["body"] >= 5 and learned.rules["body"].cn == "仿宋"
    assert learned.rules["body"].size == 13.5 and learned.rules["body"].line == 1.75
    assert learned.rules["h5"].size == 11.5
    assert not learned.rules["h9"].enabled
    assert from_data(learned.data()) == learned


def test_external_object_blocks_word_only(tmp_path):
    def patch(name, data):
        if name.endswith("document.xml.rels"):
            tree = ET.fromstring(data)
            ET.SubElement(
                tree,
                tree[0].tag,
                Id="rId911",
                Type=tree[0].get("Type"),
                TargetMode="External",
                Target="https://example.invalid/test",
            )
            return ET.tostring(tree)
        return data

    src = rewrite(DEMO, tmp_path / "external.docx", patch)
    result = format_document(src, tmp_path / "local.docx", preset())
    assert result.proof_block and result.path.is_file()


@pytest.mark.parametrize("filename", ["功能测试.docx", "功能测试_题注测试.docx", "功能测试_题注测试_styled.docx"])
def test_v4_files(filename, tmp_path, legacy_docs):
    src = legacy_docs / filename
    before = digest(src)
    r = format_document(src, tmp_path / "v5.docx", preset())
    assert r.stats["figures"] == 7 and r.stats["tables"] == 4
    assert digest(src) == before and r.stats["added"] == 0
    assert len(list(read_package(r.path).document.iter(W + "p"))) == r.stats["paragraphs"]


def test_msword_override_of_builtin_levels(tmp_path):
    d = Document()
    d.add_heading("原来的一级", 1)
    d.add_heading("原来的二级", 2)
    d.add_heading("原来的三级", 3)
    d.add_paragraph("晋升六级")
    src = store(d, tmp_path)
    result = format_document(src, tmp_path / "out.docx", preset(), {1: "body", 2: "h5", 3: "h6"})
    reloaded = analyze(read_package(result.path))
    assert [b.role for b in reloaded.blocks] == ["h1", "body", "h5", "h6"]
    assert reloaded.blocks[1].style == "Normal"
    assert reloaded.blocks[2].style.lower() == "heading 5"


def test_deep_automatic_numbering_and_lists(tmp_path):
    d = Document()
    nums = d.part.numbering_part.element
    abstract = prop(nums, "abstractNum", abstractNumId=88)
    for i in range(9):
        lvl = prop(abstract, "lvl", ilvl=i)
        prop(lvl, "numFmt", "decimal")
        if i != 4:
            prop(lvl, "pStyle", "Heading" + str(i + 1))
        prop(lvl, "lvlText", ".".join("%" + str(j + 1) for j in range(i + 1)))
    num = prop(nums, "num", numId=88)
    prop(num, "abstractNumId", 88)
    for i in range(9):
        p = d.add_paragraph("测量方程与噪声假设")
        numpr = prop(p._p.get_or_add_pPr(), "numPr")
        prop(numpr, "ilvl", i)
        prop(numpr, "numId", 88)
    d.add_paragraph("普通列表段落", style="List Number")
    src = store(d, tmp_path)
    r = format_document(src, tmp_path / "out.docx", preset())
    assert [b.role for b in r.blocks] == ["h1", "h2", "h3", "h4", "list", "h6", "h7", "h8", "h9", "list"]
    assert r.blocks[4].hint == "h5" and not r.blocks[4].modified
    assert r.blocks[8].original["num_id"] == "88" and "首行缩进" not in r.blocks[8].modified
    with ZipFile(src) as x, ZipFile(r.path) as y:
        assert x.read("word/numbering.xml") == y.read("word/numbering.xml")


def test_cover_section_and_layout_protection(tmp_path):
    d = Document()
    d.add_paragraph("项目名称  测量报告")
    d.add_paragraph("学生姓名  示例")
    d.add_paragraph("审核日期  2026年")
    d.add_section()
    d.add_heading("数据与方法", 1)
    d.add_paragraph("正文内容。")
    d.sections[1].page_width = Cm(29.7)
    d.sections[1].page_height = Cm(21)
    src = store(d, tmp_path)
    r = format_document(src, tmp_path / "out.docx", preset())
    assert all(b.skipped and not b.modified for b in r.blocks[:3])
    assert r.blocks[-2].modified and r.blocks[-1].modified
    assert len(Document(r.path).sections) == 2
    assert abs(Document(r.path).sections[1].page_width.cm - 29.7) < 0.01


def test_non_destructive_auto_number_reclassification(tmp_path, legacy_docs):
    src = legacy_docs / "功能测试.docx"
    r = format_document(src, tmp_path / "out.docx", preset(), {1: "h6"})
    data = analyze(read_package(r.path))
    b = data.blocks[1]
    assert b.original["num_id"] == "1" and b.original["num_level"] == "1"
    assert b.role == "h6"
    assert "段落样式" in r.blocks[1].modified


def test_sample_character_properties_and_theme(tmp_path):
    d = Document()
    for idx in range(4):
        p = d.add_paragraph()
        r = p.add_run(f"这是一段正文，第 {idx} 段。")
        r.bold = False
        r.italic = True
        prop(r._r.get_or_add_rPr(), "color", "122C53")
    src = store(d, tmp_path, "wordtheme.docx")
    package = read_package(src)
    assert package.theme_fonts["minorAscii"] and package.theme_fonts["minorEastAsia"]
    p, counts = learn(src)
    r = p.rules["body"]
    assert counts["body"] == 4 and r.bold == "off" and r.italic == "on"
    assert r.color == "122C53" and r.en == package.theme_fonts["minorAscii"]
    assert from_data(p.data()) == p


def test_header_field_blocks_office_but_preserves_docx(tmp_path):
    doc = Document()
    doc.add_paragraph("正文保持可编辑。")
    p = doc.sections[0].header.paragraphs[0]
    prop(p._p, "fldSimple", instr=' INCLUDEPICTURE "https://example.invalid/logo" ')
    src = store(doc, tmp_path)
    result = format_document(src, tmp_path / "checked.docx", preset())
    assert result.proof_block
    with ZipFile(src) as a, ZipFile(result.path) as b:
        assert a.read("word/header1.xml") == b.read("word/header1.xml")


def test_reference_with_manual_highlights_and_multiple_sections(tmp_path):
    from studio.analysis import sample_document
    from docx.enum.section import WD_SECTION

    d = Document()
    d.sections[0].left_margin = Cm(3)
    for i in range(6):
        p = d.add_paragraph()
        r = p.add_run("方法 ")
        r.bold = True
        r.font.size = Pt(20)
        p.add_run("这是一段普通说明，内容较长，用于采样。").font.size = Pt(10.5)
    d.add_section(WD_SECTION.NEW_PAGE).left_margin = Cm(4)
    got = sample_document(store(d, tmp_path))
    assert not got.margins and got.profile.rules["body"].size == 10.5
    assert got.profile.rules["body"].bold == "keep"


def test_builtin_list_label_only_headings_in_old_document(tmp_path, legacy_docs):
    src = legacy_docs / "功能测试.docx"
    f = format_document(src, tmp_path / "checked.docx", preset())
    labels = [b.list_label for b in f.blocks if b.heading]
    assert labels == ["第1章", "1.1.", "1.1.1.", "1.1.1.1.", "第2章", "2.1.", "2.1.1.", "2.1.1.1."]
    assert not f.blocks[0].text and f.blocks[0].display == "第1章"
    assert not analyze(read_package(f.path)).blocks[0].text
    with ZipFile(src) as a, ZipFile(f.path) as b:
        assert a.read("word/numbering.xml") == b.read("word/numbering.xml")


def test_start_override_and_roman_numeric_levels(tmp_path, legacy_docs):
    src = legacy_docs / "功能测试.docx"

    def patch(name, data):
        if name == "word/numbering.xml":
            tree = xml(data)
            levels = list(tree.iter(W + "lvl"))
            levels[0].find(W + "numFmt").set(VAL, "upperRoman")
            override = prop(tree.find(W + "num"), "lvlOverride", ilvl="0")
            prop(override, "startOverride", "6")
            return ET.tostring(tree)
        return data

    got = analyze(read_package(rewrite(src, tmp_path / "levels.docx", patch)))
    assert got.blocks[0].list_label == "第VI章"
    assert got.blocks[1].list_label == "6.1."
    heads = [b for b in got.blocks if b.heading]
    assert heads[4].list_label == "第VII章"
    assert heads[5].list_label == "7.1."


def test_scientific_tokens_and_appendix_headings(tmp_path):
    d = Document()
    for txt in (
        "2.4 GHz下行频段",
        "1.6 dBm发射功率",
        "3.25 ms单程时延",
        "1.20 毫米间隔",
        "24.12.28 试验日志",
        "10.2.1 星历更新",
        "10.2.1.1 16QAM 调制",
        "附录 A 参数表",
        "A.1 输入参数",
        "A.1.1.1.1 连续性检查",
    ):
        d.add_paragraph(txt)
    doc = analyze(read_package(store(d, tmp_path)))
    assert [b.role for b in doc.blocks] == ["body"] * 5 + ["h3", "h4", "appendix", "h2", "h5"]


def test_character_styles_protect_subscripts_and_symbol_fonts(tmp_path):
    doc = Document()
    raised = doc.styles.add_style("变量位置", WD_STYLE_TYPE.CHARACTER)
    raised.font.superscript = True
    cite = doc.styles.add_style("引用数字", WD_STYLE_TYPE.CHARACTER)
    cite.base_style = raised
    symbol = doc.styles.add_style("符号", WD_STYLE_TYPE.CHARACTER)
    symbol.font.name = "Symbol"
    p = doc.add_paragraph("仿真变量及其来源")
    p.add_run("[3]", cite)
    p.add_run("Ω", symbol)
    src = store(doc, tmp_path)
    dest = tmp_path / "out.docx"
    format_document(src, dest, preset())

    def runs(path):
        return [ET.tostring(r) for r in read_package(path).document.iter(W + "r")]

    before, after = runs(src), runs(dest)
    assert before[0] != after[0] and before[1:] == after[1:]
