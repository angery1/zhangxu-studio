"""非规范文稿与分页复用。所有文稿均在临时目录合成。"""

from zipfile import ZipFile
import json
import pytest
from docx import Document
from docx.shared import Pt
from lxml import etree as ET

from scripts.make_mixed_report import make_mixed_report, floating, graph
from studio.analysis import analyze
from studio.docxio import W, WP, R, VAL, MAIN, digest, read_package
from studio.formatter import format_document
from studio.media import VML, MC, inspect_assets
from studio.presets import ENGINEERING, preset, from_data
from studio.proofstore import ProofStore
from studio.recognition import inspect_source
from studio.references import page_index, _bookmark_reader
from studio.session import State, Settings, calculate, create_source
from studio.stage import includes


def save(d, tmp):
    source = tmp / "test.docx"
    d.save(source)
    return source


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    path = tmp_path_factory.mktemp("mixed") / "mixed.docx"
    make_mixed_report(path)
    return path


def test_unnamed_full_hierarchy_and_images(mixed, tmp_path):
    original = digest(mixed)
    source = create_source(mixed, tmp_path)
    state = State(preset(ENGINEERING))
    book = inspect_source(source, state)
    assert all(b.style in ("Normal", "") for b in book.blocks if b.kind == "paragraph")
    assert [b.level for b in book.blocks if b.heading] == [1, 2, 3, 4, 5, 6, 1, 2, 2]
    assert book.blocks[3].role == "body"
    assert {k: book.counts[k] for k in ("symbol", "float", "media", "math", "levels")} == {
        "symbol": 2,
        "float": 1,
        "media": 8,
        "math": 3,
        "levels": 9,
    }
    assert book.pending == {"7:0", "13:0", "18:0", "21", "22", "24:0"}
    assert book.blocks[10].role == "equation" and not book.blocks[10].assets[0].ask
    assert book.blocks[5].role == "body" and not book.blocks[5].locked
    assert book.blocks[5].assets[0].offset < book.blocks[5].assets[1].offset
    assert not includes(book.blocks[5], "drawing") and not includes(book.blocks[7], "gallery")
    assert book.blocks[16].assets[0].fmt == "SVG" and book.blocks[16].assets[0].fallback.endswith(".png")
    assert len(list(book.filtered("pending", "pdf"))) == 1
    assert book.blocks[18].assets[0].wrap == "wrapSquare"
    assert not list(source.folder.glob("typeset*"))
    with pytest.raises(ValueError):
        book.confirmed()
    entries = book.by_code
    assert not book.decide([entries["21"], entries["7:0"]], "math")
    assert not book.decide([entries["7:0"]], "h1")
    assert book.decide([entries["21"], entries["22"]], "list")
    assert book.restore() == "21"
    assert len(book.pending) == 6
    assert book.restore(False) == "21"
    assert len(book.pending) == 4
    assert book.decide([entries["7:0"], entries["13:0"]], "math")
    assert book.decide([entries["18:0"], entries["24:0"]], "picture")
    assert not book.pending and not state.media
    confirmed = book.confirmed()
    assert confirmed.key() == State.restore(json.loads(json.dumps(confirmed.recipe()))).key()
    check = Settings(tmp_path / "settings")
    check.remember_document(source, confirmed)
    check.save()
    assert "时差" not in check.path.read_text(encoding="utf8")
    restored = Settings(check.folder).recall(source)
    assert not inspect_source(source, restored).pending
    confirmed.profile.settings.add_figure = True
    confirmed.profile.rules["body"].line_mode = "exact"
    confirmed.profile.rules["body"].line = 14
    result, _ = calculate(source, source.next_path(), confirmed, None)
    assert result.stats["formulas"] == 3 and result.stats["figures"] == 3 and result.stats["symbols"] == 2
    assert result.stats["review"] == 0 and not result.stats["added"]
    assert result.proof_key == digest(result.path)
    assert result.blocks[7].role == "body"
    assert result.blocks[5].target["line_mode"] == "atLeast" and result.blocks[7].target["line_mode"] == "atLeast"
    assert result.blocks[13].locked and result.blocks[13].role == "equation"
    assert result.blocks[18].locked and result.blocks[24].locked
    assert result.blocks[21].role == result.blocks[22].role == "list"
    aa = read_package(source.snapshot).document
    bb = read_package(result.path).document
    for tag in (W + "drawing", W + "object", WP + "anchor"):
        assert [ET.tostring(t) for t in aa.iter(tag)] == [ET.tostring(t) for t in bb.iter(tag)]
    for i in (10, 13, 18, 24):
        assert ET.tostring(aa.find(W + "body")[i]) == ET.tostring(bb.find(W + "body")[i])
    with ZipFile(result.path) as after, ZipFile(mixed) as before:
        assert set(after.namelist()) == set(before.namelist())
        assert all(before.read(k) == after.read(k) for k in before.namelist() if k != MAIN)
    assert digest(mixed) == original


def test_preserve_versus_illustration_purpose(mixed, tmp_path):
    state = State(preset(ENGINEERING))
    p = state.profile
    p.settings.add_figure = True
    a = analyze(read_package(mixed), {"13:0": "picture", "16:0": "math", "24:0": "keep", "7:0": "keep"})
    assert not a.blocks[13].locked and a.blocks[13].role == "picture"
    assert a.blocks[16].role == "equation" and a.blocks[16].locked
    assert a.blocks[7].locked
    b = analyze(read_package(mixed), {"5:0": "picture", "5:1": "symbol", "13:0": "symbol"})
    assert b.blocks[5].locked and b.blocks[13].locked and b.blocks[13].role == "symbol"
    r = format_document(
        mixed, tmp_path / "m.docx", p, media_choices={"13:0": "symbol", "18:0": "math", "24:0": "picture"}
    )
    assert not r.stats["added"] and r.blocks[18].locked and not r.blocks[18].modified
    assert r.blocks[24].assets[0].kind == "picture" and not r.blocks[24].modified


@pytest.mark.parametrize(
    "kind,behind,wrap",
    [
        ("wrapSquare", False, "wrapSquare"),
        ("wrapTight", False, "wrapTight"),
        ("wrapTopAndBottom", False, "wrapTopAndBottom"),
        ("wrapThrough", False, "wrapThrough"),
        ("wrapNone", True, "behind"),
        ("wrapNone", False, "front"),
    ],
)
def test_anchor_preservation(tmp_path, kind, behind, wrap):
    d = Document()
    p = d.add_paragraph("浮动图片使用不同环绕方式。")
    floating(p, kind, behind)
    src = save(d, tmp_path)
    cfg = preset(ENGINEERING)
    cfg.settings.add_figure = True
    a = analyze(read_package(src))
    item = a.blocks[0].assets[0]
    assert item.ask and item.wrap == wrap and item.floating
    r = format_document(src, tmp_path / "out.docx", cfg, media_choices={item.key: "picture"})

    def anchor(path):
        return ET.tostring(read_package(path).document.find(".//" + WP + "anchor"))

    assert anchor(src) == anchor(r.path) and r.stats["added"] == 0
    assert r.blocks[0].locked and r.stats["floating"] == 1


def test_native_equation_legacy_and_fallback_are_one_object():
    p = ET.Element(W + "p")
    ac = ET.SubElement(ET.SubElement(p, W + "r"), MC + "AlternateContent")
    choice = ET.SubElement(ac, MC + "Choice")
    d = ET.SubElement(choice, W + "drawing")
    inline = ET.SubElement(d, WP + "inline")
    ET.SubElement(inline, WP + "extent", cx="114300", cy="114300")
    ET.SubElement(inline, WP + "docPr", name="Picture", descr="数学符号")
    ET.SubElement(ET.SubElement(ac, MC + "Fallback"), W + "pict")
    obj = inspect_assets(p, 0, "变量值为", "Normal", 11, {})
    assert len(obj) == 1 and obj[0].kind == "symbol" and not obj[0].ask
    el = ET.SubElement(ET.SubElement(p, W + "r"), W + "object")
    ET.SubElement(el, "{urn:schemas-microsoft-com:office:office}OLEObject", ProgID="Equation.DSMT4")
    asset = inspect_assets(p, 0, "变量值为", "Normal", 11, {})[-1]
    assert asset.fixed and asset.kind == "native"
    legacy = ET.SubElement(ET.SubElement(p, W + "r"), W + "pict")
    shape = ET.SubElement(legacy, VML + "shape", style="width:20mm;height:1.2cm;position:absolute")
    ET.SubElement(shape, VML + "imagedata", {R + "id": "rId99"})
    ET.SubElement(shape, "{urn:schemas-microsoft-com:office:word}wrap", type="tight")
    asset = inspect_assets(p, 2, "", "Normal", 11, {"rId99": ("word/media/right.emf", "EMF")})[-1]
    assert asset.wrap == "wrapTight" and asset.ask and asset.fmt == "EMF"
    assert asset.width == pytest.approx(72 * 2 / 2.54)


def test_chinese_numerals_ambiguous_and_false_decimals(tmp_path):
    d = Document()
    tests = (
        "一",
        "1.1 方案概述",
        "1.1.1标定方法",
        "二、误差估计",
        "2.1 参考窗口",
        "（一）补充说明",
        "三：记录汇总",
        "3.1 条件对照",
        "3.1.1.1 越级标题",
        "0.25 s 记录",
        "1.2 GHz 下行频段",
        "2.5 毫米门限",
        "1.5 × 10⁻³",
        "3.2 年度测量结果",
        "1.2 dB",
        "1.1 输入结束后，开始记录。",
        "3.1.1.1.1.1.1.1.1 九级",
    )
    for value in tests:
        d.add_paragraph(value)
    a = analyze(read_package(save(d, tmp_path))).blocks
    assert [b.role for b in a[:9]] == ["h1", "h2", "h3", "h1", "h2", "h2", "h1", "h2", "h4"]
    assert a[8].review
    assert all(a[i].role == "body" for i in (9, 10, 11, 12, 14, 15))
    assert a[13].role == "h2"
    assert a[-1].role == "h9"


def test_formula_gap_opt_in_and_caption_near_anchor(tmp_path, mixed):
    p = preset(ENGINEERING)
    p.settings.space_equations = True
    p.settings.equation_before, p.settings.equation_after = 5.5, 4.5
    cfg = from_data(p.data())
    assert cfg == p
    p.settings.equation_after = -8
    with pytest.raises(ValueError):
        from_data(p.data())
    result = format_document(mixed, tmp_path / "spacing.docx", cfg, media_choices={"13:0": "math", "7:0": "math"})
    before = read_package(mixed).document.find(W + "body")
    after = read_package(result.path).document.find(W + "body")
    for i in (10, 13):
        assert set(result.blocks[i].modified) == {"段前", "段后"}
        spacing = after[i].find(f"{W}pPr/{W}spacing")
        assert spacing.get(W + "before") == "110" and spacing.get(W + "after") == "90"
        assert spacing.get(W + "lineRule") is None
        assert ET.tostring(after[i].find(f"{W}pPr/{W}jc")) == ET.tostring(before[i].find(f"{W}pPr/{W}jc"))
    assert not result.blocks[18].modified and after[17].find(f"{W}pPr/{W}keepLines") is None
    assert after[16].find(f"{W}pPr/{W}keepNext") is not None
    assert not result.blocks[5].role == "equation"


def test_word_plain_list_level_inference(tmp_path):
    d = Document()
    defs = d.part.numbering_part.element
    a = ET.SubElement(defs, W + "abstractNum", {W + "abstractNumId": "73"})
    for i in range(6):
        n = ET.SubElement(a, W + "lvl", {W + "ilvl": str(i)})
        ET.SubElement(n, W + "start", {VAL: "1"})
        ET.SubElement(n, W + "numFmt", {VAL: "decimal" if i else "chineseCounting"})
        if i:
            ET.SubElement(n, W + "isLgl")
        ET.SubElement(
            n, W + "lvlText", {VAL: "%1、" if not i else ".".join("%" + str(x + 1) for x in range(i + 1))}
        )
    seq = ET.SubElement(defs, W + "num", {W + "numId": "73"})
    ET.SubElement(seq, W + "abstractNumId", {VAL: "73"})
    for i in range(6):
        par = d.add_paragraph("测量设置")
        props = ET.SubElement(par._p.get_or_add_pPr(), W + "numPr")
        ET.SubElement(props, W + "ilvl", {VAL: str(i)})
        ET.SubElement(props, W + "numId", {VAL: "73"})
        d.add_paragraph("测量流程和方法均按登记表记录。")
    src = save(d, tmp_path)
    a = analyze(read_package(src))
    assert [b.role for b in a.blocks[::2]] == ["h1", "h2", "h3", "h4", "h5", "h6"]
    assert [b.list_label for b in a.blocks[::2]] == ["一、", "1.1", "1.1.1", "1.1.1.1", "1.1.1.1.1", "1.1.1.1.1.1"]
    r = format_document(src, tmp_path / "out.docx", preset(ENGINEERING))
    with ZipFile(src) as z, ZipFile(r.path) as y:
        assert z.read("word/numbering.xml") == y.read("word/numbering.xml")
    assert [b.text for b in r.blocks[::2]] == ["测量设置"] * 6
    assert [b.level for b in analyze(read_package(r.path)).blocks[::2]] == list(range(1, 7))


def test_analysis_cache_bound_to_read_only_input(mixed, tmp_path):
    source = create_source(mixed, tmp_path)
    state = State(preset(ENGINEERING))
    book = inspect_source(source, state)
    assert source.plan.hits == 0
    with pytest.raises(ValueError):
        calculate(source, source.next_path(), state, None)
    for key in tuple(book.pending):
        assert book.decide([book.by_code[key]], "keep")
    state = book.confirmed()
    for idx in range(3):
        state.profile.rules["h1"].size += 1
        result, _ = calculate(source, source.next_path(), state, None)
        control = format_document(
            source.snapshot,
            tmp_path / f"control{idx}.docx",
            state.profile,
            state.overrides,
            state.kept,
            media_choices=state.media,
            accepted=state.accepted,
        )
        assert digest(control.path) == result.proof_key
        assert control.stats == result.stats and not book.blocks[0].target
    assert source.plan.hits == 2
    state.media["16:0"] = "math"
    changed, _ = calculate(source, source.next_path(), state, None)
    assert source.plan.hits == 2 and changed.blocks[16].role == "equation"
    source.snapshot.write_bytes(b"changed")
    with pytest.raises(ValueError):
        calculate(source, source.next_path(), state, None)


def test_verified_parts_and_tamper_detection(tmp_path, mixed):
    from studio.docxio import VerifiedParts

    p = State(preset(ENGINEERING))
    source = create_source(mixed, tmp_path)
    store = source.parts = VerifiedParts(source.folder / "verified.zip", source.before_key)
    doc, _ = calculate(source, source.next_path(), p, None)
    assert doc.proof_key == digest(doc.path)
    p.profile.rules["body"].size = 15
    next_doc, _ = calculate(source, source.next_path(), p, None)
    assert next_doc.proof_key == digest(next_doc.path) != doc.proof_key
    with ZipFile(mixed) as first, ZipFile(next_doc.path) as second:
        assert set(first.namelist()) == set(second.namelist())
        assert all(first.read(k) == second.read(k) for k in first.namelist() if k != MAIN)
    with store.path.open("r+b") as file:
        file.seek(77)
        value = file.read(1)
        file.seek(77)
        file.write(bytes([value[0] ^ 1]))
    with pytest.raises(ValueError):
        calculate(source, source.next_path(), p, None)


def test_cache_require_index_and_integrity(tmp_path):
    file = tmp_path / "out.pdf"
    file.write_bytes(b"%PDF-1.4\n" + b"3" * 400)
    output = tmp_path / "view"
    output.mkdir()
    cache = ProofStore(tmp_path, max_files=2, max_bytes=2048)
    cache.put("first", file, "Word")
    assert cache.get("first", output, True) is None
    assert cache.get("first", output, False, "LibreOffice") is None
    got, engine = cache.get("first", output)
    assert got.read_bytes() == file.read_bytes() and engine == "Word"
    page_index(file).write_text('{"pages":[4]}')
    cache.put("second", file, "Word")
    got2, _ = cache.get("second", output, True)
    assert page_index(got2).read_bytes() == page_index(file).read_bytes()
    page_index(cache.records["second"].path).write_bytes(b"wrong")
    assert not cache.get("second", output, True) and "second" not in cache.records
    for name in ("a", "b", "c"):
        cache.put(name, file, "Word")
    assert len(cache.records) == 2 and "a" not in cache.records and got.exists()
    cache.records["c"].path.write_bytes(b"broken")
    assert cache.get("c", output) is None
    cache.clear()
    assert not cache.records


def test_legacy_bookmark_api_fallback():
    trace = []

    class Range:
        def Collapse(self, opt):
            trace.append(("collapse", opt))

        def Information(self, opt):
            trace.append(("page", opt))
            return 5

    class Legacy:
        _oleobj_ = object()

        def Item(self, key):
            from types import SimpleNamespace

            trace.append(key)
            return SimpleNamespace(Range=Range())

    read = _bookmark_reader(Legacy())
    assert read("ref_1") == read("ref_2") == 5
    assert trace == ["ref_1", ("collapse", 1), ("page", 1), "ref_2", ("collapse", 1), ("page", 1)]


def test_inline_symbol_in_heading_and_repeated_picture_decisions(tmp_path):
    d = Document()
    d.add_paragraph("一、模型")
    h = d.add_paragraph("1.1 角度")
    h.add_run().add_picture(graph(), width=Pt(10))
    h.add_run("的估计方法")
    for width in (84, 84, 91):
        p = d.add_paragraph()
        p.add_run().add_picture(graph(), width=Pt(width))
    d.add_paragraph("测试结束。")
    src = create_source(save(d, tmp_path), tmp_path)
    book = inspect_source(src, State(preset(ENGINEERING)))
    assert book.blocks[1].role == "h2" and book.blocks[1].assets[0].kind == "symbol"
    assert book.pending == {"2:0", "3:0", "4:0"}
    matches = book.similar(book.by_code["2:0"])
    assert [e.code for e in matches] == ["2:0", "3:0"]
    assert book.decide(matches, "math")
    assert book.pending == {"4:0"}
    assert book.decide([book.by_code["4:0"]], "picture")
    assert book.decide([book.by_code["3:0"]], "symbol")
    result, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert [b.role for b in result.blocks[1:5]] == ["h2", "equation", "symbol", "picture"]
    root = read_package(result.path).document.find(W + "body")
    assert root[1].find(f"{W}pPr/{W}outlineLvl").get(VAL) == "1"
    assert result.stats["symbols"] == 2 and result.stats["figures"] == 1


def test_automatically_protected_equation_table_identities(tmp_path):
    d = Document()
    t = d.add_table(1, 2)
    t.cell(0, 0).paragraphs[0].add_run().add_picture(graph(), width=Pt(144))
    t.cell(0, 1).text = "（2-1）"
    src = create_source(save(d, tmp_path), tmp_path)
    book = inspect_source(src, State(preset(ENGINEERING)))
    assert book.blocks[0].role == "equation" and book.blocks[0].locked
    assert book.by_code["1:0"].asset.kind == "math" and not book.pending
    assert not book.counts["figure"] and book.stats["image_math"] == 1


def test_table_as_equation_and_revert_require_decisions(tmp_path):
    d = Document()
    t = d.add_table(3, 2)
    t.cell(0, 0).paragraphs[0].add_run().add_picture(graph(), width=Pt(144))
    t.cell(0, 1).text = "关系一"
    src = create_source(save(d, tmp_path), tmp_path)
    book = inspect_source(src, State(preset(ENGINEERING)))
    table = book.by_code["0"]
    assert table.block.kind == "table" and "1:0" in book.pending
    assert book.decide([table], "equation")
    assert not book.pending and not src.unresolved(book.state)
    assert not book.decide([book.by_code["1:0"]], "picture")
    result, _ = calculate(src, src.next_path(), book.confirmed(), None)

    def table_data(path):
        return ET.tostring(read_package(path).document.find(".//" + W + "tbl"))

    assert table_data(src.snapshot) == table_data(result.path)
    assert book.decide([table], "reset")
    assert src.unresolved(book.state) and book.pending
    with pytest.raises(ValueError):
        calculate(src, src.next_path(), book.state, None)
    assert book.decide([table], "keep") and not book.pending
    assert book.restore() == "0" and book.pending


@pytest.mark.parametrize(
    "field,part,safe",
    [
        (" DATE ", "body", False),
        (" TIME ", "header", False),
        (" FILENAME \\p", "footer", False),
        (" REF _Target ", "body", True),
        (" PAGE ", "footer", True),
        (" PAGEREF _Ref21 ", "body", True),
    ],
)
def test_volatile_fields_cache_safety(tmp_path, field, part, safe):
    d = Document()
    p = d.add_paragraph("记录") if part == "body" else getattr(d.sections[0], part).paragraphs[0]
    ET.SubElement(p._p, W + "fldSimple", {W + "instr": field})
    source = create_source(save(d, tmp_path), tmp_path)
    inspect_source(source, State())
    assert source.reusable is safe


def test_protected_external_link_and_malformed_mode(tmp_path):
    from docx.opc.constants import RELATIONSHIP_TYPE as REL
    import re

    d = Document()
    p = d.add_paragraph()
    inline = p.add_run().add_picture(graph(), width=Pt(100))._inline
    link = p.part.relate_to("https://example.invalid/image.png", REL.IMAGE, is_external=True)
    blip = inline.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
    blip.attrib.pop(R + "embed")
    blip.set(R + "link", link)
    src = save(d, tmp_path)
    modified = tmp_path / "external.docx"
    with ZipFile(src) as a, ZipFile(modified, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            if name.endswith(".rels"):
                data = re.sub(b'TargetMode="External"', b'TargetMode=" external "', data)
            b.writestr(name, data)
    pkg = read_package(modified)
    assert pkg.proof_block and not pkg.reusable
    asset = analyze(pkg).blocks[0].assets[0]
    assert asset.fixed and not asset.member and asset.fmt == "外链"


def test_joined_chapter_numbers_in_normal_style_require_corresponding_sections(tmp_path):
    d = Document()
    for t in (
        "监测系统工程报告",
        "一绪论",
        "１．１研究范围",
        "二测量方法",
        "2.1. 试验环境",
        "3试验结果",
        "3.1 实测性能",
        "四\n样本统计",
        "4.1 分组说明",
        "一体化设计",
        "1.1 GHz",
        "三维轨道模型",
        "3.1 空间模型",
        "五次测试",
        "5.1 样本统计",
        "六个样本",
        "两次重复观测",
        "七未验证的短句",
        "正文不带编号。",
    ):
        d.add_paragraph(t)
    a = analyze(read_package(save(d, tmp_path))).blocks
    assert a[0].hint == "title" and a[0].review
    assert [b.role for b in a[1:9]] == ["h1", "h2"] * 4
    assert not any(b.review for b in a[1:9])
    assert all(a[i].role == "body" for i in (9, 10, 11, 13, 15, 16, 17, 18))
    assert a[12].review and a[14].review


def test_one_compact_title_is_routed_to_human_review(tmp_path):
    d = Document()
    for t in ("一研究方案", "1.1 站点选择", "五补充说明"):
        d.add_paragraph(t)
    a = analyze(read_package(save(d, tmp_path))).blocks
    assert [b.role for b in a] == ["h1", "h2", "body"]
    assert a[0].review and not a[1].review


def test_uncertain_inline_image_can_release_an_unstyled_heading_with_undo(tmp_path):
    d = Document()
    d.add_paragraph("一、测量条件")
    p = d.add_paragraph("1.1 增益")
    p.add_run().add_picture(graph(), width=Pt(50), height=Pt(44))
    p.add_run("的换算")
    p = d.add_paragraph("3.1 数据")
    p.add_run().add_picture(graph(), width=Pt(46), height=Pt(43))
    p.add_run("处理")
    src = create_source(save(d, tmp_path), tmp_path)
    state = State(preset(ENGINEERING))
    base = analyze(read_package(src.snapshot))
    assert base.blocks[1].locked and base.blocks[2].locked
    book = inspect_source(src, state)
    assert book.pending == {"1:0", "2:0", "2"}
    assert book.counts["levels"] == 3 and not src.plan.data
    first, second = book.by_code["1:0"], book.by_code["2:0"]
    assert book.decide([first], "symbol")
    assert book.decide([second], "keep")
    assert book.counts["levels"] == 2 and not src.unresolved(book.state)
    assert book.text_held(book.by_code["2"]) and not book.decide([book.by_code["2"]], "body")
    r, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert r.blocks[1].role == "h2" and not r.blocks[1].locked and r.blocks[2].locked
    a = read_package(src.snapshot).document.find(W + "body")
    b = read_package(r.path).document.find(W + "body")
    assert b[1].find(f"{W}pPr/{W}outlineLvl").get(VAL) == "1"
    assert ET.tostring(a[2]) == ET.tostring(b[2])
    assert ET.tostring(a[1].find(".//" + W + "drawing")) == ET.tostring(b[1].find(".//" + W + "drawing"))
    assert book.restore() == "2:0" and src.unresolved(book.state)
    assert book.decide([second], "math") and book.pending == {"2"} and src.unresolved(book.state)
    assert book.decide([book.by_code["2"]], "body")
    r, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert r.blocks[2].role == "body" and not r.blocks[2].locked
    assert book.decide([first], "picture") and book.counts["levels"] == 1
    r, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert r.blocks[1].locked and not r.blocks[1].modified
