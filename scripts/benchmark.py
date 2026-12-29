"""生成重复段落、嵌入公式与跨页表的测试稿，测量本地排版和可选 Office 实际分页。
默认不启动 Office。产物只在全新临时目录生成和清理。
"""

from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

from multiprocessing import get_context
from lxml import etree as ET
import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.docxio import M, digest
from studio.formatter import format_document
from studio.presets import preset


def make_test_doc(file, chapters):
    from docx import Document

    d = Document()
    for ch in range(1, chapters + 1):
        d.add_heading(f"第{ch}章 试验条件与链路测量", 1)
        for sec in range(1, 9):
            d.add_heading(f"{ch}.{sec} 观测窗口与信号特征", 2)
            for _ in range(10):
                p = d.add_paragraph("根据当前轨道根数，对低轨卫星过境时间和链路覆盖范围进行计算。")
                p.add_run("每段保留原有的局部强调、").bold = True
                p.add_run("英文标记 QPSK 和相关的采样配置。")
            p = d.add_paragraph("行内公式 ")
            p._p.append(
                ET.fromstring(
                    f'<m:oMath xmlns:m="{M[1:-1]}"><m:f><m:num><m:r><m:t>r</m:t></m:r></m:num><m:den><m:r><m:t>z</m:t></m:r></m:den></m:f></m:oMath>'
                )
            )
            p.add_run(" 表示当前估计结果。")
        t = d.add_table(rows=4, cols=6)
        for index, cell in enumerate(t._cells):
            cell.text = str(index)
    d.save(file)


def ui_run(path, engineering=False):
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from PyQt6.QtTest import QTest
    from PyQt6.QtCore import Qt
    from studio.visual import init_ui
    from studio.app import Studio
    from studio.session import Settings
    from studio.linking import linked_position

    proc = psutil.Process()
    timings = {}
    errors = []
    start = time.monotonic()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    init_ui(app)
    QMessageBox.warning = lambda parent, title, text: errors.append(str(text))
    cfg = Settings(path.parent / "private_settings")
    cfg.auto = True
    if engineering:
        from studio.presets import ENGINEERING

        cfg.last = ENGINEERING
    cfg.recent_enabled = False
    win = Studio(path, settings=cfg)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(1480, 772)
    win.show()
    elapsed = lambda: round(time.monotonic() - start, 3)
    word_peak = worker_peak = 0
    word_pids = set()
    last_sample = -1
    try:
        while elapsed() < 320 and not errors:
            QTest.qWait(80)
            if elapsed() - last_sample > 0.75:
                last_sample = elapsed()
                for child in proc.children():
                    try:
                        worker_peak = max(worker_peak, child.memory_info().rss)
                    except psutil.Error:
                        continue
                if win._active_proof:
                    events = win._active_proof.root / "events.jsonl"
                    if events.exists():
                        for line in events.read_text(encoding="utf8").splitlines():
                            try:
                                e = json.loads(line)
                                if e.get("owned_pid"):
                                    word_pids.add(e["owned_pid"])
                            except ValueError:
                                pass
                for pid in word_pids:
                    try:
                        process = psutil.Process(pid)
                        if process.name().lower() == "winword.exe":
                            word_peak = max(word_peak, process.memory_info().rss)
                    except psutil.Error:
                        continue
            if win.intake and not win.intake.busy:
                timings["recognition_s"] = elapsed()
                if win.intake.book.pending:
                    raise RuntimeError("压力稿出现意外的待判定段落。")
                win.intake.continue_btn.click()
            if win.result and not win._opening and "quick_view_s" not in timings:
                timings.update(quick_view_s=elapsed(), docx_s=round(win.result.elapsed, 3), stats=win.result.stats)
            if win.stage.fresh and "full_view_s" not in timings:
                timings.update(full_view_s=elapsed(), proof=win._proof_info())
                win.stage.go(win.stage.views[1].num_pages - 1)
            if (
                win.stage.fresh
                and all(not v.index_timer.isActive() for v in win.stage.views)
                and not win._active_proof
            ):
                timings["index_complete_s"] = elapsed()
                a, b = win.stage.views
                timings["mapped_anchors"] = [len(v.anchor.locations) for v in (a, b)]
                miss = []
                for view, other in ((a, b), (b, a)):
                    pairs = [linked_position(view, other, i, 0)[0] for i in range(view.num_pages)]
                    miss.append(sum(p > q for p, q in zip(pairs, pairs[1:])))
                timings["whole_page_backward_jumps"] = miss
                if b.num_pages > 125:
                    win.stage._focus(1)
                    win.stage.go(125)
                    timings["page_126"] = [v.position()[0] + 1 for v in (a, b)]
                # 将 Word 的退出时间与用户实际可操作的等待分开记录。
                while win.proof_pool.hosts and elapsed() < 320:
                    QTest.qWait(90)
                timings["released_office_s"] = elapsed()
                QTest.qWait(700)
                mem = proc.memory_info()
                timings.update(
                    studio_working_MiB=round(mem.rss / 2**20, 1),
                    studio_peak_working_MiB=round(getattr(mem, "peak_wset", 0) / 2**20, 1),
                    studio_private_MiB=round(getattr(mem, "private", 0) / 2**20, 1),
                    worker_sampled_MiB=round(worker_peak / 2**20, 1),
                    word_sampled_MiB=round(word_peak / 2**20, 1),
                )
                cpu = sum(proc.cpu_times()[:2])
                QTest.qWait(3000)
                timings["cpu_seconds_3s_idle"] = round(sum(proc.cpu_times()[:2]) - cpu, 4)
                first = (digest(win.result.path), digest(a.path), digest(b.path))
                timings["profile"] = win.state.profile.name

                def measure(action):
                    t0 = time.monotonic()
                    action()
                    while time.monotonic() - t0 < 200 and not errors:
                        QTest.qWait(25)
                        if win.intake and not win.intake.busy:
                            if win.intake.book.pending:
                                raise RuntimeError("重新打开出现未处理项目")
                            win.intake.continue_btn.click()
                        if (
                            not win._opening
                            and not win._processing
                            and not win._active_proof
                            and win.stage.fresh
                            and win.result_key == win.state.key()
                            and not win.calc_timer.isActive()
                            and not win.proof_timer.isActive()
                        ):
                            duration = round(time.monotonic() - t0, 3)
                            if first != (digest(win.result.path), digest(a.path), digest(b.path)):
                                raise RuntimeError("重复预览的文件与首轮不一致")
                            return duration
                    raise RuntimeError("。".join(errors) or "重复预览超时")

                timings["latest_f5_s"] = measure(win.manual_proof)
                timings["unused_level_s"] = measure(lambda: win._edit("h9", "size", 19.0))
                timings["reopen_s"] = measure(lambda: win.open_path(path))
                timings["reused_identical_files"] = True
                timings["hits"] = win.proof_store.hits
                return timings
            if (
                win.result
                and not win.stage.busy
                and not win.stage.fresh
                and not win._active_proof
                and not win.proof_timer.isActive()
                and not win._opening
            ):
                errors.append(win.stage.doc_state.toolTip())
        raise RuntimeError("。".join(errors) or "分页超时")
    finally:
        win.close()
        for _ in range(300):
            if not win.proof_pool.hosts and not win.tasks and not win.workspace.exists():
                break
            QTest.qWait(100)
        timings["workspace_cleared"] = not win.workspace.exists()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chapters", type=int, default=25)
    parser.add_argument("--office", action="store_true")
    parser.add_argument("--engineering", action="store_true", help="使用工程报告方案")
    args = parser.parse_args()
    if not 1 <= args.chapters <= 80:
        parser.error("chapters 应在 1 到 80 之间")
    with TemporaryDirectory(prefix="Studio-Bench-") as d:
        path = Path(d) / "长文档.docx"
        # 单独生成合成文稿，避免 python-docx 的对象图和分配器缓存影响 Studio 进程的工作集。
        generator = get_context("spawn").Process(target=make_test_doc, args=(path, args.chapters))
        generator.start()
        generator.join()
        if generator.exitcode:
            raise RuntimeError("生成测试稿失败")
        original = digest(path)
        if args.office:
            info = ui_run(path, args.engineering)
        else:
            from studio.presets import ENGINEERING, DEFAULT

            result = format_document(
                path, path.with_name("out.docx"), preset(ENGINEERING if args.engineering else DEFAULT)
            )
            info = {"stats": result.stats, "docx_s": round(result.elapsed, 3)}
        info["original_unchanged"] = digest(path) == original
        print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
