"""录制素材只取随包的三份模拟稿。使用本机 Qt 控件、内置 Word 分页与独立设置。"""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from studio.visual import desktop_app, init_ui
from studio.session import Settings
from studio.app import Studio
from studio.appearance import Appearance
from studio.themes import THEMES, apply_theme
from studio.compare import CompareDialog
from studio.renumber import preview_catalog
from studio.number_dialog import NumberDialog


def wait(condition):
    end = monotonic() + 25
    while not condition():
        if monotonic() > end:
            raise TimeoutError("内置示例未能加载")
        QTest.qWait(25)


def capture(destination):
    destination.mkdir(parents=True, exist_ok=False)
    app = desktop_app()
    app.setQuitOnLastWindowClosed(False)
    init_ui(app)
    temp = TemporaryDirectory()
    cfg = Settings(Path(temp.name) / "session")
    cfg.auto = False
    cfg.recent_enabled = False
    cfg.remember = False
    cfg.show_intro = True
    cfg.reduce_motion = True
    window = Studio(settings=cfg)
    hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
    window.setAttribute(hidden)
    window.resize(1400, 840)
    window.show()
    book = {}

    def record(stem, widget=window, **objects):
        QTest.qWait(145)
        if not window.source.demo or window.intake and not window.intake.source.demo:
            raise RuntimeError("演示只允许内置稿")
        image = widget.grab()
        w, h = widget.width(), widget.height()
        coords = {}
        for name, item in objects.items():
            if not item.isVisible():
                continue
            p = item.mapTo(widget, item.rect().center())
            coords[name] = [round(p.x() / w, 4), round(p.y() / h, 4)]
        book[stem] = dict(width=image.width(), height=image.height(), points=coords)
        if not image.save(str(destination / (stem + ".png"))):
            raise ValueError("写入素材失败")
        print(stem, image.width(), image.height(), flush=True)

    def ready():
        wait(
            lambda: (
                not window.intake
                and window.result
                and window.stage.fresh
                and not window._opening
                and window.result_key == window.state.key()
                and not window._processing
                and not window.calc_timer.isActive()
            )
        )
        wait(lambda: all(v.anchor.pages and not v.index_timer.isActive() for v in window.stage.views))

    def setup(dialog, w, h):
        dialog.setAttribute(hidden)
        dialog.resize(w, h)
        dialog.show()
        QTest.qWait(125)

    try:
        ready()
        record("start", practice=window.stage.practice)
        window.stage.intro.hide()
        record("studio", theme=window.appearance_btn, guide=window.help, number=window.numbers_btn)
        window._choose(2)
        record("compare-pages")
        window._choose(-1)
        window.open_practice()
        wait(lambda: window.intake and window.intake.isVisible())
        page = window.intake
        record("review", all_media=page.side_buttons["media"][0], accept=page.apply)
        page.filter("media")
        for code, name in (
            ("7:0", "image-math"),
            ("5:0", "symbol"),
            ("5:1", "symbol-b"),
            ("10:0", "image-display"),
            ("13:0", "ask"),
            ("16:0", "vector"),
            ("18:0", "floating"),
            ("24:0", "pdf"),
        ):
            page.refresh(code)
            assert page.focus_code == code
            record(name, detail=page.preview, choice=page.role, accept=page.apply)
        page.filter("heads")
        record("levels")
        page.filter("body")
        page.search.setText("GHz")
        record("measurement", term=page.search, detail=page.reason)
        page.search.clear()
        page.filter("pending")
        for i in range(6):
            assert not page.continue_btn.isEnabled()
            record("decide-" + str(i + 1), accept=page.apply, hold=page.keep)
            page.apply.click()
        assert not page.book.pending and page.continue_btn.isEnabled()
        record("decided", proceed=page.continue_btn)
        page.continue_btn.click()
        ready()
        assert window.result.stats["image_math"] == 3 and window.result.stats["symbols"] == 2
        record("mixed", number=window.numbers_btn, appearance=window.appearance_btn)
        window.open_number_lab()
        wait(lambda: window.intake and window.intake.source.number_lab)
        page = window.intake
        page.filter("captions")
        record("cross-chapter", proceed=page.continue_btn)
        page.continue_btn.click()
        ready()
        window.toast.hide()
        window.stage.go(1)
        record("number-lab", number=window.numbers_btn)
        dlg = NumberDialog(window, preview_catalog(window.source, window.result))
        setup(dlg, 1150, 745)
        row = dlg.current()
        assert row.pending and row.token.kind == "manual" and not dlg.submit.isEnabled()
        record("renumber", dlg, first=dlg.shortcuts[0], second=dlg.shortcuts[1], accept=dlg.resolve)
        dlg.shortcuts[1].click()
        record("choose-table", dlg, accept=dlg.resolve)
        dlg.resolve.click()
        assert dlg.submit.isEnabled() and not dlg.plan.pending
        record("resolved", dlg, apply=dlg.submit)
        dlg.submit.click()
        window._apply_numbering(dlg.output)
        dlg.deleteLater()
        ready()
        assert window.result.stats["manual_refs"] == 5
        window.toast.hide()
        window._choose(row.token.block)
        record("applied", focus=window.compare_btn)
        dlg = CompareDialog(window, window.compared, row.token.block)
        setup(dlg, 1200, 756)
        dlg.scope.choose("numbers")
        dlg.refresh(initial=row.token.block)
        record("focus", dlg, confirm=dlg.done_btn, full=dlg.mode.buttons["full"])
        dlg.done_btn.click()
        record("focus-links", dlg, confirm=dlg.done_btn, full=dlg.mode.buttons["full"])
        assert all(len(h.paper.slice.rect or ()) == 2 for h in dlg.halves)
        dlg.mode.buttons["full"].click()
        record("focus-page", dlg, clip=dlg.mode.buttons["clip"])
        dlg.mode.buttons["clip"].click()
        dlg.scope.choose("math")
        dlg.refresh(
            initial=next(b.id for b in window.result.blocks if b.number_changes and b.role == "equation")
        )
        record("focus-math", dlg)
        dlg.mode.buttons["text"].click()
        dlg.scope.choose("refs")
        dlg.refresh(initial=row.token.block)
        record("focus-text", dlg)
        dlg.mode.buttons["clip"].click()
        apply_theme(app, "ocean")
        dlg.scope.choose("refs")
        dlg.refresh(initial=row.token.block)
        record("ocean-citation", dlg)
        dlg.step(1)
        record("ocean-links", dlg)
        dlg.close()
        dlg.deleteLater()
        window._choose(-1)
        window._compare_objects("math")
        record("equations")
        window.stage.change_mode("split")
        window.stage.recent_bar.hide()
        window.stage.go(1)
        window.toast.hide()
        apply_theme(app, "porcelain")
        dlg = Appearance(window)
        setup(dlg, 697, 502)
        record("themes", dlg, graphite=dlg.cards["graphite"])
        dlg.cards["graphite"].click()
        record("themes-dark", dlg, apply=dlg.submit)
        dlg.reject()
        dlg.deleteLater()
        for theme in THEMES:
            apply_theme(app, theme)
            record("workspace-" + theme)
        apply_theme(app, "porcelain")
        window.open_path(ROOT / "studio" / "resources" / "demo.docx", True)
        ready()
        window.stage.intro.hide()
        apply_theme(app, "ocean")
        record("studio-dark", export=window.export)
        apply_theme(app, "porcelain")
        (destination / "frames.json").write_text(json.dumps(book, indent=2), "utf8")
    finally:
        window.close()
        wait(lambda: not window.workspace.exists())
        temp.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="新建的截图目录")
    capture(parser.parse_args().destination.resolve())
