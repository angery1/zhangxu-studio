"""只用合成文稿检查各层复用的边界。"""

from copy import deepcopy
from zipfile import ZipFile

from docx import Document
from docx.shared import Pt
from lxml import etree as ET
import pytest

from studio.analysis import analyze, Block
from studio.docxio import MAIN, W, DocumentError, digest, read_package, write_package
from studio.formatter import apply_paragraph, fingerprint, format_document
from studio.presets import ENGINEERING, preset
from studio.recognition import inspect_source
from studio.session import State, calculate, create_source


def build(path, text="连续记录三次测量值。", dynamic=False):
    doc = Document()
    doc.add_paragraph("一 试验条件")
    doc.add_paragraph("1.1 记录窗口")
    for _ in range(6):
        doc.add_paragraph(text)
    doc.add_paragraph("1.1 GHz 参考频率")
    doc.add_paragraph("1.1.1 时标约定")
    if dynamic:
        ET.SubElement(doc.sections[0].footer.paragraphs[0]._p, W + "fldSimple", {W + "instr": " TIME "})
    doc.save(path)
    return path


def prepared(path, folder, state=None, earlier=None):
    src = create_source(path, folder)
    src.plan = earlier
    book = inspect_source(src, state or State(preset(ENGINEERING)))
    assert not book.pending
    return src, book.confirmed()


def test_same_number_as_heading_and_measurement(tmp_path):
    doc = Document()
    doc.add_paragraph("一 测量条件")
    doc.add_paragraph("1.1 记录窗口")
    for value in [
        "1.1 GHz 参考频率",
        "１．１　ＧＨｚ 参考频率",
        "1.1 dBm 发射功率",
        "1.1 毫秒",
        "1.1 %",
        "1.1 × 10³",
        "1.1 记录完成。",
        "中心频率为 1.1 GHz",
    ]:
        doc.add_paragraph(value)
    doc.add_paragraph("1.1.1 小节名称")
    doc.add_heading("1.2 GHz 频段的系统设计", 2)
    doc.add_paragraph("1.3")
    path = tmp_path / "units.docx"
    doc.save(path)
    blocks = analyze(read_package(path)).blocks
    assert [b.role for b in blocks[:2]] == ["h1", "h2"]
    assert all(b.role == "body" and not b.review for b in blocks[2:10])
    assert "GHz" in blocks[2].reason and "GHz" in blocks[3].reason and "dBm" in blocks[4].reason
    assert blocks[10].role == "h3" and blocks[11].role == "h2"
    assert blocks[-1].review and blocks[-1].hint == "h2"


def test_review_and_reopen_ownership(tmp_path):
    path = build(tmp_path / "same.docx")
    src, state = prepared(path, tmp_path)
    initial, _ = calculate(src, src.next_path(), state, None)
    key = src.before_key, state.key(), initial
    other, new = prepared(path, tmp_path, state, src.plan)
    assert other.plan is not src.plan and other.plan.hits == 1
    assert src.plan.data is other.plan.data
    reopened, _ = calculate(other, other.next_path(), new, None, previous=key)
    assert reopened.blocks is initial.blocks
    assert digest(initial.path) == digest(reopened.path)
    assert not initial.path.samefile(reopened.path)
    initial.path.write_bytes(b"other version")
    assert digest(reopened.path) == reopened.proof_key
    rebuilt, _ = calculate(other, other.next_path(), new, None, previous=key)
    assert rebuilt.blocks is not initial.blocks and digest(rebuilt.path) == reopened.proof_key
    other.snapshot.write_bytes(b"changed")
    with pytest.raises(DocumentError):
        calculate(other, other.next_path(), new, None, previous=(other.before_key, new.key(), reopened))


@pytest.mark.parametrize(
    "what", ["template", "manual", "kept", "local", "content", "dynamic", "media", "accepted"]
)
def test_must_not_reuse_when_something_changed(tmp_path, what):
    path = build(tmp_path / "fixed.docx", dynamic=what == "dynamic")
    src, state = prepared(path, tmp_path)
    initial, _ = calculate(src, src.next_path(), state, None)
    earlier = (src.before_key, state.key(), initial)
    if what == "content":
        build(path, "同一文件名下的另一段正文。")
    other, new = prepared(path, tmp_path, state, src.plan)
    if what == "content":
        assert other.plan.hits == 0
    if what == "template":
        new.profile.rules["h2"].size = 17.5
    elif what == "manual":
        new.overrides[1] = "body"
    elif what == "kept":
        new.kept.add(2)
    elif what == "local":
        new.local[2] = {"size": 17.5}
    elif what == "dynamic":
        assert not src.reusable and not other.reusable
    elif what == "media":
        new.media["100:0"] = "symbol"
    elif what == "accepted":
        new.accepted.add(1)
    out, _ = calculate(other, other.next_path(), new, None, previous=earlier)
    assert out.blocks is not initial.blocks
    control = format_document(
        path,
        tmp_path / "control.docx",
        new.profile,
        new.overrides,
        new.kept,
        local=new.local,
        media_choices=new.media,
        accepted=new.accepted,
    )
    assert digest(out.path) == digest(control.path) and out.stats == control.stats


def test_template_properties_independent_of_direct_formatting(tmp_path):
    doc = Document()
    doc.add_paragraph("普通段落一。")
    doc.add_paragraph("普通段落二。")
    p = doc.add_paragraph("单独设置行距的段落。")
    p.paragraph_format.line_spacing = 1.75
    p.runs[0].font.size = Pt(22)
    doc.add_paragraph("后面仍是默认字号。")
    path = tmp_path / "properties.docx"
    doc.save(path)
    src = create_source(path, tmp_path)
    book = inspect_source(src, State())
    assert book.blocks[2].original["size"] == 22 and book.blocks[2].original["line"] == 1.75
    assert book.blocks[0].original == book.blocks[3].original
    book.blocks[0].original["size"] = 41
    assert book.blocks[1].original.get("size") != 41
    result, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert result.blocks[0].original.get("size") != 41
    result.blocks[0].original["size"] = 32
    assert result.blocks[1].original.get("size") != 32
    second, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert second.blocks[0].original.get("size") != 32


@pytest.mark.parametrize("role", ["body", "cell", "abstract", "ref", "h2"])
def test_property_templates_are_identical_to_plain_formatter(role):
    profile = preset(ENGINEERING)
    rule = profile.rules[role]
    rule.break_before = True
    rule.line_mode = "exact"
    templates = {}
    for i in range(9):
        doc = Document()
        p = doc.add_paragraph("字形与间距。")
        p.add_run("XYZ").italic = True
        p.add_run("y").font.superscript = True
        p.add_run("普通文字")
        if i == 3:
            p.paragraph_format.space_after = Pt(20)
        b = Block(1, "paragraph", "字形与间距。XYZy普通文字", role, auto_role=role, table=(0 if i == 4 else -1))
        if i == 5:
            b.formula = 1
        if i == 6:
            b.original["hanging"] = True
        if i == 7:
            b.numbered = True
        a, c = deepcopy(p._p), deepcopy(p._p)
        unplanned = apply_paragraph(a, b, rule, profile.settings)
        cached = apply_paragraph(c, b, rule, profile.settings, templates=templates)
        assert unplanned == cached and ET.tostring(a) == ET.tostring(c)
        if i == 0:
            c.find(W + "pPr").set("extra", "independent")


@pytest.mark.parametrize("extras", [False, True])
def test_streamed_document_bytes_and_protected_subtrees(tmp_path, extras):
    path = build(tmp_path / "stream.docx")
    tree = read_package(path).document
    if extras:
        tree.addprevious(ET.Comment("outside"))
        tree.addnext(ET.ProcessingInstruction("demo", "v1"))
    out = tmp_path / "output.docx"
    write_package(path, out, tree, True)
    with ZipFile(out) as z:
        assert z.read(MAIN) == ET.tostring(tree, encoding="UTF-8", xml_declaration=True, standalone=True)
    value = fingerprint(tree)
    control = ET.SubElement(tree.find(W + "body"), W + "p")
    ET.SubElement(control, W + "t").text = "new"
    assert fingerprint(tree) != value and fingerprint(tree, {control}) == value


def test_inaccessible_previous_result_is_an_optional_cache(tmp_path, monkeypatch):
    path = build(tmp_path / "retry.docx")
    src, state = prepared(path, tmp_path)
    first, _ = calculate(src, src.next_path(), state, None)
    second, chosen = prepared(path, tmp_path, state, src.plan)

    def read_stamp(file):
        if file == first.path:
            raise PermissionError("被占用")
        return digest(file)

    monkeypatch.setattr("studio.session.digest", read_stamp)
    current, _ = calculate(second, second.next_path(), chosen, None, previous=(src.before_key, state.key(), first))
    assert current.blocks is not first.blocks
    assert digest(current.path) == digest(first.path) == first.proof_key


def test_unit_can_be_a_real_heading_when_reader_confirms_it(tmp_path):
    src = create_source(build(tmp_path / "frequency.docx"), tmp_path)
    book = inspect_source(src, State(preset(ENGINEERING)))
    entry = next(e for e in book.entries if "GHz" in e.block.text)
    assert book.value(entry) == "body" and entry.code not in book.pending
    original = book.confirmed()
    first, _ = calculate(src, src.next_path(), original, None)
    previous = src.before_key, original.key(), first
    for kind in ("h2", "body"):
        assert book.decide([entry], kind)
        chosen = book.confirmed()
        result, _ = calculate(src, src.next_path(), chosen, None, previous=previous)
        assert result.blocks[entry.block.id].role == kind
        paragraph = list(read_package(result.path).document.iter(W + "p"))[entry.block.id]
        assert "".join(node.text or "" for node in paragraph.iter(W + "t")) == "1.1 GHz 参考频率"
        props = paragraph.find(W + "pPr")
        outline = props.find(W + "outlineLvl")
        indent = props.find(W + "ind").get(W + "firstLineChars")
        if kind == "h2":
            assert outline.get(W + "val") == "1" and indent == "0"
        else:
            assert outline is None and indent == "200"
            assert digest(result.path) == digest(first.path)
        previous = src.before_key, chosen.key(), result
