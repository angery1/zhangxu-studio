"""手写编号、书签、域、公式、撤销和拒绝改动的回归样例。"""

from __future__ import annotations

from zipfile import ZipFile
import json
import pytest
from docx import Document
from lxml import etree as ET

from studio.analysis import analyze
from studio.docxio import W, M, read_package, DocumentError, digest
from studio.formatter import format_document
from studio.number_tokens import Tape, NumberEdits
from studio.renumber import catalog, make_plan, settings, _mentioned, _fold, preview_catalog
from studio.presets import preset, ENGINEERING_MATH
from studio.session import State, create_source, calculate
from scripts.make_layout_report import create, field


def save(tmp_path, doc):
    src = tmp_path / "original.docx"
    doc.save(src)
    return src


def scan(path):
    return catalog(analyze(read_package(path)))


def paragraphs(path):
    return [p.text for p in Document(path).paragraphs]


def apply(path, config=None, name="result.docx", **kw):
    return format_document(
        path,
        path.parent / name,
        preset(ENGINEERING_MATH),
        numbering=config or make_plan(scan(path)).options,
        **kw,
    )


def math(p, num):
    m = ET.SubElement(p._p, M + "oMath")
    ET.SubElement(ET.SubElement(m, M + "r"), M + "t").text = "x = 1.1 + 2"
    p.add_run("（" + str(num) + "）")


def guard(a, b, tags):
    src = read_package(a).document
    dst = read_package(b).document
    for tag in tags:
        assert list(map(ET.tostring, src.iter(tag))) == list(map(ET.tostring, dst.iter(tag))), tag
    with ZipFile(a) as old, ZipFile(b) as new:
        assert old.namelist() == new.namelist()
        assert all(old.read(k) == new.read(k) for k in old.namelist() if k != "word/document.xml")


def test_mixed_report_confirmation_and_exact_links(tmp_path):
    source = tmp_path / "exercise.docx"
    create(source, renumber=True)
    raw = digest(source)
    data = scan(source)
    p = make_plan(data)
    assert len(p.pending) == 1
    r = p.pending[0]
    assert r.token.kind == "manual" and r.token.label == "表1"
    assert [p.targets[x].after for x in r.options][:2] == ["表1-1", "表2-1"]
    assert [v.after for v in p.changed if v.token.kind == "word"] == ["图1-1", "表2-1"]
    with pytest.raises(DocumentError, match="确认"):
        apply(source, p.options)
    assert not (tmp_path / "result.docx").exists()
    p.options["answers"][r.token.code] = r.options[1]
    state = State(profile=preset(ENGINEERING_MATH), numbering=p.options)
    raw_recipe = json.dumps(state.recipe(), ensure_ascii=False)
    assert "测距有效样本" not in raw_recipe and "TabTwoOne" not in raw_recipe
    loaded = State.restore(json.loads(raw_recipe))
    assert loaded.key() == state.key()
    src = create_source(source, tmp_path)
    result, _ = calculate(src, src.next_path(), loaded, None)
    assert result.stats["renumbered"] == 9
    assert result.stats["manual_refs"] == 5
    assert result.stats["word_refs"] == 2
    texts = paragraphs(result.path)
    assert texts[14].startswith("表2-1 ")
    assert texts[15].startswith("表2-1中的数据只包含测距")
    assert "图1-1" in texts[16] and "表2-1" in texts[16]
    assert texts[26].startswith("续表2-1 ")
    assert "式（2-2）" in texts[27] and "表2-2" in texts[27]
    assert "图1-1" in texts[6] and "1.1 GHz" in texts[6]
    assert digest(source) == raw
    guard(
        source, result.path, [W + "bookmarkStart", W + "bookmarkEnd", W + "fldChar", M + "t", W + "drawing"]
    )
    assert preview_catalog(src, result).stamp == data.stamp
    assert not make_plan(scan(result.path)).changed
    second = apply(result.path, name="again.docx")
    assert not second.stats["changed"]
    assert digest(second.path) == digest(result.path)
    p.options["answers"][r.token.code] = "keep"
    kept = apply(source, p.options)
    assert paragraphs(kept.path)[15].startswith("表1中")
    assert "表2-1" in paragraphs(kept.path)[16]


def test_literal_cascade_duplicates_split_runs_and_titles(tmp_path):
    d = Document()
    d.add_heading("二、测试", 1)
    d.add_paragraph("表2 数据")
    d.add_paragraph("表1 试验")
    d.add_paragraph("图2 总体配置")
    math(d.add_paragraph(), 2)
    p = d.add_paragraph("比较表")
    for s in ("2", "、表", "1", "，图", "2", " 与式（", "2", "）均未调整内容。"):
        p.add_run(s)
    p = d.add_paragraph("计算时取 1.1 GHz，2026 年，图像 2 张，代表1个样本，格式2，仪表2台。")
    path = save(tmp_path, d)
    config = settings(mode="continuous")
    result = apply(path, config)
    t = paragraphs(result.path)
    assert t[1:4] == ["表1 数据", "表2 试验", "图1 总体配置"]
    assert t[5] == "比较表1、表2，图1 与式（1）均未调整内容。"
    assert result.stats["manual_refs"] == 4
    assert t[6] == p.text
    selected = apply(path, settings(join=".", roles=["tabcap"]), name="only.docx")
    assert paragraphs(selected.path)[5] == "比较表2.1、表2.2，图2 与式（2）均未调整内容。"
    assert paragraphs(selected.path)[4].endswith("（2）")


@pytest.mark.parametrize(
    "heading",
    [
        "二、接收端",
        "第2章 试验",
        "第二章 验证",
        "2. 试验",
        "2 试验",
        "２　接收端",
        "二 试验",
        "Chapter 2 Methods",
    ],
)
def test_chapter_formats_and_forward_references(tmp_path, heading):
    d = Document()
    d.add_heading(heading, 1)
    d.add_paragraph("参见表1和图１，参照式（１）。")
    d.add_paragraph("图１ 构成")
    d.add_paragraph("表1 数据")
    math(d.add_paragraph(), 1)
    r = apply(save(tmp_path, d))
    assert paragraphs(r.path)[1] == "参见表2-1和图2-1，参照式（2-1）。"


@pytest.mark.parametrize(
    "phrase",
    [
        "1.1 GHz 表示频率",
        "温度为 22.1 °C。",
        "图像1 中包含 3 个目标。",
        "表达式为 1-2。",
        "表面粗糙度 1.1 μm。",
        "工况模式2 下仪表1台，功率表2个。",
        "发表于 2024 年。",
        "（1）取样   （2）计算",
        "选择格式1或格式2。",
        "实际代表1名受试者。",
        "第2章和第3章",
        "编号（3）是列表项。",
        "f = 1 + 2",
        "表1.1 GHz",
        "图1 Hz",
        "Figment 1",
        "Tabletop 2",
        "https://example.com/figures/rev1",
        "一、排版原则",
        "3+2=5",
    ],
)
def test_measurements_and_unlabelled_digits(phrase):
    assert not list(_mentioned(_fold(phrase)))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("如图1所示，参见表 2.1 与式（3-4）。", ["1", "2.1", "3-4"]),
        ("由公式（２－１）和图３（a）得到。", ["２－１", "３"]),
        ("Compare Fig. 1, Table 2 and Eq. (3).", ["1", "2", "3"]),
        ("表1、2及图3", ["1", "2", "3"]),
        ("由式（1）、（2）~（3）得到。", ["1", "2", "3"]),
        ("图1至图4、表1和表2", ["1", "4", "1", "2"]),
        ("由（2）可知", ["2"]),
    ],
)
def test_numbers(text, expected):
    match = list(_mentioned(_fold(text)))
    assert [text[a:z] for k, a, z, q in match] == expected
    if text.startswith("由（"):
        assert match[0][-1]


def test_scope_missing_chapter_and_orphan(tmp_path):
    d = Document()
    d.add_paragraph("表1 试验")
    d.add_paragraph("由表99可知。")
    src = save(tmp_path, d)
    c = scan(src)
    p = make_plan(c)
    assert len(p.pending) == 2
    p = make_plan(c, settings(start=8))
    assert len(p.pending) == 1
    p.options["answers"][p.pending[0].token.code] = p.pending[0].options[0]
    r = apply(src, p.options)
    assert paragraphs(r.path) == ["表8-1 试验", "由表8-1可知。"]


def test_duplicate_chapters_manual_keep_and_stale(tmp_path):
    d = Document()
    for i in (1, 2):
        d.add_heading(f"{i} 试验", 1)
        d.add_paragraph("表1 采样")
    d.add_paragraph("参考表1。")
    src = save(tmp_path, d)
    p = make_plan(scan(src))
    issue = p.pending[0]
    p.options["answers"][issue.token.code] = issue.options[0]
    result = apply(src, p.options)
    assert paragraphs(result.path)[-1] == "参考表1-1。"
    with pytest.raises(DocumentError, match="位置已改变"):
        apply(src, p.options, name="err.docx", skip={1})
    reopened = apply(src, p.options, name="stale.docx", skip={1}, allow_stale_preview=True)
    assert reopened.stats["numbering_invalid"] and paragraphs(reopened.path)[-1] == "参考表1。"


def test_simple_and_complex_seq_and_ref_and_hyperlink(tmp_path):
    d = Document()
    for i, n in enumerate((2, 3)):
        d.add_heading(f"第{n}章 设备", 1)
        p = d.add_paragraph()
        ET.SubElement(p._p, W + "bookmarkStart", {W + "name": f"Cap{n}", W + "id": str(n)})
        p.add_run("表")
        if i:
            field(p, r"SEQ 表 \* ARABIC", str(n))
        else:
            node = ET.SubElement(p._p, W + "fldSimple", {W + "instr": r" SEQ 表 \r 2 \* ARABIC "})
            ET.SubElement(ET.SubElement(node, W + "r"), W + "t").text = str(n)
        ET.SubElement(p._p, W + "bookmarkEnd", {W + "id": str(n)})
        p.add_run(" 条件")
    p = d.add_paragraph("交叉引用")
    field(p, r" REF Cap3 \h", "表3")
    p.add_run("、")
    fld = ET.SubElement(p._p, W + "fldSimple", {W + "instr": r"REF Cap2 \h"})
    ET.SubElement(ET.SubElement(fld, W + "r"), W + "t").text = "表2"
    p.add_run("及手打表3。")
    p = d.add_paragraph("内部链接到")
    h = ET.SubElement(p._p, W + "hyperlink", {W + "anchor": "Cap3"})
    ET.SubElement(ET.SubElement(h, W + "r"), W + "t").text = "表3"
    src = save(tmp_path, d)
    c = scan(src)
    plan = make_plan(c)
    assert len(plan.changed) == 6 and not plan.pending
    r = apply(src, plan.options)
    t = ["".join(q.text or "" for q in x.iter(W + "t")) for x in read_package(r.path).document.iter(W + "p")]
    assert t == [
        "第2章 设备",
        "表2-1 条件",
        "第3章 设备",
        "表3-1 条件",
        "交叉引用表3-1、表2-1及手打表3-1。",
        "内部链接到表3-1",
    ]
    guard(src, r.path, [W + "bookmarkStart", W + "bookmarkEnd", W + "fldChar"])
    assert not make_plan(scan(r.path)).changed
    assert any("\\r 1" in n.text for n in read_package(r.path).document.iter(W + "instrText"))


def test_kept_structure_cannot_break_integrity(tmp_path):
    d = Document()
    d.add_heading("第二章 试验条件", 1)
    p = d.add_paragraph("表")
    field(p, r" SEQ Table \* ARABIC ", "1")
    next(p._p.iter(W + "fldChar")).set(W + "fldLock", "1")
    p.add_run(" 功率")
    p = d.add_paragraph("见表")
    field(p, r" REF _Unknown \h ", "1")
    p = d.add_paragraph("见表")
    h = ET.SubElement(
        p._p,
        W + "hyperlink",
        {"{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id": "rId77"},
    )
    ET.SubElement(ET.SubElement(h, W + "r"), W + "t").text = "1"
    src = save(tmp_path, d)
    plan = make_plan(scan(src))
    assert len(plan.pending) == 3
    assert all(r.kept for r in plan.pending)
    with pytest.raises(DocumentError, match="确认"):
        apply(src, plan.options)
    plan.options["answers"] = {r.token.code: "keep" for r in plan.pending}
    result = apply(src, plan.options)
    guard(src, result.path, [W + "fldChar", W + "instrText"])
    assert result.stats["numbers_kept"] == 3


def test_failed_edit_restores_exact_xml_and_stale_protection(tmp_path):
    d = Document()
    d.add_heading("二、输入条件", 1)
    p = d.add_paragraph("表8 观测数据")
    src = save(tmp_path, d)
    c = scan(src)
    cfg = make_plan(c).options
    cfg["stamp"] = "0" * 64
    with pytest.raises(DocumentError, match="改变"):
        apply(src, cfg)
    result = apply(src, cfg, name="stale.docx", allow_stale_preview=True)
    assert result.stats["numbering_invalid"]
    assert paragraphs(result.path)[1] == "表8 观测数据"
    tape = Tape(p._p)
    journal = NumberEdits()
    journal.replace(tape, 1, 2, "2-1")
    assert p.text == "表2-1 观测数据"
    with pytest.raises(RuntimeError):
        with journal.restored():
            assert p.text == "表8 观测数据"
            raise RuntimeError
    assert p.text == "表2-1 观测数据"
    p.runs[0].text = "表2-5 错误"
    with pytest.raises(DocumentError, match="一致"):
        with journal.restored():
            pass


@pytest.mark.parametrize(
    "value",
    [
        {"mode": "bad"},
        {"join": "extra"},
        {"roles": []},
        {"roles": ["h1"]},
        {"roles": "figcap"},
        {"start": 10000},
        {"start": True},
        {"answers": {"t1": "表1"}},
        {"answers": {"x": "keep"}},
        {"answers": {"r1.5": 1}},
        {"stamp": "abcdef"},
    ],
)
def test_bad_configuration(value):
    with pytest.raises(ValueError):
        settings(**value)


@pytest.mark.parametrize(
    "phrase",
    [
        "参见文件表1.xlsx",
        "https://example.com/图1",
        "https://a.b/fig1",
        "识别格式1",
        "调制方式2",
        "取功率表1mV档。",
        "表 1.1 GHz频率",
        "图1μm",
        "表1MHz带宽",
        "Fig.1.png",
        "表 1°",
        "图1℃",
        r"从 D:\项目\表1 读取",
        "样式1",
        "见附表2 km路径",
    ],
)
def test_measurements_urls_and_styles(phrase):
    assert not list(_mentioned(_fold(phrase)))


def test_multiple_numbers_repeated_explicit_chapter_and_no_guess(tmp_path):
    d = Document()
    d.add_heading("第一章 基础", 1)
    d.add_paragraph("表1 参数配置")
    d.add_heading("第二章 测试", 1)
    d.add_paragraph("表1 测点")
    d.add_paragraph("以第二章的表1对照第一章表1，若表1中的值偏大则重测。")
    src = save(tmp_path, d)
    plan = make_plan(scan(src))
    assert len(plan.pending) == 1
    row = plan.pending[0]
    assert row.token.context[row.token.snippet_at :].startswith("1中")
    plan.options["answers"][row.token.code] = row.options[0]
    r = apply(src, plan.options)
    assert paragraphs(r.path)[4] == "以第二章的表2-1对照第一章表1-1，若表1-1中的值偏大则重测。"


def test_equation_subparts_have_one_number(tmp_path):
    d = Document()
    d.add_heading("第二章 计算", 1)
    for n in ("7a", "7b", "8"):
        math(d.add_paragraph(), n)
    d.add_paragraph("联立式（7a）及式（7b）得到式（8）。")
    src = save(tmp_path, d)
    plan = make_plan(scan(src))
    assert plan.pending
    plan.options["answers"] = {r.token.code: "apply" for r in plan.pending if not r.token.parent}
    result = apply(src, plan.options)
    assert [x.strip() for x in paragraphs(result.path)[1:]] == [
        "（2-1a）",
        "（2-1b）",
        "（2-2）",
        "联立式（2-1a）及式（2-1b）得到式（2-2）。",
    ]
    baseline = format_document(src, tmp_path / "layout.docx", preset(ENGINEERING_MATH))
    guard(src, result.path, [M + "t"])
    guard(baseline.path, result.path, [M + "oMath"])


def test_subfigures_and_fullwidth_refs(tmp_path):
    d = Document()
    d.add_heading("第2章 测量", 1)
    d.add_paragraph("图５（a） 晴天")
    d.add_paragraph("图５（b） 雨天")
    d.add_paragraph("图６ 其他环境")
    d.add_paragraph("参见图５（a）与图５（b），以及图６。")
    r = apply(save(tmp_path, d))
    assert paragraphs(r.path)[-1] == "参见图2-1（a）与图2-1（b），以及图2-2。"


def test_partial_reference_and_style_prefix(tmp_path):
    d = Document()
    d.add_heading("第二章 测试", 1)
    p = d.add_paragraph("表2-")
    ET.SubElement(p._p, W + "bookmarkStart", {W + "id": "33", W + "name": "num"})
    field(p, r" SEQ 表 \* ARABIC ", "9")
    ET.SubElement(p._p, W + "bookmarkEnd", {W + "id": "33"})
    p.add_run(" 测试变量")
    p = d.add_paragraph("见表2-")
    field(p, r"REF num \h", "9")
    src = save(tmp_path, d)
    plan = make_plan(scan(src))
    assert plan.pending and "一部分" in plan.pending[0].why
    assert not plan.changed
    with pytest.raises(DocumentError, match="确认"):
        apply(src, plan.options)


def test_seq_and_styleref_survive_and_cannot_lose_chapter(tmp_path):
    d = Document()
    d.add_heading("第二章 测试", 1)
    p = d.add_paragraph("图")
    field(p, r" STYLEREF 1 \s ", "2")
    p.add_run("-")
    field(p, r" SEQ 图 \* ARABIC \s 1 ", "8")
    p.add_run(" 测试对象")
    d.add_paragraph("参见图2-8。")
    src = save(tmp_path, d)
    c = scan(src)
    assert make_plan(c, settings(mode="continuous")).pending
    cfg = make_plan(c, settings(join=".")).options
    r = apply(src, cfg)
    text = [
        "".join(y.text or "" for y in x.iter(W + "t")) for x in read_package(r.path).document.iter(W + "p")
    ]
    assert text == ["第二章 测试", "图2.1 测试对象", "参见图2.1。"]
    guard(src, r.path, [W + "fldChar"])


def test_no_cross_chapter_collision_on_preserved(tmp_path):
    d = Document()
    d.add_heading("第二章 测试", 1)
    d.add_paragraph("表2-2 项目")
    d.add_paragraph("表1 调度")
    src = save(tmp_path, d)
    c = scan(src)
    plan = make_plan(c, settings(answers={c.targets[0].code: "keep"}))
    assert len(plan.pending) == 1 and "冲突" in plan.pending[0].why
    with pytest.raises(DocumentError, match="确认"):
        apply(src, plan.options)


def test_unknown_chapter_is_not_chinese_noun(tmp_path):
    d = Document()
    d.add_heading("一体化采集", 1)
    d.add_paragraph("表3 仪器列表")
    c = scan(save(tmp_path, d))
    assert make_plan(c).pending
    assert make_plan(c, settings(start=2)).changed[0].after == "表2-1"


def test_normalized_number_coordinates_include_the_right_labels(tmp_path):
    from studio.anchors import clean_text

    src = tmp_path / "numbered.docx"
    create(src, renumber=True)
    p = make_plan(scan(src))
    r = p.pending[0]
    p.options["answers"][r.token.code] = r.options[1]
    out = apply(src, p.options)
    b = out.blocks[r.token.block + 1]
    old = clean_text(b.text)
    new = clean_text(b.after_display)
    assert [(old[a:z], new[c:d]) for a, z, c, d in b.number_ranges] == [("图1", "图11"), ("表1", "表21")]
    assert b.number_note == "图1 → 图1-1  ·  表1 → 表2-1"


def test_preview_keeps_labels_subparts_and_multiple_references(tmp_path):
    from studio.compare import text_excerpt

    d = Document()
    d.add_heading("第二章 实验", 1)
    d.add_paragraph("Table 4 Experimental parameters", style="Caption")
    d.add_paragraph("续表4 其余参数")
    d.add_paragraph("图５（a） 噪声")
    d.add_paragraph("图５（b） 信号")
    d.add_paragraph("参看图５（b），再看 Table 4 及表4。<script>alert('x')</script>")
    src = save(tmp_path, d)
    p = make_plan(scan(src))
    labels = [(r.token.label, r.after) for r in p.changed]
    assert ("Table 4", "Table 2-1") in labels
    assert ("图５（b）", "图2-1（b）") in labels
    assert ("续表4", "续表2-1") in labels
    assert not p.pending
    out = apply(src, p.options)
    b = out.blocks[5]
    for side, value in enumerate((b.text, b.after_display)):
        rendered = text_excerpt(value, b, side)
        assert rendered.count("<span ") == 3
        assert "&lt;script&gt;" in rendered and "<script>" not in rendered
        assert ("Table 2-1" if side else "Table 4") + "</span>" in rendered
        assert "<span" not in text_excerpt("无法确定对应位置", b, side)


@pytest.mark.parametrize("text", ["Figs. 3 and 4", "Eqs. (3) and (4)", "Tables 3, 4"])
def test_plural_english_ranges_ask_before_using_implicit_number(text):
    result = list(_mentioned(_fold(text)))
    assert [text[a:z] for _, a, z, _ in result] == ["3", "4"]
    assert result[-1][-1]


def test_letters_after_numbers_need_context():
    assert next(_mentioned("选择表1X模块。"))[-1]
    assert not next(_mentioned(_fold("联立式（3a）")))[-1]


def test_verified_compact_chapters_used_by_numbering(tmp_path):
    d = Document()
    for title in ("一绪论", "1.1 总体方案", "表1 初始值", "二测量条件", "2.1 采样范围", "表1 测量值"):
        d.add_paragraph(title)
    plan = make_plan(scan(save(tmp_path, d)))
    assert not plan.pending
    assert [r.after for r in plan.changed] == ["表1-1", "表2-1"]


def test_english_chapter_hint_with_same_table_in_two_chapters(tmp_path):
    d = Document()
    d.add_heading("Chapter I  Observations", 1)
    d.add_paragraph("Table 1 Initial range", style="Caption")
    d.add_heading("Chapter II  Results", 1)
    d.add_paragraph("Table 1 Range error", style="Caption")
    d.add_paragraph("See Table 1 in Chapter II and Table 1 in Chapter I.")
    path = save(tmp_path, d)
    plan = make_plan(scan(path))
    assert not plan.pending
    result = apply(path, plan.options)
    assert paragraphs(result.path)[-1] == "See Table 2-1 in Chapter II and Table 1-1 in Chapter I."


def test_interleaved_seq_resets_after_unrelated_field(tmp_path):
    d = Document()
    d.add_heading("第二章 试验", 1)
    for n in (1, 2, 3):
        p = d.add_paragraph()
        if n == 2:
            p.add_run("这里借用了同一个序列。原值为 ")
            field(p, r"SEQ 测试 \* ARABIC", "2")
            p.add_run("。")
            continue
        p.add_run("表")
        field(p, r"SEQ 测试 \* ARABIC", str(n))
        p.add_run(" 测点配置")
    p = d.add_paragraph("表3给出了新配置。")
    src = save(tmp_path, d)
    plan = make_plan(scan(src))
    assert [t.token.seq_position for t in plan.rows if t.token.seq] == [1, 3]
    assert [t.reset for t in plan.rows if t.token.seq] == [False, True]
    result = apply(src, plan.options)
    codes = [n.text.strip() for n in read_package(result.path).document.iter(W + "instrText")]
    assert codes[1] == r"SEQ 测试 \* ARABIC" and codes[-1].endswith(r"\r 2")
    assert paragraphs(result.path)[-1] == "表2-2给出了新配置。"
    assert not make_plan(scan(result.path)).changed


def test_bookmark_inside_sequence_result_cannot_silently_lose_prefix(tmp_path):
    d = Document()
    d.add_heading("第二章 试验", 1)
    p = d.add_paragraph("表")
    node = ET.SubElement(p._p, W + "fldSimple", {W + "instr": r" SEQ 表 \* ARABIC "})
    ET.SubElement(node, W + "bookmarkStart", {W + "name": "Inner", W + "id": "8"})
    ET.SubElement(ET.SubElement(node, W + "r"), W + "t").text = "1"
    ET.SubElement(node, W + "bookmarkEnd", {W + "id": "8"})
    p.add_run(" 试验条件")
    p = d.add_paragraph("见表")
    field(p, r"REF Inner \h", "1")
    p.add_run("。")
    plan = make_plan(scan(save(tmp_path, d)))
    assert plan.pending and plan.pending[0].kept
    assert not plan.changed


@pytest.mark.parametrize("locked", [False, True])
def test_shared_counter_before_external_field_requires_explicit_choice(tmp_path, locked):
    d = Document()
    d.add_heading("第二章 试验", 1)
    p = d.add_paragraph("表")
    field(p, r"SEQ Data \r 7", "7")
    p.add_run(" 测试条件")
    p = d.add_paragraph("附加记录的序号为 ")
    field(p, r"SEQ Data \* ARABIC", "8")
    p.add_run("。")
    if locked:
        next(p._p.iter(W + "fldChar")).set(W + "fldLock", "1")
    d.add_paragraph("参见表7。")
    src = save(tmp_path, d)
    data = scan(src)
    plan = make_plan(data)
    assert len(plan.pending) == 1
    row = plan.pending[0]
    assert row.token.kind == "counter" and row.kept == locked
    with pytest.raises(DocumentError, match="需要确认"):
        apply(src, plan.options)
    plan.options["answers"] = {row.token.code: "keep"}
    protected = make_plan(data, plan.options)
    assert not protected.pending and not protected.changed
    keep = apply(src, protected.options, "kept.docx")
    guard(src, keep.path, [W + "t", W + "instrText", W + "fldChar"])
    plan.options["answers"] = {row.token.code: "apply"}
    if locked:
        assert make_plan(data, plan.options).pending
        return
    accepted = make_plan(data, plan.options)
    assert not accepted.pending and accepted.stats()["seq_preserved"] == 1
    r = apply(src, accepted.options, "accepted.docx")
    xml = read_package(r.path).document
    codes = [n.text.strip() for n in xml.iter(W + "instrText")]
    assert codes[-1].endswith(r"\r 8")
    assert "附加记录的序号为 8。" in paragraphs(r.path)
    assert paragraphs(r.path)[-1] == "参见表2-1。"
    assert not make_plan(scan(r.path)).pending


@pytest.mark.parametrize(
    "text", ["手表1块", "压力表2读数升高", "万用表1台", "秒表4与功率表2", "图1 张", "仪表2只"]
)
def test_instrument_counts_are_not_references(text):
    assert not list(_mentioned(_fold(text)))


def test_compact_subfigure_labels_require_review(tmp_path):
    d = Document()
    d.add_heading("第二章 试验", 1)
    for line in ["图5a 晴天", "图5b 雨天", "图6 其他天气", "如图5a和图5b所示，手表1块，见图6。"]:
        d.add_paragraph(line)
    src = save(tmp_path, d)
    p = make_plan(scan(src))
    assert [r.token.label for r in p.rows if r.token.kind == "manual"] == ["图5a", "图5b", "图6"]
    assert len(p.pending) == 4
    for row in p.pending:
        p.options["answers"][row.token.code] = "apply" if row.token.kind == "target" else row.options[0]
    result = apply(src, p.options)
    assert paragraphs(result.path)[1:] == [
        "图2-1a 晴天",
        "图2-1b 雨天",
        "图2-2 其他天气",
        "如图2-1a和图2-1b所示，手表1块，见图2-2。",
    ]


@pytest.mark.parametrize("text", ["式（1）—（3）", "由（1）–（3）求解", "图1(a)、3(b)", "图1a与3b"])
def test_omitted_label_at_end_of_interval(text):
    result = list(_mentioned(_fold(text)))
    assert [text[a:z] for _, a, z, _ in result] == ["1", "3"]
    assert result[-1][-1]


def test_range_review_is_distinct_from_compound_number(tmp_path):
    d = Document()
    d.add_heading("第二章 试验", 1)
    d.add_paragraph("图1 总图")
    d.add_paragraph("图3 详图")
    d.add_paragraph("参见图1–3以及附图1。")
    src = save(tmp_path, d)
    p = make_plan(scan(src))
    assert [r.token.old for r in p.pending] == ["1", "3", "1"]
    for r in p.pending:
        p.options["answers"][r.token.code] = next(
            c for c in r.options if p.targets[c].token.old == r.token.old
        )
    assert paragraphs(apply(src, p.options).path)[-1] == "参见图2-1–2-2以及附图2-1。"
    d.add_paragraph("图1-3 概要")
    p = make_plan(scan(save(tmp_path, d)))
    assert p.pending[0].token.old == "1–3" and "区间" in p.pending[0].why
