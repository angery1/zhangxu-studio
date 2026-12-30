"""新旧版本的普通排版对照。传入可信旧版的源码目录，临时生成普通文稿。

python scripts/compare_ordinary.py --baseline X:/path/to/previous-checkout
两版使用同一批原稿，各自在全新进程和隔离的配置目录中运行。不需要打开 Word。
逐项对比识别、待确认项、5 套模板的 DOCX 内容和可重编号文稿的结果。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def generate(root, d):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
    from docx.shared import Cm, Pt
    from lxml import etree as ET
    from scripts.make_mixed_report import graph, floating
    from scripts.make_layout_report import field
    from studio.docxio import W, M

    labels = {}

    def save(doc, n, label):
        labels[n] = label
        doc.core_properties.author = "Synthetic"
        doc.core_properties.last_modified_by = "Synthetic"
        f = d / (n + ".docx")
        assert not f.exists()
        doc.save(f)

    def intro(title):
        doc = Document()
        doc.add_paragraph(title, "Title")
        return doc

    def fill(doc, k=2):
        for s in [
            "本周的测量结果已按采集时间整理。潮湿环境下的波动较大，下一轮使用同一套条件再测一次。",
            "采集器每秒写入 100 组样本。完成采样后先补齐缺失标记，再按时间顺序合并记录。",
            "甲组记录有 24 个点，乙组记录有 22 个点。两组中共同出现的时刻进入统计表。",
            "为避免重复提交，值班人员在交接前检查修改记录，保留上一轮数据和本次确认日期。",
            "资料共分三份，原始记录、修订说明、汇总图表各一份。费用按实际使用时间结算。",
        ][:k]:
            doc.add_paragraph(s)

    def table(doc, n=4):
        t = doc.add_table(rows=n + 1, cols=4, style="Table Grid")
        for i, row in enumerate(t.rows):
            v = (
                ["代号", "次数", "均值", "判定"]
                if not i
                else [f"G{i:02}", str(10 + i), f"{2.75 + i / 10:.2f}", "合格" if i % 4 else "复测"]
            )
            for j, c in enumerate(row.cells):
                c.text = v[j]
                p = c.paragraphs[0]
                p.paragraph_format.line_spacing = 1.1 if i % 2 else 1.0
                p.alignment = Align.CENTER if i == 0 else Align.LEFT if j == 0 else Align.RIGHT
                r = p.runs[0]
                r.bold = not i
                r.font.size = Pt(10.5 if i else 11)
                r.italic = bool(i % 3 == 1 and j == 1)
        return t

    def math(doc, s, num=None):
        p = doc.add_paragraph()
        f = ET.SubElement(p._p, M + "oMath")
        ET.SubElement(ET.SubElement(f, M + "r"), M + "t").text = s
        if num:
            p.add_run(f"（{num}）")
        return p

    doc = Document()
    doc.add_paragraph("各位同事：")
    fill(doc, 4)
    doc.add_paragraph("工程组").alignment = Align.RIGHT
    doc.add_paragraph("2026 年 12 月 25 日").alignment = Align.RIGHT
    save(doc, "N01", "普通通知与落款")
    doc = intro("试验安排")
    for t in ("登记借用设备", "检查采样频率", "整理归档资料"):
        doc.add_paragraph(t, "List Number")
        fill(doc, 1)
    for s in ("网线与电源", "记录单和标签", "一份空白校验表"):
        doc.add_paragraph(s, "List Bullet")
    save(doc, "N02", "编号列表与项目符号")
    doc = Document()
    for i in range(1, 4):
        doc.add_heading(f"第{i}章 记录整理", 1)
        for j in range(1, 4):
            doc.add_heading(f"{i}.{j} 参考记录", 2)
            fill(doc, 2)
            if j == 2:
                doc.add_heading(f"{i}.{j}.1 数据范围", 3)
                fill(doc, 2)
    save(doc, "N03", "Word 样式的三级标题")
    doc = Document()
    for i, heading in enumerate(("一、背景与任务", "二、仪器调试", "三、交付检查"), 1):
        doc.add_paragraph(heading)
        for j, name in enumerate(("起始条件", "过程记录", "结论"), 1):
            doc.add_paragraph(f"{i}.{j} {name}")
            fill(doc, 2)
    save(doc, "N04", "正文样式的中文章号和数字小节")
    doc = intro("月度统计")
    doc.add_paragraph("表1 设备使用时长")
    table(doc, 6)
    doc.add_paragraph("如表1所示，工时数据已核对。")
    fill(doc)
    save(doc, "N05", "简单表格与手打表号")
    doc = Document()
    doc.add_heading("2 数据复核", 1)
    doc.add_paragraph("表2-1 测点统计")
    table(doc, 46)
    doc.add_paragraph("注  各列无量纲。")
    save(doc, "N06", "常规跨页数据表")
    doc = Document()
    doc.add_heading("第一章 曲线示例", 1)
    fill(doc)
    doc.add_picture(graph(), width=Cm(11))
    doc.add_paragraph("图1 样本幅值曲线", "Caption")
    doc.add_paragraph("图1给出了初始幅度，上限从首次测量确定。")
    save(doc, "N07", "单张嵌入图片与图注")
    doc = Document()
    doc.add_heading("一、统计关系", 1)
    p = doc.add_paragraph("设均方根为 ")
    f = ET.SubElement(p._p, M + "oMath")
    ET.SubElement(ET.SubElement(f, M + "r"), M + "t").text = "x"
    p.add_run("，按有符号均值计算误差。")
    math(doc, "y = ax + b", 1)
    doc.add_paragraph("由式（1）计算输出，再检查样本值。")
    math(doc, "x + y = z")
    save(doc, "N08", "行内和独立 Word 公式")
    doc = intro("基于成对读数的偏差分析")
    doc.add_paragraph("摘要")
    doc.add_paragraph("选取两个通道在同一时刻的读数计算绝对偏差，并比较三种工作状态。")
    doc.add_paragraph("关键词：偏差；标定；时间戳")
    doc.add_heading("一、方法", 1)
    fill(doc, 4)
    doc.add_heading("二、结果", 1)
    fill(doc, 3)
    doc.add_paragraph("参考文献")
    doc.add_paragraph("[1] 测量小组. 同步采集说明 [R]. 2026.")
    doc.add_paragraph("[2] 记录小组. 标定数据核对方法 [J]. 模拟资料, 2026, 8(2).")
    save(doc, "N09", "摘要、关键词和参考文献")
    doc = Document()
    doc.add_heading("Release notes", 1)
    for t in ("1.1 Overview", "1.2 Setup", "1.3 Timing and bandwidth"):
        doc.add_heading(t, 2)
        doc.add_paragraph(
            "The test covers 2.4 GHz and 5.8 GHz. No samples were removed from the original log."
        )
        doc.add_paragraph("Temperature remained at 22 °C. 以表中单次记录的时间为准。")
    doc.add_paragraph("Table 1  Summary")
    table(doc)
    save(doc, "N10", "中英文混排及英文表题")
    doc = Document()
    doc.add_paragraph("设备检测报告", "Title")
    doc.add_paragraph("编制单位  资料组")
    doc.add_paragraph("日期  2026 年 1 月")
    doc.add_page_break()
    doc.add_paragraph("目录")
    doc.add_paragraph("第一章 条件\t3")
    doc.add_paragraph("第二章 测量\t4")
    for heading in ["第一章 条件", "第二章 测量"]:
        doc.add_page_break()
        doc.add_heading(heading, 1)
        fill(doc, 4)
    save(doc, "N11", "封面、目录与分页符")
    doc = Document()
    doc.add_heading("第一章 操作说明", 1)
    for name in ["1.1 操作范围", "1.2 附件说明", "1.2.1 插图说明", "1.2.1.1 归档文件命名"]:
        doc.add_paragraph(name)
        fill(doc)
    doc.add_paragraph("1.1 GHz 表示频率")
    doc.add_paragraph("2026.10.10 这一天得到第 1 组读数。")
    doc.add_paragraph("1.2 版软件的修改记录见附录。")
    save(doc, "N12", "正常小节与含数字的正文")
    doc = Document()
    doc.add_paragraph("一、坐标修订")
    p = doc.add_paragraph("本段保留一个四周型环绕的示意图，同时保持段落内的阅读次序和图片位置。" * 4)
    floating(p)
    doc.add_paragraph("图1 坐标校正示意")
    p = doc.add_paragraph("标题页上的半透明水印保留原始位置。")
    floating(p, "wrapNone", True)
    p = doc.add_paragraph("留白太窄时沿用作者选择的浮动方式。")
    p.paragraph_format.right_indent = Cm(1.0)
    floating(p, "wrapNone")
    save(doc, "N13", "四周环绕、水印和窄侧边")
    doc = Document()
    doc.add_heading("1 估计结果", 1)
    doc.add_paragraph("1.1 试验内容")
    p = doc.add_paragraph("绘图时标为 ")
    p.add_run().add_picture(graph(), width=Cm(0.3))
    p.add_run("，单位为秒。")
    doc.add_paragraph("抄录的变量如下。")
    p = doc.add_paragraph()
    p.add_run().add_picture(graph(), width=Cm(4.6))
    p.add_run("  （2）")
    doc.add_paragraph("第一项计算使用式（2）。")
    save(doc, "N14", "行内小符号、普通带号图片")
    doc = Document()
    doc.add_heading("第二章 校核", 1)
    p = doc.add_paragraph()
    ET.SubElement(p._p, W + "bookmarkStart", {W + "name": "TableKey", W + "id": "1"})
    p.add_run("表")
    field(p, "SEQ 表 \\r 3 \\* ARABIC", "3")
    ET.SubElement(p._p, W + "bookmarkEnd", {W + "id": "1"})
    p.add_run("  结果校核")
    table(doc)
    p = doc.add_paragraph("参照")
    field(p, "REF TableKey \\h", "表3")
    p.add_run("计算。")
    save(doc, "N15", "正常 SEQ 和 REF 交叉引用")
    doc = Document()
    for t in [
        "一、结果汇总",
        "1.1 标定",
        "1.2 设备",
        "1.2.1 外设",
        "1.2.1.1 数据线",
        "1.2.1.2 电源",
        "1.3 时间",
    ]:
        doc.add_paragraph(t)
        fill(doc, 1)
    p = doc.add_paragraph("统计误差按 ")
    p.add_run("x").italic = True
    p.add_run("2").font.superscript = True
    p.add_run(" 计算。所有编号已经校对。")
    doc.add_paragraph("附录 A 常用术语")
    doc.add_paragraph("A.1 时间基准")
    fill(doc, 2)
    save(doc, "N16", "有序四级标题、上下标与附录")
    for code, name in [("N17", "demo"), ("N18", "exercise"), ("N19", "renumber")]:
        labels[code] = "章序示例 " + name
        shutil.copyfile(root / "studio/resources" / (name + ".docx"), d / (code + ".docx"))
    for code, name in [("N20", "chapter-review"), ("N21", "chapter-result")]:
        labels[code] = "随附校对示例 " + name
        shutil.copyfile(root / "docs" / (name + ".docx"), d / (code + ".docx"))
    doc = Document()
    for title, note in (
        ("1 网络结构", "先确定设备分组，再检查各组记录是否可分别导出。"),
        ("1.1 分层部署", "各楼层独立汇总，站点统一保存。"),
        ("1.1.1 转发方案", "本节比较两组记录的采集时间。"),
        ("1.1.1.1 是否启用主机路由", "以设备说明和现场记录为准。"),
        ("1.1.1.2 为什么引入网关", "老式传感器只提供串口，需统一时间戳。"),
        ("1.1.1.3 作为中继的主机", "主机将同一秒内的读数合并成一个批次。"),
        ("1.1.1.4 用于服务器的控制软件", "软件保留原始日志和单独的处理记录。"),
        ("1.1.1.5 为主机分配静态地址", "每个测点登记一个设备编号。"),
        ("1.2 参数取值", "用 N 表示样本数，L 表示窗口长度。"),
        ("1.3 N 是否需要校验", "校验可以避免把空批次引入后续的统计。"),
        ("1.4 N 为何取偶数", "每次测量和回放各有一条记录。"),
        ("1.5 L 作为窗口长度的依据", "两端的有效窗口取相同长度。"),
        ("1.6 kWh 表示方法", "将能耗字段单独列示。"),
        ("1.7 N 为偶数时的分支", "偶数个样本可以分成等长的两组。"),
        ("1.8 L/min 表示的物理意义", "这里使用的是体积流量。"),
        ("1.9 kWh 是否适用", "本次记录仅覆盖试验期间的能耗。"),
    ):
        doc.add_paragraph(title)
        doc.add_paragraph(note)
    save(doc, "N22", "手写网络技术标题、疑问句与字母变量")
    return labels


def exercise(code, ds, normal):
    from studio.presets import BUILTINS, preset, ENGINEERING_MATH
    from studio.session import create_source, calculate, State
    from studio.recognition import inspect_source
    from studio.docxio import digest
    from studio.renumber import preview_catalog, make_plan

    path = normal / (code + ".docx")
    h = digest(path)
    src = create_source(path, ds)
    book = inspect_source(src, State())
    qs = {item.code: [item.proposed, item.question] for item in book.entries if item.code in book.pending}
    for q in sorted(qs):
        if q not in book.pending:
            continue
        e = book.by_code[q]
        assert book.decide([e], e.proposed if e.proposed in e.allowed(book.state.profile.rules) else "keep")
    state = book.confirmed()
    r = dict(
        questions=qs,
        source=h,
        inspect=[
            [b.id, b.role, b.review, b.level, [(a.kind, a.fmt, a.wrap, a.ask) for a in b.assets]]
            for b in book.blocks
        ],
        runs={},
    )
    for idx, name in enumerate(BUILTINS):
        state.profile = preset(name)
        target = ds / (f"{code}-{idx}.docx")
        res, _ = calculate(src, target, state, None)
        assert not res.proof_block and target.exists(), (code, name, res.proof_block)
        meta = dict(
            name=name,
            digest=digest(target),
            roles=[[b.role, b.review, b.modified, b.level] for b in res.blocks],
            stats=res.stats,
            ids=res.reference_ids,
            valid=res.integrity,
        )
        if name == ENGINEERING_MATH:
            data = preview_catalog(src, res)
            plan = make_plan(data)
            meta["numbers"] = [
                [t.token.kind, t.token.role, t.token.a, t.token.old, t.new, t.pending, t.kept, t.target]
                for t in plan.rows
            ]
            if plan.rows:
                for _ in range(4):
                    if not plan.pending:
                        break
                    for item in plan.pending:
                        plan.options["answers"][item.token.code] = "keep"
                    plan = make_plan(data, plan.options)
                state.numbering = plan.options
                assert not plan.pending
                into = ds / (code + "-numbers.docx")
                with_nums, _ = calculate(src, into, state, None)
                assert not with_nums.stats.get("numbering_invalid")
                meta["renumbered_digest"] = digest(into)
        r["runs"][str(idx)] = meta
    assert digest(path) == h
    return r


def collect(project, folder):
    sys.path.insert(0, str(project))
    os.environ["ZHANGXU_HOME"] = str(folder / "settings")
    import studio

    if Path(studio.__file__).resolve().parent != project / "studio":
        raise RuntimeError("Studio 载入路径错误")
    cases = folder.parent / "cases"
    rows = {p.stem: exercise(p.stem, folder, cases) for p in sorted(cases.glob("*.docx"))}
    (folder / "log.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
    print(studio.VERSION, len(rows), "份普通文稿")


def compare(baseline):
    if not (baseline / "studio" / "__init__.py").is_file():
        raise ValueError("请提供含 studio 目录的旧版源码。")
    with TemporaryDirectory(prefix="Studio-Ordinary-") as temp:
        tmp = Path(temp)
        cases = tmp / "cases"
        cases.mkdir()
        sys.path.insert(0, str(ROOT))
        labels = generate(ROOT, cases)
        samples = []
        for name, project in [("previous", baseline), ("current", ROOT)]:
            folder = tmp / name
            folder.mkdir()
            subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--collect", str(project), str(folder)],
                cwd=project,
                check=True,
            )
            samples.append(json.loads((folder / "log.json").read_text("utf8")))
        old, new = samples
        if set(old) != set(new) or set(old) != set(labels):
            raise ValueError("样稿集合不一致")
        errors = []
        n = extra = 0
        for code, label in labels.items():
            before, after = old[code], new[code]
            for field in ("source", "questions", "inspect"):
                if before[field] != after[field]:
                    errors.append((code, label, field))
            for idx in sorted(set(before["runs"]) | set(after["runs"])):
                a, b = (s["runs"].get(idx, {}) for s in (before, after))
                n += 1
                extra += int("renumbered_digest" in b)
                for field in set(a) | set(b):
                    if a.get(field) != b.get(field):
                        errors.append((code, label, b.get("name", a.get("name")), field))
        print(f"模板对照 {n} 组，重编号 {extra} 组，差异 {len(errors)} 项。")
        for e in errors:
            print(" · ".join(e))
        return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--baseline", type=Path, help="受信任的旧版项目根目录")
    group.add_argument("--collect", nargs=2, type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.collect:
        collect(*(p.resolve(strict=True) for p in args.collect))
    else:
        sys.exit(compare(args.baseline.resolve(strict=True)))
