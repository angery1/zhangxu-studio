"""运行时构造兼容旧工程的测试稿，仓库不依赖个人 Word 文件。"""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from docx.shared import Cm
from lxml import etree as ET

from studio.docxio import W, VAL
from studio.formatter import format_document
from studio.presets import preset


def pytest_addoption(parser):
    parser.addoption("--legacy-dir", metavar="DIR", default=None, help="可选，使用本机三份旧版回归文稿")


def _numbered_document():
    doc = Document()
    # 只用一条自动编号定义，使首层重启和罗马数字测试与模板自带列表无关。
    tree = doc.part.numbering_part.element
    for child in list(tree):
        tree.remove(child)
    abstract = ET.SubElement(tree, W + "abstractNum", {W + "abstractNumId": "0"})
    ET.SubElement(abstract, W + "multiLevelType", {VAL: "multilevel"})
    for i in range(4):
        level = ET.SubElement(abstract, W + "lvl", {W + "ilvl": str(i)})
        ET.SubElement(level, W + "start", {VAL: "1"})
        ET.SubElement(level, W + "numFmt", {VAL: "decimal"})
        ET.SubElement(level, W + "pStyle", {VAL: doc.styles[f"Heading {i + 1}"].style_id})
        if i:
            ET.SubElement(level, W + "isLgl")
        text = "第%1章" if not i else "".join(f"%{k}." for k in range(1, i + 2))
        ET.SubElement(level, W + "lvlText", {VAL: text})
    seq = ET.SubElement(tree, W + "num", {W + "numId": "1"})
    ET.SubElement(seq, W + "abstractNumId", {VAL: "0"})
    return doc


def _make_source(target, with_captions):
    doc = _numbered_document()
    # 复用公开演示稿中的自制轨道曲线。
    demo = Path(__file__).resolve().parents[1] / "studio" / "resources" / "demo.docx"
    with ZipFile(demo) as z:
        plot = z.read("word/media/image1.png")
    n = 0
    for chapter in (1, 2):
        for depth in range(4):
            p = doc.add_heading("", level=depth + 1)
            props = p._p.get_or_add_pPr()
            num = ET.SubElement(props, W + "numPr")
            ET.SubElement(num, W + "ilvl", {VAL: str(depth)})
            ET.SubElement(num, W + "numId", {VAL: "1"})
            # 复现 Word 内置标题和错误的直接大纲级别冲突的场景。
            ET.SubElement(props, W + "outlineLvl", {VAL: str(depth + 1)})
        for _ in range(4 if chapter == 1 else 3):
            n += 1
            doc.add_paragraph(f"第 {n} 组样例数据用于验证图形和题注关系。")
            doc.add_picture(BytesIO(plot), width=Cm(9))
            if with_captions:
                doc.add_paragraph(f"图 {n}  卫星仰角示例", style="Caption")
        for j in (1, 2):
            doc.add_paragraph("下表列出本次验证的模拟读数。")
            if with_captions:
                doc.add_paragraph(f"表 {(chapter - 1) * 2 + j}  观测数据示例", style="Caption")
            table = doc.add_table(rows=3, cols=2)
            for cell, value in zip(table._cells, ("观测点", "仰角", "甲", str(12 + j), "乙", str(21 + j))):
                cell.text = value
    doc.save(target)


@pytest.fixture(scope="session")
def legacy_docs(tmp_path_factory, request):
    provided = request.config.getoption("--legacy-dir")
    if provided:
        return Path(provided).resolve(strict=True)
    folder = tmp_path_factory.mktemp("word-layout-fixtures")
    _make_source(folder / "功能测试.docx", True)
    plain = folder / "功能测试_题注测试.docx"
    _make_source(plain, False)
    profile = preset()
    profile.settings.add_figure = True
    profile.settings.add_table = True
    format_document(plain, folder / "功能测试_题注测试_styled.docx", profile)
    return folder
