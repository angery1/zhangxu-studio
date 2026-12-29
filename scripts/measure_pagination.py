"""在真实 Qt 窗口中复测同一个会话的分页等待。

只用于自动通过没有疑点的模拟稿。使用 --example 指向本次示例包的 01 原稿.docx，
省略时生成 3,025 段的压力稿。--project 可指定另一份已检出的、可信的 Studio 源码。
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

PROJECT = Path(__file__).resolve().parents[1]
EXAMPLE = "636e200641406a035de419ddd7bc534a83fa87c6ad5066fcdcc29f1203839b82"


def benchmark(source, folder, report, project, *, resources=False):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QMessageBox
    from studio import VERSION
    from studio.app import Studio
    from studio.docxio import digest
    from studio.presets import ENGINEERING
    from studio.session import Settings
    from studio.visual import desktop_app, init_ui
    import studio

    if Path(studio.__file__).resolve().parent != project / "studio":
        raise RuntimeError("载入的 Studio 与指定版本不符")
    start_digest = digest(source)
    app = desktop_app()
    app.setQuitOnLastWindowClosed(False)
    init_ui(app)
    cfg = Settings(folder / "settings")
    cfg.auto = True
    cfg.last = ENGINEERING
    cfg.recent_enabled = cfg.remember = False
    warnings = []
    old_warning = QMessageBox.warning
    QMessageBox.warning = lambda _, title, message, *rest: (
        warnings.append(str(message)) or QMessageBox.StandardButton.Cancel
    )
    result = {"version": VERSION, "sample": "engineering" if report else "stress", "seconds": {}}
    times = result["seconds"]

    def wait(ok, limit=320, interval=20):
        end = monotonic() + limit
        while True:
            QTest.qWait(interval)
            if warnings:
                raise RuntimeError(warnings[0])
            if ok():
                return
            if monotonic() > end:
                raise TimeoutError("本机分页没有按时完成。")

    def ready():
        return win.result and not win._opening and not win._processing and win.result_key == win.state.key()

    def open_and_wait(label, started):
        if hasattr(win, "intake"):
            wait(lambda: win.intake is not None)
            if win.intake.book.pending:
                raise ValueError("模拟稿出现疑点，请手动检查。")
            times[label + "_recognition"] = round(monotonic() - started, 3)
            win.intake.continue_btn.click()
        wait(ready)
        times[label + "_paragraphs"] = round(monotonic() - started, 3)
        if not win.stage.fresh:
            wait(lambda: win.stage.fresh or win.stage.proof_error and not win._active_proof, interval=30)
        if not win.stage.fresh:
            raise RuntimeError("Word 分页失败")
        times[label] = round(monotonic() - started, 3)
        wait(lambda: not win._active_proof)
        times[label + "_complete"] = round(monotonic() - started, 3)
        if win._proof_info()[0] != "Word":
            raise RuntimeError("本机未使用 Microsoft Word")
        if win.state.profile.name != ENGINEERING:
            raise RuntimeError("方案与测试条件不符")
        result[label + "_pages"] = list(win._proof_info()[1:])

    def change(name, action):
        started = monotonic()
        action()
        QTest.qWait(40)
        wait(lambda: ready() and win.stage.fresh and not win._active_proof and not win.proof_timer.isActive())
        times[name] = round(monotonic() - started, 3)

    def stamps():
        return tuple(digest(f) for f in (win.result.path, *(v.path for v in win.stage.views)))

    meter = None
    if resources:
        if __package__:
            from .resource_probe import ResourceProbe
        else:
            from resource_probe import ResourceProbe
        meter = ResourceProbe()
    started = monotonic()
    win = Studio(source, settings=cfg)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(1460, 810)
    win.show()
    app.setActiveWindow(win)
    try:
        if meter:
            meter.start(win)
        open_and_wait("first", started)
        if meter:
            result["resources"] = meter.exercise(source, wait, open_and_wait, stamps)
            result["unchanged_source"] = digest(source) == start_digest
            if not result["unchanged_source"]:
                raise ValueError("原稿发生变化。")
            return result
        original = stamps()
        change("f5", win.manual_proof)
        if report:
            change("unused_h9", lambda: win._edit("h9", "size", 19.0))
            if digest(win.result.path) != original[0]:
                raise RuntimeError("未使用的字号改变了 DOCX。")
            change("changed_h2", lambda: win._edit("h2", "size", 15.5))
            if digest(win.result.path) == original[0]:
                raise RuntimeError("二级标题字号未生效。")
        current = stamps()
        t = monotonic()
        win.open_path(source)
        open_and_wait("reopen", t)
        result["same_layout_on_reopen"] = digest(win.result.path) == current[0]
        result["same_files_on_reopen"] = stamps() == current
        result["unchanged_source"] = digest(source) == start_digest
        if not (result["same_layout_on_reopen"] and result["unchanged_source"]):
            raise ValueError("未能复现同一文稿与版式。")
    finally:
        if meter:
            meter.timer.stop()
        win.close()
        wait(lambda: not win.workspace.exists(), limit=90)
        QMessageBox.warning = old_warning
        result["temporary_files_cleared"] = True
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", type=Path, default=PROJECT, help="可信的 Studio 源码根目录")
    p.add_argument("--example", type=Path, help="本次公开示例中的 01 原稿.docx")
    p.add_argument("--resources", action="store_true", help="测量工作集、CPU 时间、连续翻页和五次重开后的定位")
    args = p.parse_args()
    repo = args.project.resolve(strict=True)
    if not (repo / "studio" / "app.py").is_file():
        p.error("未找到指定的 Studio 源码。")
    sys.path.insert(0, str(repo))
    with TemporaryDirectory(prefix="Studio-Timing-") as temp:
        folder = Path(temp)
        source = folder / "模拟原稿.docx"
        if args.example:
            raw = args.example.read_bytes()
            if sha256(raw).hexdigest() != EXAMPLE:
                p.error("自动计时只接受 7.0 系列示例包中未经另存的 01 原稿.docx。")
            source.write_bytes(raw)
        else:
            from scripts.benchmark import make_test_doc

            if args.resources:
                from multiprocessing import get_context

                generator = get_context("spawn").Process(target=make_test_doc, args=(source, 25))
                generator.start()
                generator.join()
                if generator.exitcode:
                    raise RuntimeError("生成合成压力稿失败。")
            else:
                make_test_doc(source, 25)
        data = benchmark(source, folder, bool(args.example), repo, resources=args.resources)
        print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
