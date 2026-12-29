"""从公开的编号练习生成多处重号的练习和参考答案。仅向新文件写入。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.analysis import analyze
from studio.docxio import W, read_package, write_package
from studio.formatter import format_document
from studio.presets import ENGINEERING_MATH, preset
from studio.renumber import catalog, make_plan


def create(folder):
    source = ROOT / "studio" / "resources" / "renumber.docx"
    exercise = folder / "chapter-review.docx"
    result = folder / "chapter-result.docx"
    if exercise.exists() or result.exists():
        raise FileExistsError("练习或结果已存在，请另选目录。")
    doc = read_package(source)
    a = analyze(doc)
    examples = {
        3: "本例采用三条合成轨迹。各站按表1设定的间隔同步采样，取同一时刻仰角最大的可见卫星作为参考星。",
        6: "图1中的峰值对应不同观测时刻。进入和退出门限见表1，接收机工作频率为 1.1 GHz。",
        26: "各站误差见表1。A 站和 B 站使用相同的校正参数，C 站单独估计慢变偏差。",
        68: "表1给出了各站的总体误差。续表按观测窗列出详情。采样间隔仍按上一章的表1确定。",
        151: "利用式（3）计算均方根误差。对照表1中的各站均值，表2记录复核结论。",
    }
    for i, text in examples.items():
        nodes = list(a.nodes[i].iter(W + "t"))
        b = a.blocks[i]
        if b.role != "body" or b.fields or b.formula or b.assets or not nodes:
            raise ValueError("编号练习结构已改变，请核对示例段落。")
        nodes[0].text = text
        for other in nodes[1:]:
            other.text = ""
    folder.mkdir(parents=True, exist_ok=True)
    write_package(source, exercise, doc.document, True)
    plan = make_plan(catalog(analyze(read_package(exercise))))
    # 此处是这份合成原稿的人工答案。第 69 项的第二处“表1”特指上一章。
    expected = [(3, "t10"), (6, "t10"), (26, "t27"), (45, "t27"), (68, "t27"), (68, "t10"), (151, "t27")]
    for row, (block, target) in zip(plan.pending, expected, strict=True):
        if row.token.block != block or target not in row.options:
            raise ValueError("手打引用或原表位置已改变。")
        plan.options["answers"][row.token.code] = target
    format_document(exercise, result, preset(ENGINEERING_MATH), numbering=plan.options)
    return exercise, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    for p in create(parser.parse_args().folder):
        print(p)
