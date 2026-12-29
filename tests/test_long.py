"""长篇工程稿的部件与分页回归。样本由测试独立构造，无需启动 Office。"""

from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Cm
from lxml import etree as ET
import pytest

from studio.docxio import W, WP, MAIN, M, read_package, DocumentError
from studio.formatter import format_document
from studio.flow import A, SizeEdits
from studio.presets import ENGINEERING, preset, from_data, MANUAL
from studio.references import page_index, page_references, synced_copy, collect_pages
from studio.session import State
from studio.visual import ASSETS


def tag(node, element, **values):
    return ET.SubElement(node, W + element, {W + k: str(v) for k, v in values.items()})


def add_bookmark(par, name="site_a", num=3):
    tag(par._p, "bookmarkStart", name=name, id=num)
    par.add_run("检查点")
    tag(par._p, "bookmarkEnd", id=num)


def field(p, code, cached="19", locked=False):
    tag(p.add_run()._r, "fldChar", fldCharType="begin", fldLock=int(locked))
    tag(p.add_run()._r, "instrText").text = code
    tag(p.add_run()._r, "fldChar", fldCharType="separate")
    text = p.add_run(cached)
    tag(p.add_run()._r, "fldChar", fldCharType="end")
    return text


def simple_doc():
    d = Document()
    sec = d.sections[0]
    sec.page_width = Cm(21)
    sec.page_height = Cm(29.7)
    d.add_heading("1 测试方法", 1)
    return d


def format_doc(d, tmp_path, profile=None, **kwargs):
    src = tmp_path / "input.docx"
    d.save(src)
    return format_document(src, tmp_path / "output.docx", profile or preset(ENGINEERING), **kwargs)


def data_table(d, n=4):
    t = d.add_table(n, 3)
    t.autofit = False
    for i, c in enumerate(t.columns):
        c.width = Cm(6)
        for j, tc in enumerate(c.cells):
            tc.width = Cm(6)
            tc.text = f"R{j}C{i}"
    return t


def cols(t):
    return [int(e.get(W + "w")) for e in t.iter(W + "gridCol")]


def test_engineering_geometry_and_tabs_by_section(tmp_path):
    d = simple_doc()
    data_table(d)
    d.add_paragraph("表 1 给出对应的观测记录，单位为秒。")
    wide = d.add_section()
    wide.orientation = WD_ORIENT.LANDSCAPE
    wide.page_width = Cm(29.7)
    wide.page_height = Cm(21)
    d.add_heading("2 横向记录", 1)
    data_table(d, 14)
    r = format_doc(d, tmp_path)
    a = read_package(r.path).document
    first, last = a.iter(W + "tbl")
    assert len(r.stats["section_sizes"]) == 2
    assert r.stats["tables_fitted"] == 1 and r.stats["tables_kept"] == 1
    assert r.stats["table_notes_kept"] == 1
    assert sum(cols(first)) == int(Cm(21).twips) - 2 * int(Cm(3.175).twips) - 16
    assert all(n == Cm(6).twips for n in cols(last))
    for row in first.findall(W + "tr"):
        assert [int(x.get(W + "w")) for x in row.iter(W + "tcW")] == cols(first)
        assert len(list(row.iter(W + "keepNext"))) == 3
    assert not list(last.iter(W + "keepNext"))
    assert first.getnext().find(f"{W}pPr/{W}keepLines") is not None
    assert any("节末表格与说明同页" in b.modified for b in r.blocks)


@pytest.mark.parametrize("special", ["merge", "skip", "multicol", "exact", "no_options", "one_cell"])
def test_preserve_nonstandard_geometry(tmp_path, special):
    d = simple_doc()
    t = data_table(d)
    if special == "merge":
        t.cell(1, 0).merge(t.cell(2, 0))
    if special == "multicol":
        d.sections[0]._sectPr.find(W + "cols").set(W + "num", "2")
    if special == "exact":
        tag(t.rows[0]._tr.get_or_add_trPr(), "trHeight", val=400, hRule="exact")
    opts = preset(ENGINEERING) if special != "no_options" else preset(MANUAL)
    orig = cols(t._tbl)
    skip = {1} if special == "skip" else {2} if special == "one_cell" else set()
    result = format_doc(d, tmp_path, opts, skip=skip)
    table = read_package(result.path).document.find(f"{W}body/{W}tbl")
    assert cols(table) == orig
    assert not result.stats.get("tables_fitted") and not result.stats.get("tables_kept")
    if special == "skip":
        assert all(b.skipped for b in result.blocks[1:])


@pytest.mark.parametrize(
    "width,height,crop,expect",
    [(20, 6, False, True), (8, 31, False, True), (6, 5, False, False), (20, 7, True, False)],
)
def test_scale_only_eligible_images(tmp_path, width, height, crop, expect):
    d = simple_doc()
    with ZipFile(ASSETS / "demo.docx") as z:
        media = next(n for n in z.namelist() if n.startswith("word/media/") and n.endswith(".png"))
        png = z.read(media)
    shape = d.add_paragraph().add_run().add_picture(BytesIO(png), width=Cm(width), height=Cm(height))
    if crop:
        node = shape._inline.find(".//{http://schemas.openxmlformats.org/drawingml/2006/picture}blipFill")
        ET.SubElement(node, A + "srcRect", l="700")
    d.add_paragraph("图 1 记录曲线")
    result = format_doc(d, tmp_path)
    root = read_package(result.path).document
    frame = next(root.iter(WP + "extent"))
    inner = next(root.iter(A + "ext"))
    w, h = int(frame.get("cx")), int(frame.get("cy"))
    assert w <= Cm(width) and h <= Cm(height)
    assert (w < Cm(width)) == expect and (h < Cm(height)) == expect
    assert all(inner.get(k) == frame.get(k) for k in ("cx", "cy"))
    assert abs(w / h - width / height) < 1e-5
    assert bool(result.stats.get("pictures_fitted")) == expect
    if crop:
        assert result.blocks[1].review
    with ZipFile(result.path) as z:
        assert z.read(next(n for n in z.namelist() if n.startswith("word/media/"))) == png


def test_only_allow_audited_size_changes():
    edit = SizeEdits()
    pic = ET.Element(WP + "extent", cx="30")
    with pytest.raises(DocumentError):
        edit.resize(pic, "cx", 34)
    with pytest.raises(DocumentError):
        edit.resize(ET.Element(W + "t", cx="30"), "cx", 10)
    edit.resize(pic, "cx", 15)
    assert edit.check(lambda e, _: e.get("cx"), pic, ()) == "30"
    assert pic.get("cx") == "15"
    pic.set("cx", "16")
    with pytest.raises(DocumentError):
        edit.check(lambda *_: 0, pic, ())


def test_locked_unknown_and_ambiguous_fields_are_never_replaced(tmp_path):
    d = simple_doc()
    add_bookmark(d.add_paragraph())
    add_bookmark(d.add_paragraph(), "other", 12)
    add_bookmark(d.add_paragraph(), "Other", 16)
    p = d.add_paragraph("详见第 ")
    field(p, r' PAGEREF "site_a" \h \* MERGEFORMAT ', cached="12")
    field(p, r" PAGEREF site_a \p ")
    field(p, "PAGEREF site_a", locked=True)
    field(p, "PAGEREF site_a", cached="IV")
    field(p, "PAGEREF site_a", cached="1-2")
    field(p, "PAGEREF missing")
    field(p, "PAGEREF other")
    field(p, "REF site_a")
    field(p, "PAGEREF site_a", cached="0")
    tag(p._p, "fldSimple", instr="PAGEREF site_a")
    r = format_doc(d, tmp_path)
    tree = read_package(r.path).document
    refs = page_references(tree)
    assert [x.text.text for x in refs] == ["12"]
    assert r.reference_ids == (0,)
    tag(tree.find(f"{W}body/{W}p/{W}r"), "fldChar", fldCharType="begin")
    assert not page_references(tree)


def with_refs():
    d = simple_doc()
    p = d.add_paragraph()
    tag(p.add_run()._r, "fldChar", fldCharType="begin")
    tag(p.add_run()._r, "instrText").text = r' TOC \o "1-3" \h '
    tag(p.add_run()._r, "fldChar", fldCharType="separate")
    p.paragraph_format.tab_stops.add_tab_stop(Cm(19), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    p.add_run("2 数据处理\t")
    field(p, r"PAGEREF site_a \h", "10")
    tag(d.add_paragraph().add_run()._r, "fldChar", fldCharType="end")
    title = d.add_heading("2 数据处理", 1)
    add_bookmark(title)
    p = d.add_paragraph("结果见第 ")
    field(p, "PAGEREF site_a", "10")
    p.add_run(" 页的采样记录。")
    return d


def test_toc_width_follows_margins_and_skip_survives_pageref_sync(tmp_path):
    r = format_doc(with_refs(), tmp_path, skip={4})
    assert r.stats["toc_fitted"] == 1 and r.stats["page_refs"] == 1
    assert r.reference_ids == (0,)
    body = read_package(r.path).document
    toc = r.blocks[1]
    assert toc.locked and toc.modified and toc.target["line"] == 1.25
    tab = body.find(f".//{W}tabs/{W}tab")
    assert int(tab.get(W + "pos")) == Cm(21).twips - 2 * Cm(3.175).twips
    assert r.blocks[4].cross_reference and r.blocks[4].skipped
    pdf = tmp_path / "checked.pdf"
    pdf.touch()

    class Range:
        def Collapse(self, arg):
            assert arg == 1

        def Information(self, arg):
            return 14

    doc = SimpleNamespace(Bookmarks=SimpleNamespace(Item=lambda name: SimpleNamespace(Range=Range())))
    collect_pages(doc, r.path, pdf, tmp_path / "stop")
    assert "site_a" not in page_index(pdf).read_text(encoding="utf8")
    copy, edits, checked = synced_copy(r.path, pdf, tmp_path / "fixed.docx", r.reference_ids)
    assert (edits, checked) == (1, 1)
    assert [x.text.text for x in page_references(read_package(copy).document)] == ["14", "10"]
    assert [x.text.text for x in page_references(body)] == ["10", "10"]
    with ZipFile(r.path) as a, ZipFile(copy) as b:
        assert all(a.read(n) == b.read(n) for n in a.namelist() if n != MAIN)
    assert synced_copy(copy, pdf, tmp_path / "obsolete.docx") == (copy, 0, 0)


@pytest.mark.parametrize("values", [[7], [8, 9, 10], ["5", None], [False, -3], [0, 10**9], None])
def test_invalid_sidecar_values_leave_the_copy_unchanged(tmp_path, values):
    r = format_doc(with_refs(), tmp_path)
    pdf = tmp_path / "view.pdf"
    dest = tmp_path / "result.docx"
    pdf.touch()
    with ZipFile(r.path) as f:
        stamp = sha256(f.read(MAIN)).hexdigest()
    for content in (
        "???",
        json.dumps({"document": stamp, "pages": values}),
        json.dumps({"document": "stale", "pages": [1, 2]}),
    ):
        page_index(pdf).write_text(content, encoding="utf8")
        assert synced_copy(r.path, pdf, dest) == (r.path, 0, 0)
        assert not dest.exists()


def test_roman_numbering_has_no_decimal_override(tmp_path):
    d = with_refs()
    tag(d.sections[0]._sectPr, "pgNumType", fmt="lowerRoman")
    r = format_doc(d, tmp_path)
    pdf = tmp_path / "view.pdf"
    collect_pages(None, r.path, pdf, tmp_path / "stop")
    assert not page_index(pdf).exists()


def test_manual_spacing_does_not_touch_field_or_script(tmp_path):
    d = simple_doc()
    p = d.add_paragraph("核对残差并计算样本标准差")
    tag(p.add_run("2")._r.get_or_add_rPr(), "vertAlign", val="superscript")
    field(p, "REF site_a", cached="远端")
    p.add_run("。")
    d.add_paragraph("不参与本次调整的其他内容。")
    r = format_doc(d, tmp_path, local={1: {"tracking": -0.2}})
    assert r.blocks[1].local and "字距" in r.blocks[1].modified
    tree = read_package(r.path).document
    p1, p2 = tree.findall(f"{W}body/{W}p")[1:3]
    runs = [run for run in p1.findall(W + "r") if run.find(W + "t") is not None]
    assert [e.get(W + "val") if (e := run.find(f"{W}rPr/{W}spacing")) is not None else None for run in runs] == [
        "-4",
        None,
        None,
        "-4",
    ]
    assert p2.find(f"{W}r/{W}rPr/{W}spacing") is None
    r2 = format_document(r.path, tmp_path / "second.docx", preset(ENGINEERING))
    assert not r2.stats["changed"]
    assert r2.path.read_bytes() == r.path.read_bytes()


def test_local_tracking_preferences_restore_and_limits():
    s = State(preset(ENGINEERING), local={42: {"tracking": -0.2}})
    saved = json.loads(json.dumps(s.recipe()))
    assert s.key() == State.restore(saved).key()
    for x in (-0.55, float("nan"), 10**8):
        saved["local"]["42"]["tracking"] = x
        with pytest.raises(ValueError):
            State.restore(saved)
    older = s.profile.data()
    for k in ("keep_small", "fit_objects", "fit_toc", "sync_pages"):
        older["settings"].pop(k)
    for rule in older["rules"].values():
        rule.pop("tracking")
    restored = from_data(older)
    assert restored.rules["body"].tracking is None
    assert not restored.settings.sync_pages and not restored.settings.fit_objects


def test_never_adjust_fields_in_revisions(tmp_path):
    d = simple_doc()
    p = d.add_paragraph("有修订的记录。")
    add_bookmark(p)
    revision = tag(p._p, "ins", id=2)
    run = tag(revision, "r")
    tag(run, "fldChar", fldCharType="begin")
    tag(run, "instrText").text = "PAGEREF site_a"
    tag(run, "fldChar", fldCharType="separate")
    tag(run, "t").text = "5"
    tag(run, "fldChar", fldCharType="end")
    r = format_doc(d, tmp_path)
    assert not page_references(read_package(r.path).document)
    assert not r.reference_ids


def test_layout_table_is_not_an_extra_math_paragraph(tmp_path):
    d = simple_doc()
    t = d.add_table(1, 3)
    p = t.cell(0, 1).paragraphs[0]
    p._p.append(ET.fromstring(f'<m:oMath xmlns:m="{M[1:-1]}"><m:r><m:t>x</m:t></m:r></m:oMath>'))
    t.cell(0, 2).text = "（1）"
    r = format_doc(d, tmp_path)
    assert r.stats["formulas"] == 1
    assert len([b for b in r.blocks if b.contains_formula]) == 1
    assert r.blocks[1].role == "equation" and r.blocks[1].kind == "table"
    assert all(not b.modified for b in r.blocks[1:])


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("表 2-1 中的数值来自两次独立试验。", True),
        ("由表２－１可以看出，观测值一致。", True),
        ("注：数据保留三位小数。", True),
        ("表 2-10 中的记录已排除。", False),
        ("表2-1至表2-3均采用相同条件。", False),
        ("表2-1和表2-2的误差不同。", False),
        ("附表2-1中的指标仅作参考。", False),
        ("以下介绍下一组试验。", False),
        ("表2-1中的指标" + "需要按规程进行核对。" * 100, False),
    ],
)
def test_only_an_explicit_template_may_bind_ordinary_table_notes(tmp_path, note, expected):
    d = simple_doc()
    d.add_paragraph("表2-1 测量结果")
    data_table(d)
    d.add_paragraph(note)
    d.add_paragraph("下一段与该表无关。")
    profile = preset(ENGINEERING)
    assert not profile.settings.keep_table_notes
    assert "keep_table_notes" not in profile.data()["settings"]
    plain = format_doc(d, tmp_path, profile)
    assert not plain.stats.get("table_notes_kept")
    original = read_package(plain.path).document
    profile.settings.keep_table_notes = True
    other = from_data(profile.data())
    assert other.settings.keep_table_notes
    bound = format_document(tmp_path / "input.docx", tmp_path / "option.docx", other)
    assert bool(bound.stats.get("table_notes_kept")) == expected
    updated = read_package(bound.path).document
    for root, kept in ((original, False), (updated, expected)):
        last = list(root.iter(W + "tr"))[-1]
        assert len(list(last.iter(W + "keepNext"))) == (3 if kept else 0)
    assert list(original.itertext()) == list(updated.itertext())
    if not expected:
        assert plain.path.read_bytes() == bound.path.read_bytes()
    other.settings.keep_table_notes = False
    assert not from_data(other.data()).settings.keep_table_notes
    again = format_document(tmp_path / "input.docx", tmp_path / "reset.docx", other)
    assert plain.path.read_bytes() == again.path.read_bytes()


@pytest.mark.parametrize(
    "case", ["break", "next", "custom", "skip", "long", "disabled", "no_caption", "field"]
)
def test_table_note_keeps_original_pagination_controls(tmp_path, case):
    from docx.enum.text import WD_BREAK

    d = simple_doc()
    if case != "no_caption":
        d.add_paragraph("表1 测量结果")
    data_table(d, 8 if case == "long" else 4)
    p = d.add_paragraph("表1 记录了前三组数据的均值。")
    if case == "break":
        p.add_run().add_break(WD_BREAK.PAGE)
    elif case == "next":
        p.paragraph_format.keep_with_next = True
    elif case == "field":
        field(p, " PAGE ", "7", locked=True)
    profile = preset(ENGINEERING)
    profile.settings.keep_table_notes = True
    profile.settings.keep_small = case != "disabled"
    args = {}
    if case == "skip":
        args["skip"] = {15}
    elif case == "custom":
        args["local"] = {15: {"size": 13.0}}
    result = format_doc(d, tmp_path, profile, **args)
    assert not result.stats.get("table_notes_kept")
    assert not any("短表与说明同页" in b.modified for b in result.blocks)
