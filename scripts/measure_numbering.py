"""用合成的 20 章、1,200 个表题和 2,400 处引用测量编号窗口，不启动 Word。"""

from __future__ import annotations

import argparse
from itertools import product
import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import psutil
from docx import Document


def generate(path):
    d = Document()
    for ch, i in product(range(1, 21), range(1, 61)):
        if i == 1:
            d.add_heading(f"第{ch}章 站点校准与核验", 1)
        d.add_paragraph(f"表{i} 第{ch}组设备的第{i}类观测量与残余偏差")
        d.add_paragraph(f"本组测量结果参见表{i}，另请参照表{1 + i % 60}。")
    d.save(path)


def run(path, project):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(project))
    from PyQt6.QtWidgets import QApplication
    import studio
    from studio.analysis import analyze
    from studio.docxio import digest, read_package
    from studio.number_dialog import NumberDialog
    from studio.renumber import catalog, make_plan
    from studio.themes import apply_theme

    if Path(studio.__file__).resolve().parent != project / "studio":
        raise ValueError("载入的 Studio 与指定版本不符。")
    app = QApplication([])
    app.setStyle("Fusion")
    apply_theme(app, "porcelain")
    original = digest(path)
    data = catalog(analyze(read_package(path)))
    for _ in range(3):
        plan = make_plan(data)
    if (len(data.targets), len(plan.pending)) != (1200, 2400):
        raise ValueError("案例未产生预期的候选数量。")

    proc = psutil.Process()
    initial_rss = proc.memory_info().rss
    start = perf_counter()
    dlg = NumberDialog(None, data)
    dlg.resize(1130, 740)
    dlg.show()
    app.processEvents()
    report = {"version": studio.VERSION, "open_ms": round((perf_counter() - start) * 1000, 2)}

    def measure(callback, repeats):
        values = []
        for j in range(repeats):
            start = perf_counter()
            callback(j)
            app.processEvents()
            values.append((perf_counter() - start) * 1000)
        return round(median(values), 2)

    def select(j):
        dlg.list.setCurrentIndex(dlg.model.index((j * 7 + 1) % 1176 * 3 + 1, 0))

    visited = []

    def confirm(_):
        visited.append(dlg.current().token.code)
        dlg.pick.choose(dlg.matches[0])
        dlg._picked()
        dlg.resolve.click()

    try:
        report["select_ms"] = measure(select, 32)
        dlg.filter.set("pending")
        dlg.refresh()
        app.processEvents()
        report["confirm_ms"] = measure(confirm, 8)
        report["in_order"] = visited == [r.token.code for r in plan.pending[:8]]
        report["rss_delta_mib"] = round((proc.memory_info().rss - initial_rss) / (1024 * 1024), 2)
        if len(dlg.plan.pending) != 2392 or digest(path) != original:
            raise ValueError("确认数量或原稿校验异常。")
    finally:
        dlg.close()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, default=Path(__file__).resolve().parents[1], help="可信的源码目录"
    )
    args = parser.parse_args()
    with TemporaryDirectory(prefix="Studio-Numbering-") as directory:
        path = Path(directory) / "sample.docx"
        generate(path)
        print(json.dumps(run(path, args.project.resolve(strict=True)), ensure_ascii=False))
