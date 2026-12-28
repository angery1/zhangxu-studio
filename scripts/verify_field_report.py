"""只读验证 make_field_report.py 生成的工程稿及其排版稿，禁止用于通用 DOCX 判定。

参数依次是原始 DOCX、导出 DOCX 和 Studio 导出的排版 PDF。可再带上
--reopened 从导出 DOCX 重新打开生成的 PDF，核对每页文字、链接与像素。
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from lxml import etree as ET
import pymupdf as pdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.docxio import MAIN, W, M, WP, xml
from studio.references import page_references


def require(ok, what):
    if not ok:
        raise ValueError(what)


def contents(source, output):
    with ZipFile(source) as a, ZipFile(output) as b:
        require(sorted(a.namelist()) == sorted(b.namelist()), "文档组成发生变化")
        require([s for s in a.namelist() if a.read(s) != b.read(s)] == [MAIN], "应仅修改正文 XML")
        orig, new = xml(a.read(MAIN)), xml(b.read(MAIN))
    before, after = map(page_references, (orig, new))
    require(
        len(before) == len(after) == 54 and [v.name for v in before] == [v.name for v in after],
        "目录或交叉引用的 PAGEREF 结构不符",
    )
    numbers = [int(r.text.text) for r in after]
    updates = sum(x.text.text != y.text.text for x, y in zip(before, after))
    # 在独立内存树里抹平允许的页码差异，然后校验所有文字和关键对象。
    for x, y in zip(before, after):
        y.text.text = x.text.text
    # 工程报告方案调整四边页边距，保留纸张方向、页眉页脚间距和装订线。
    for tree in (orig, new):
        for margin in tree.iter(W + "pgMar"):
            for key in ("top", "bottom", "left", "right"):
                margin.attrib.pop(W + key, None)
    for name in ("t", "instrText", "fldChar", "bookmarkStart", "bookmarkEnd", "numPr", "sectPr"):
        same_subtrees(orig, new, W + name)
    same_subtrees(orig, new, M + "oMath")
    for tag, n in ((M + "oMath", 16), (W + "tbl", 15), (W + "sectPr", 5), (WP + "extent", 10)):
        require(len(list(new.iter(tag))) == n, "对象数量异常 " + tag)
    fits = 0
    for a, b in zip(orig.iter(WP + "extent"), new.iter(WP + "extent"), strict=True):
        w, h, x, y = map(int, (a.get("cx"), a.get("cy"), b.get("cx"), b.get("cy")))
        require(0 < x <= w and 0 < y <= h and abs(w / h - x / y) < 1e-5, "图形放大或比例改变")
        fits += int((w, h) != (x, y))
    print(f"DOCX 文字、域指令、书签、自动编号、分节和 16 个公式完整，{fits} 个图形等比缩小。")
    print(f"已核对 54 个 PAGEREF，其中 {updates} 个页码变化。")
    return numbers


def same_subtrees(orig, new, tag):
    def seq(tree):
        return [ET.tostring(el, with_tail=False) for el in tree.iter(tag)]

    require(seq(orig) == seq(new), "受保护的 XML 有差异 " + tag)


def check_pages(doc, numbers):
    require(Counter(k[0] for k in doc.get_toc()) == dict(enumerate((8, 22, 18, 3, 3, 3), 1)), "六级标题大纲不完整")
    wide, rows, links = [], [], []
    for p in doc:
        s = p.get_text()
        require(not re.search(r"错误[!！]|未找到引用|Error!|�|\\arg", s, re.I), f"第 {p.number + 1} 页有错误标记")
        if p.rect.width > p.rect.height:
            wide.append(p.number + 1)
        if "站号窗口起点终点有效缺测偏差均方根P95极值超限" in "".join(s.split()):
            require(p.number + 1 in wide, "宽表落到了竖页")
            rows.append((p.number + 1, re.findall(r"([ABC][12])\s*(W0[1-8])\s+", s)))
        for obj in p.get_links():
            require(obj["kind"] == pdf.LINK_GOTO and 0 <= obj["page"] < len(doc), f"第 {p.number + 1} 页链接失效")
            links.append((obj["page"] + 1, p.get_textbox(obj["from"]).strip()))
    require(len(wide) < len(doc) and sum(int(i - 1 not in wide) for i in wide) == 2, "横竖页分组异常")
    expected = [(site, f"W{n:02d}") for site in ("A1", "A2", "B1", "B2", "C1", "C2") for n in range(1, 9)]
    require([r for _, page in rows for r in page] == expected, "横向长表漏行、乱序或缺少重复表头")
    print(
        f"PDF 共 {len(doc)} 页，横页 {wide}，长表分布 "
        + "、".join(f"第 {p} 页 {len(r)} 行" for p, r in rows)
        + "。"
    )
    # 生成器按正文顺序先建 48 项目录，再写入 6 处十进制正文页码和其他交叉引用。
    numbered = links[:48] + [(n, t) for n, t in links[48:] if t.isdigit()]
    require(len(links) == 96 and [n for n, _ in numbered] == numbers, "链接目标与 DOCX 中的页码不符")
    for n, t in numbered:
        visible = re.search(r"\d+$", t)
        require(visible and int(visible[0]) == n, f"跳至第 {n} 页的链接显示了错误页码")
    print("六级大纲共 57 项，96 个跳转目标有效，目录和正文页码与各自的跳转目标一致。")


def compare(doc, other):
    def pixels(page):
        return sha256(page.get_pixmap(matrix=pdf.Matrix(1.6, 1.6), alpha=False).samples).digest()

    def links(page):
        return [(k["kind"], k.get("page"), k.get("from"), k.get("to")) for k in page.get_links()]

    require(len(doc) == len(other) and doc.get_toc() == other.get_toc(), "重开后的页数或大纲发生变化")
    for i, p in enumerate(doc):
        q = other[i]
        require(
            p.get_text() == q.get_text() and links(p) == links(q) and pixels(p) == pixels(q),
            f"第 {i + 1} 页重开后文字、链接或画面有差异",
        )
    print(f"重新打开后 {len(doc)} 页文字、链接与像素均一致（115.2 dpi）。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for word in ("source", "output", "preview"):
        parser.add_argument(word, type=Path)
    parser.add_argument("--reopened", type=Path)
    args = parser.parse_args()
    numbers = contents(args.source, args.output)
    with pdf.open(args.preview) as doc:
        check_pages(doc, numbers)
        if args.reopened:
            with pdf.open(args.reopened) as other:
                compare(doc, other)


if __name__ == "__main__":
    main()
