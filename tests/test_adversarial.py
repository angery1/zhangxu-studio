"""用独立合成的短文稿复现长报告中的缺陷，兼查不应被修改的相邻对象。"""

from docx import Document
from docx.shared import Mm
from lxml import etree as ET
import pytest

from scripts.make_mixed_report import floating, graph
from studio.analysis import analyze
from studio.docxio import W, WP, M, R, read_package, digest
from studio.formatter import format_document
from studio.media import inspect_assets
from studio.presets import ENGINEERING_MATH, preset
from studio.recognition import inspect_source
from studio.renumber import catalog, make_plan, settings, _mentioned
from studio.session import State, calculate, create_source


def source(tmp_path, doc):
    path = tmp_path / "source.docx"
    doc.save(path)
    return create_source(path, tmp_path)


def test_measurements_versions_addresses_and_real_headings(tmp_path):
    doc = Document()
    doc.add_paragraph("一、校准")
    for t in (
        "1.5 L/min 表示回路流量",
        "1.5L/min 表示回路流量",
        "１．５ ｍＬ／ｍｉｎ 是回流量",
        "2.4 kN 是加载力",
        "2.1 kWh 为本轮耗电量",
        "1.1 GHz 表示频率",
        "1.2.3 版固件保留了旧字段",
        "192.168.1.20 为采集机的本地地址",
    ):
        doc.add_paragraph(t)
    for t in ("1.1 L/min 量程校准", "1.2 kN 级荷载校验", "1.2.3 版本控制", "1.2.3.4 地址分配"):
        doc.add_paragraph(t)
    doc.add_heading("1.3 L/min 表示的流量", 2)
    book = inspect_source(source(tmp_path, doc), State())
    assert [b.role for b in book.blocks] == ["h1", *(["body"] * 8), "h2", "h2", "h3", "h4", "h2"]
    assert not book.pending


def test_numbered_questions_and_network_nouns_keep_their_outline(tmp_path):
    doc = Document()
    for t in (
        "1 网络结构",
        "1.1 分层部署",
        "1.1.1 转发方案",
        "1.1.1.1 是否启用主机路由",
        "1.1.1.2 为什么引入网关",
        "1.1.1.3 作为中继的主机",
        "1.1.1.4 用于服务器的控制软件",
        "1.1.1.5 为主机分配静态地址",
        "1.2 参数取值",
        "1.3 N 是否需要校验",
        "1.4 N 为何取偶数",
        "1.5 L 作为窗口长度的依据",
        "1.6 kWh 表示方法",
        "1.7 N 为偶数时的分支",
        "1.8 L/min 表示的物理意义",
        "1.9 kWh 是否适用",
    ):
        doc.add_paragraph(t)
    book = inspect_source(source(tmp_path, doc), State())
    assert [b.role for b in book.blocks] == ["h1", "h2", "h3", *(["h4"] * 5), *(["h2"] * 8)]
    assert not book.pending


def test_address_statements_and_headings_in_one_section(tmp_path):
    doc = Document()
    for t in (
        "1.2.3 子网设置",
        "1.2.3.1 为服务器设置地址",
        "192.168.1.1 是默认网关",
        "10.0.0.3 为采集机的本地地址",
        "1.2.3.2 为什么选择本地服务器",
        "8.8.8.8 是 DNS 服务器",
        "192.168.1.20 对应备用服务器",
        "1.2.3.3 用于子网设置的参数",
    ):
        doc.add_paragraph(t)
    book = inspect_source(source(tmp_path, doc), State())
    assert [b.role for b in book.blocks] == ["h3", "h4", "body", "body", "h4", "body", "body", "h4"]
    assert not book.pending


def test_number_disorder_is_a_question_never_a_rewrite(tmp_path):
    doc = Document()
    lines = [
        "一、设备",
        "1.1 窗口",
        "1.1 采集",
        "1.3 记录",
        "1.3.1 数据",
        "二、校准",
        "2.2 后置",
        "2.1 前置",
        "2.3 确认",
        "2.3.1 参数",
        "三、验收",
        "3.1 初次",
        "3.2 复验",
        "3.5 交付",
        "3.5.1 日期",
        "3.5.1 地点",
        "3.5.3 签字",
    ]
    for t in lines:
        doc.add_paragraph(t)
    src = source(tmp_path, doc)
    initial = digest(src.snapshot)
    book = inspect_source(src, State())
    assert book.pending == {"2", "7", "13", "15"}
    for idx, text in [(2, "重复"), (7, "倒序"), (13, "跳号"), (15, "重复")]:
        e = book.by_code[str(idx)]
        assert text in e.question and "第 " in e.question
        assert book.decide([e], "accept")
    result, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert [p.text for p in Document(result.path).paragraphs] == lines
    assert digest(src.snapshot) == initial
    assert result.stats["review"] == 0


def test_separate_scopes_and_parent_typo_do_not_cascade(tmp_path):
    doc = Document()
    for t in [
        "一、范围",
        "1.1 参数",
        "1.1.1 校准",
        "1.2 实验",
        "1.2.1 校准",
        "二、阶段",
        "2.1 参数",
        "2.2 测量",
        "1.3 父级误录",
        "2.4 回放",
        "2.5 结论",
    ]:
        doc.add_paragraph(t)
    doc.add_paragraph("1.1 前言", "List Number")
    doc.add_paragraph("1.1 程序调用", "List Number")
    doc.add_paragraph("1.1 日期\t11")
    book = inspect_source(source(tmp_path, doc), State())
    assert book.pending == {"8"}
    assert "上级" in book.by_code["8"].question


def add_math(doc, n):
    p = doc.add_paragraph()
    math = ET.SubElement(p._p, M + "oMath")
    ET.SubElement(ET.SubElement(math, M + "r"), M + "t").text = "u = a + b"
    p.add_run(f"（{n}）")


def raster(doc, label):
    p = doc.add_paragraph()
    p.alignment = 1
    p.add_run().add_picture(graph(), width=Mm(49))
    p.add_run("    " + label)
    return p


def test_nonstandard_math_labels_require_a_choice_and_stay_intact(tmp_path):
    doc = Document()
    raster(doc, "[98]")
    raster(doc, "（图式甲）")
    p = doc.add_paragraph("[98] 参考资料中的")
    p.add_run().add_picture(graph(), width=Mm(4))
    p.add_run("表示角度")
    doc.add_paragraph("[98] 参考资料。")
    src = source(tmp_path, doc)
    book = inspect_source(src, State(preset(ENGINEERING_MATH)))
    assert book.pending == {"0:0", "1:0"}
    assert book.decide([book.by_code[i] for i in sorted(book.pending)], "math")
    result, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert [b.role for b in result.blocks] == ["equation", "equation", "ref", "ref"]
    assert all(b.locked and not b.assets[0].mixed for b in result.blocks[:2])
    before, after = [read_package(f).document for f in (src.snapshot, result.path)]
    for i in range(2):
        assert ET.tostring(list(before.iter(W + "p"))[i]) == ET.tostring(list(after.iter(W + "p"))[i])


@pytest.mark.parametrize("label", ["（97）", "（99a）", "（2-2）"])
def test_protected_raster_numbers_only_reserve_their_own_slot(tmp_path, label):
    doc = Document()
    doc.add_heading("第二章 试验", 1)
    add_math(doc, 7)
    raster(doc, label)
    add_math(doc, 8)
    doc.add_paragraph("代入式（8）和式（7）。")
    src = source(tmp_path, doc)
    data = catalog(analyze(read_package(src.snapshot)))
    first = make_plan(data)
    assert len(first.pending) == 1 and first.pending[0].kept
    plan = make_plan(data, settings(answers={first.pending[0].token.code: "keep"}))
    assert not plan.pending
    result = format_document(src.snapshot, src.next_path(), preset(ENGINEERING_MATH), numbering=plan.options)
    out = Document(result.path).paragraphs
    second = "2-3" if label == "（2-2）" else "2-2"
    assert out[1].text.strip() == "（2-1）"
    assert out[2].text.strip() == label
    assert out[3].text.strip() == f"（{second}）"
    assert out[4].text == f"代入式（{second}）和式（2-1）。"


def test_form_counts_and_caption_codes_are_not_citations(tmp_path):
    doc = Document()
    doc.add_heading("第一章 总图", 1)
    doc.add_paragraph("图4、A04 参考曲线")
    doc.add_paragraph("表1 项目")
    doc.add_paragraph("通道表2份，记录表1份。见表1与图4。")
    doc.add_paragraph("图7、B07 按图4与表1复算的结果")
    data = catalog(analyze(read_package(source(tmp_path, doc).snapshot)))
    assert [t.old for t in data.refs] == ["1", "4", "4", "1"]
    assert len(list(_mentioned("参见图1、2及3。"))) == 3
    assert len(list(_mentioned("按表1份额分配。"))) == 1


@pytest.mark.parametrize("behind", [True, False])
def test_reserved_side_requires_user_consent_and_preserves_wrap(tmp_path, behind):
    doc = Document()
    p = doc.add_paragraph("采集时的曲线与流量记录按秒对齐。" * 7)
    p.paragraph_format.right_indent = Mm(55)
    floating(p, "wrapNone", behind=behind)
    src = source(tmp_path, doc)
    original = digest(src.snapshot)
    book = inspect_source(src, State(preset(ENGINEERING_MATH)))
    entry = book.by_code["0:0"]
    assert "aside" in entry.allowed({}) and entry.proposed == "picture"
    assert "右侧" in entry.question
    assert book.decide([entry], "picture")
    keep, _ = calculate(src, src.next_path(), book.confirmed(), None)
    assert book.decide([entry], "aside")
    assert book.value(entry) == "aside"
    assert book.restore() == entry.code and book.value(entry) == "picture"
    assert book.restore(False) == entry.code and book.value(entry) == "aside"
    confirmed = State.restore(book.confirmed().recipe())
    updated, _ = calculate(src, src.next_path(), confirmed, None)
    assert updated.stats["side_aligned"] == 1
    assert updated.blocks[0].assets[0].kind == "picture"
    assert digest(src.snapshot) == original
    a, b, c = [
        next(read_package(f).document.iter(WP + "anchor")) for f in (src.snapshot, keep.path, updated.path)
    ]
    assert ET.tostring(a) == ET.tostring(b)
    pos = c.find(WP + "positionH")
    assert pos.get("relativeFrom") == "margin"
    pos.set("relativeFrom", "column")
    assert ET.tostring(a) == ET.tostring(c)
    skipped = format_document(
        src.snapshot, src.next_path(), preset(), skip={0}, media_choices=confirmed.media
    )
    assert not skipped.stats.get("side_aligned")


@pytest.mark.parametrize(
    "case", ["narrow", "locked", "two columns", "wrapSquare", "vertical", "cover", "offset"]
)
def test_positioned_graphics_must_not_move_when_ineligible(tmp_path, case):
    doc = Document()
    p = doc.add_paragraph("此页有独立标记，作者希望始终保留它的位置。" * 6)
    p.paragraph_format.right_indent = Mm(35 if case == "narrow" else 55)
    a = floating(p, "wrapSquare" if case == "wrapSquare" else "wrapNone")
    if case == "locked":
        a.set("locked", "1")
    if case == "two columns":
        doc.sections[0]._sectPr.find(W + "cols").set(W + "num", "2")
    if case == "vertical":
        a.find(f"{WP}positionV/{WP}posOffset").text = "-115000"
    if case == "cover":
        doc.add_paragraph("摘要")
    if case == "offset":
        h = a.find(WP + "positionH")
        h.remove(h[0])
        ET.SubElement(h, WP + "posOffset").text = "32768"
    src = source(tmp_path, doc)
    book = inspect_source(src, State())
    e = book.by_code["0:0"]
    assert not book.decide([e], "aside")
    assert "aside" not in e.allowed({})
    result = format_document(
        src.snapshot, src.next_path(), preset(ENGINEERING_MATH), media_choices={e.code: "aside"}
    )
    assert ET.tostring(next(read_package(src.snapshot).document.iter(WP + "anchor"))) == ET.tostring(
        next(read_package(result.path).document.iter(WP + "anchor"))
    )


@pytest.mark.parametrize("kind", ["residue", "real break", "field", "plain", "disabled"])
def test_merged_repeat_headers_preserve_structure_and_real_blanks(tmp_path, kind):
    doc = Document()
    tbl = doc.add_table(rows=8, cols=6)
    for j, row in enumerate(tbl.rows):
        if j < 2 and kind != "plain":
            ET.SubElement(row._tr.get_or_add_trPr(), W + "tblHeader")
        for k, cell in enumerate(row.cells):
            p = cell.paragraphs[0]
            p.add_run(str(k) if j or k in (0, 3) else "").bold = True
    for k in (0, 3):
        tbl.cell(0, k).merge(tbl.cell(0, k + 2))
    if kind == "real break":
        tbl.cell(0, 0).paragraphs[-1].add_run().add_break()
    elif kind == "field":
        ET.SubElement(tbl.cell(0, 0).paragraphs[-1]._p, W + "fldSimple").set(W + "instr", "PAGE")
    src = source(tmp_path, doc)
    profile = preset(ENGINEERING_MATH)
    profile.settings.repeat_header = kind != "disabled"
    res = format_document(src.snapshot, src.next_path(), profile)
    region = next(read_package(res.path).document.iter(W + "tr"))
    assert len(list(region.iter(W + "p"))) == 6 and [t.text for t in region.iter(W + "t")] == ["0", "3"]
    assert [x.get(W + "val") for x in region.iter(W + "gridSpan")] == ["3", "3"]
    compact = [
        n
        for n in region.iter(W + "spacing")
        if n.get(W + "lineRule") == "exact" and n.get(W + "line") == "20"
    ]
    assert len(compact) == (4 if kind == "residue" else 0)


@pytest.mark.parametrize(
    ("prog", "ext", "display"),
    [
        ("Visio.Drawing.11", "OLE", "Visio / OLE"),
        ("Visio.Drawing.15", "VSDX", "Visio / VSDX"),
        ("Excel.Sheet.12", "OLE", "OLE"),
    ],
)
def test_embedding_metadata_does_not_open_or_convert_the_object(prog, ext, display):
    p = ET.Element(W + "p")
    obj = ET.SubElement(ET.SubElement(p, W + "r"), W + "object")
    el = ET.SubElement(obj, "{urn:schemas-microsoft-com:office:office}OLEObject", ProgID=prog)
    el.set(R + "id", "rId8")
    (a,) = inspect_assets(p, 0, "", "", 12, {"rId8": ("word/embeddings/test.bin", ext)})
    assert (a.fmt, a.kind, a.fixed, a.ask) == (display, "other", True, False)


def test_preview_reuses_only_verified_positions_and_rechecks_snapshot(tmp_path, monkeypatch):
    from studio import analysis
    from studio.docxio import DocumentError
    from studio.renumber import preview_catalog

    doc = Document()
    doc.add_heading("第一章 总览", 1)
    doc.add_paragraph("表4 测量值")
    doc.add_paragraph("参见表4。")
    doc.add_table(rows=3, cols=3)
    doc.add_paragraph("图5 输入")
    src = source(tmp_path, doc)
    book = inspect_source(src, State())
    state = book.confirmed()
    result, _ = calculate(src, src.next_path(), state, None)
    before = preview_catalog(src, result)
    calls = []
    original = analysis.analyze

    def called(*args, **kw):
        calls.append(True)
        return original(*args, **kw)

    monkeypatch.setattr(analysis, "analyze", called)
    cached = preview_catalog(src, result)
    assert before.stamp == cached.stamp and not calls
    saved = src.plan
    src.plan = None
    assert preview_catalog(src, result).stamp == before.stamp and calls == [True]
    src.plan = saved
    result.blocks[0].kind = "group"
    with pytest.raises(DocumentError, match="结构不匹配"):
        preview_catalog(src, result)
    result.blocks[0].kind = "paragraph"
    doc.add_paragraph("又一条。")
    doc.save(src.snapshot)
    with pytest.raises(DocumentError, match="变化"):
        preview_catalog(src, result)


def test_direct_cell_formats_do_not_leak_between_rows_or_documents(tmp_path, monkeypatch):
    from studio import analysis
    from docx.shared import Pt

    doc = Document()
    table = doc.add_table(rows=6, cols=4)
    for j, row in enumerate(table.rows):
        for i, cell in enumerate(row.cells):
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(3)
            p.alignment = 1
            run = p.add_run(f"{j} / {i}")
            run.font.size = Pt(9 if j != 3 else 10.5)
            run.bold = j == 0
            if j == 4:
                num = ET.SubElement(p._p.get_or_add_pPr(), W + "numPr")
                ET.SubElement(num, W + "numId", {W + "val": str(i + 2)})
    src = source(tmp_path, doc)
    cached = analyze(read_package(src.snapshot))
    monkeypatch.setattr(analysis, "_cell_format", lambda pp, rp: None)
    direct = analyze(read_package(src.snapshot))
    assert cached.blocks == direct.blocks
    assert cached.blocks[1].original["bold"] and not cached.blocks[5].original["bold"]
    assert cached.blocks[13].original["size"] == 10.5
    cached.blocks[1].original.clear()
    assert cached.blocks[2].original["size"] == 9
    assert [b.original["num_id"] for b in cached.blocks[17:21]] == ["2", "3", "4", "5"]


def test_measurement_words_in_ordinary_titles_remain_headings(tmp_path):
    doc = Document()
    for text in (
        "1.1 L/min 表示方法",
        "1.2 kN 为单位的试验",
        "1.2.3 版固件支持情况",
        "1.2.4 驱动说明",
        "1.2.4.1 为何启用主机路由",
    ):
        doc.add_paragraph(text)
    book = inspect_source(source(tmp_path, doc), State())
    assert not book.pending
    assert [b.role for b in book.blocks] == ["h2", "h2", "h3", "h3", "h4"]


def test_local_section_numbers_can_restart_below_named_chapters(tmp_path):
    doc = Document()
    for title in ("校正记录", "回放记录"):
        doc.add_heading(title, 1)
        for text in ("1.1 目的", "1.2 设计", "1.2.1 检查"):
            doc.add_paragraph(text)
    book = inspect_source(source(tmp_path, doc), State())
    assert not book.pending
    assert [b.role for b in book.blocks] == ["h1", "h2", "h2", "h3"] * 2


@pytest.mark.parametrize(
    ("prefix", "front"),
    [
        (["本月试验汇总"], True),
        (["1.1 条件", "1.2 加载", "工作时长\t12"], True),
        (["1.1 条件", "1.2 加载"], False),
    ],
)
def test_manual_contents_can_be_one_line_or_several(tmp_path, prefix, front):
    doc = Document()
    for t in [*prefix, "本期工作\t3", "一、工作安排"]:
        doc.add_paragraph(t)
    a = analyze(read_package(source(tmp_path, doc).snapshot))
    assert a.blocks[0].front is front
    assert a.blocks[-2].role == "toc" and a.blocks[-2].locked
    assert not a.blocks[-1].front


def test_caption_code_is_still_reviewed_if_it_matches_a_real_target(tmp_path):
    doc = Document()
    doc.add_paragraph("图1、A04 对照")
    doc.add_paragraph("图A04 复测")
    data = catalog(analyze(read_package(source(tmp_path, doc).snapshot)))
    assert [r.old for r in data.refs] == ["A04"]
    assert make_plan(data).pending


def test_alternative_math_text_with_bracketed_label_is_protected(tmp_path):
    doc = Document()
    p = raster(doc, "[35]")
    next(p._p.iter(WP + "docPr")).set("descr", "equation")
    a = analyze(read_package(source(tmp_path, doc).snapshot))
    assert a.blocks[0].locked and a.blocks[0].role == "equation"
    assert not a.blocks[0].assets[0].ask


@pytest.mark.parametrize("following", ["上式给出了区间平均值。", "式中，x 为采样值。"])
def test_formula_explanation_improves_only_the_prompt(tmp_path, following):
    doc = Document()
    p = doc.add_paragraph()
    p.alignment = 1
    p.add_run().add_picture(graph(), width=Mm(54), height=Mm(18))
    doc.add_paragraph(following)
    src = source(tmp_path, doc)
    original = digest(src.snapshot)
    proposal = inspect_source(src, State())
    item = proposal.by_code["0:0"]
    assert proposal.pending == {"0:0"} and item.proposed == "math"
    assert "解释公式" in item.question
    assert "picture" in item.allowed({})
    # 必须先确认。底层排版器直接调用及手动选插图时都沿用原处理。
    with pytest.raises(ValueError, match="未判定"):
        calculate(src, src.next_path(), State(), None)
    direct = format_document(src.snapshot, src.next_path(), State().profile, cache=src.plan)
    assert direct.blocks[0].role == "picture"
    for chosen in ("picture", "math", "keep"):
        book = inspect_source(src, State())
        assert book.decide([book.by_code["0:0"]], chosen)
        result, _ = calculate(src, src.next_path(), book.confirmed(), None)
        assert result.blocks[0].assets[0].kind == chosen
        assert (result.blocks[0].role == "equation") is (chosen == "math")
        if chosen == "picture":
            assert digest(result.path) == digest(direct.path)
    assert digest(src.snapshot) == original


@pytest.mark.parametrize(
    "case", ["caption", "other", "square", "mixed", "not centered", "new heading", "style"]
)
def test_nearby_figures_do_not_change_on_formula_words(tmp_path, case):
    doc = Document()
    if case == "caption":
        doc.add_paragraph("图1 参考信号")
    p = doc.add_paragraph("这是普通正文" if case == "mixed" else "")
    if case != "not centered":
        p.alignment = 1
    p.add_run().add_picture(graph(), width=Mm(54), height=Mm(50 if case == "square" else 18))
    if case == "new heading":
        doc.add_heading("上式的误差与图示", 2)
    else:
        doc.add_paragraph(
            {"other": "上图展示了偏移量，按上式求值。", "style": "上式样图已调整。"}.get(case, "上式成立。")
        )
    src = source(tmp_path, doc)
    direct = analyze(read_package(src.snapshot))
    book = inspect_source(src, State())
    pos = 1 if case == "caption" else 0
    obj = direct.blocks[pos].assets[0]
    assert obj.kind != "math"
    assert book.blocks[pos].assets[0] == obj
