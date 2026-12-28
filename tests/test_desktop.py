"""在真正的 Qt Windows 平台上离屏跑控件回归，不打开用户文档。"""

import os
import sys
import time

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox, QDialog, QFileDialog
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from studio.app import Studio
from studio.session import Settings
from studio.visual import init_ui, ASSETS, desktop_app
from studio.presets import ENGINEERING, DEFAULT
from studio.review import BlockDialog
from studio.docxio import digest

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def until(fn, timeout=4000):
    start = time.monotonic()
    while not fn() and time.monotonic() - start < timeout / 1000:
        QTest.qWait(25)
    assert fn()


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or desktop_app()
    a.setQuitOnLastWindowClosed(False)
    init_ui(a)
    return a


@pytest.fixture()
def window(app, tmp_path, monkeypatch):
    errors = []

    def warning(self, title, text, *_):
        errors.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", warning)
    config = Settings(tmp_path / "state")
    config.auto = False
    w = Studio(settings=config)
    w.test_errors = errors
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.resize(1460, 800)
    w.show()
    until(lambda: w.result and w.stage.fresh)
    until(lambda: all(not v.index_timer.isActive() and v.anchor.locations for v in w.stage.views))
    yield w
    w.close()
    until(lambda: not w.tasks and not w.proof_pool.hosts)
    QTest.qWait(25)
    assert not errors


def wait_result(w):
    until(lambda: w.result_key == w.state.key() and not w._processing and not w.calc_timer.isActive())


def choose(combo, key):
    idx = combo.findData(key)
    assert idx >= 0
    combo.setCurrentIndex(idx)
    combo.activated.emit(idx)


def test_demo_and_text_mapping(window):
    w = window
    assert w.stage.views[0].num_pages == w.stage.views[1].num_pages == 3
    assert w.stage.views[0].doc is not None and not w.proof_pool.hosts
    w.nav.view.setCurrentIndex(w.nav.model.index(w.nav.model.lookup[28]))
    assert w.inspector.current == "h6" and w._selection == 28
    assert all(v.position()[0] == 1 for v in w.stage.views)
    w.stage.go(0)
    v = w.stage.views[1]
    page, rect = v.anchor.locations[12]
    assert page == 0 and rect.y() > 600 and rect.height() > 0
    pos = v._rect(0).topLeft() + rect.center() * v.scale
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=pos.toPoint())
    assert w._selection == 12 and w.inspector.current == "body"
    w.stage.marks.click()
    assert v.mark
    w.stage.set_zoom(1.2)
    assert v.horizontalScrollBar().maximum() > 0
    w.stage.set_zoom("fit")
    w.stage.next.click()
    assert all(p.position()[0] == 1 for p in w.stage.views)
    w.stage.sync.click()
    w.stage.go(2)
    assert [p.position()[0] for p in w.stage.views] == [1, 2]
    w.stage.sync.click()
    assert all(p.position()[0] == 2 for p in w.stage.views)
    w.stage.change_mode("after")
    assert w.stage.panes[0].isHidden()
    w.stage.change_mode("details")
    assert w.stage.stack.currentIndex() == 1
    w.stage.change_mode("split")
    assert all(p.isVisible() for p in w.stage.panes)


def test_manual_override_history_and_review(window):
    w = window
    w.review.click()
    assert w._selection == 58
    choose(w.classify, "h3")
    wait_result(w)
    assert w.result.review_count == 0
    assert w.result.blocks[58].role == "h3" and w.inspector.current == "h3"
    w.keep.click()
    wait_result(w)
    assert w.result.blocks[58].role == "other"
    w.undo.click()
    wait_result(w)
    assert w.result.blocks[58].role == "h3"
    w.redo.click()
    wait_result(w)
    assert w.stage.fresh
    w.nav.keep_requested.emit([8, 16, 19], True)
    wait_result(w)
    assert all(w.result.blocks[i].skipped and not w.result.blocks[i].modified for i in [8, 16, 19])
    w.nav.classify_requested.emit([8, 16, 19], "abstract")
    wait_result(w)
    assert all(w.result.blocks[i].role == "abstract" for i in [8, 16, 19])


def test_inspector_transaction(window):
    w = window
    i = w.inspector
    choose(i.schemes, ENGINEERING)
    wait_result(w)
    assert w.state.profile.name == ENGINEERING and w.stage.fresh
    assert w.stage.views[1].path == ASSETS / "engineering.pdf"
    choose(i.roles, "h6")
    choose(i.style_widgets["bold"], "off")
    choose(i.size, 10.5)
    i.align.buttons["center"].click()
    i.style_widgets["before"].setValue(14.5)
    choose(i.style_widgets["before_unit"], "line")
    choose(i.line_mode, "exact")
    i.line_size.setValue(18)
    wait_result(w)
    r = w.state.profile.rules["h6"]
    assert (r.size, r.bold, r.align, r.before, r.before_unit, r.line_mode, r.line) == (
        10.5,
        "off",
        "center",
        14.5,
        "line",
        "exact",
        18,
    )
    i.apply.click()
    wait_result(w)
    assert not w.result.blocks[28].modified
    i.apply.click()
    i.tabs.buttons["object"].click()
    i.opts["three_line"].click()
    i.tabs.buttons["layout"].click()
    assert i.opts["margins"].isChecked()
    i.opts["left"].setValue(2.74)
    wait_result(w)
    assert "三线表" in w.result.blocks[31].modified and w.result.stats["margins"] == 1
    w._profile_action("reset_rule")
    wait_result(w)
    assert w.state.profile.rules["h6"] == w.cfg.profiles[ENGINEERING].rules["h6"]
    choose(i.schemes, DEFAULT)
    wait_result(w)
    assert w.stage.fresh and not w.stage.stale


def test_search_switch_and_export(window, tmp_path, legacy_docs):
    w = window
    old = w.source.original
    before = digest(old)
    w.nav.search.setText("缺测标记")
    QTest.qWait(180)
    assert w.nav.model.rows == [28]
    w.nav.search.returnPressed.emit()
    assert w._selection == 28
    w.nav.facts["formula"].click()
    assert 6 in w.nav.model.rows and 7 in w.nav.model.rows
    w.changes.click()
    assert w.stage.details.filters.currentData() == "changes"
    for k, suffix in [("word", ".docx"), ("pdf", ".pdf"), ("report", ".html"), ("before", "-original.docx")]:
        target = tmp_path / ("file" + suffix)
        w.export_file(k, target)
        until(lambda: not w._exporting)
        assert target.stat().st_size > 1000
    assert (tmp_path / "file.docx").read_bytes() == w.result.path.read_bytes()
    assert (tmp_path / "file.pdf").read_bytes() == (ASSETS / "typeset.pdf").read_bytes()
    assert (tmp_path / "file-original.docx").read_bytes() == old.read_bytes()
    assert "未识别" in (tmp_path / "file.html").read_text(encoding="utf8") or "待核对" in (
        tmp_path / "file.html"
    ).read_text(encoding="utf8")
    w.export_file("word", old)
    assert digest(old) == before
    new = legacy_docs / "功能测试.docx"
    w.open_path(new)
    until(lambda: w.source.original == new)
    assert not w.stage.fresh and w.stage.stack.currentIndex() == 1 and w.result.stats["tables"] == 4
    assert not w.source.demo and w.cfg.recent == [str(new)]
    assert not w.stage.views[0].doc
    assert w.source.snapshot.read_bytes() == new.read_bytes()
    w._clear_recent()
    assert not w.cfg.recent


def test_sizing_review_and_controls(window):
    w = window
    for width, height in [(1536, 784), (1120, 630), (850, 570), (800, 546)]:
        w.resize(width, height)
        QTest.qWait(100)
        w._choose(58, "details")
        assert w.stage.width() >= 413 and w.keep.isVisible()
        i = w.inspector
        if i.isVisible():
            for obj in (i.size, i.style_widgets["bold"], i.line_mode):
                assert obj.geometry().right() < obj.parent().width() + 1
                assert obj.width() >= 60
        assert w.export.geometry().right() < w.width()
        assert w.stage.segment.width() >= 170
    d = BlockDialog(w, w.result.blocks[58], w.state)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    QTest.qWait(80)
    assert d.choices.width() > 110 and d.choices.currentData() == "body"
    d.close()
    w.focus_view()
    assert not w.nav.isVisible() and not w.inspector.isVisible()
    w.focus_view()
    assert w.inspector.isVisible()


def test_preferences_and_template_roundtrip(window, tmp_path, monkeypatch):
    w = window
    p = tmp_path / "my.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(p), ""))
    w._profile_action("export")
    assert p.exists()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(p), ""))
    w._profile_action("import")
    wait_result(w)
    assert w.state.profile.name == "科研论文 (2)"
    cfg = Settings(tmp_path / "state")
    assert cfg.profiles[w.state.profile.name] == w.state.profile
    assert "旧版 · 本科毕设论文" in cfg.profiles
    assert cfg.recent == []


def test_older_job_never_replaces_current(window):
    w = window
    for i in range(8):
        w._edit("body", "line", 1.0 + i / 10)
        w._process()
    wait_result(w)
    assert w.result.blocks[8].target["line"] == 1.7
    assert w.export.isEnabled()


def test_collapse_outline_and_reveal(window):
    w = window
    n = w.nav
    assert 14 in n.delegate.parents
    count = len(n.model.rows)
    n._fold(14)
    assert 14 in n.model.rows and 28 not in n.model.rows and len(n.model.rows) < count
    n._to_depth(1)
    assert 5 not in n.model.rows and 14 in n.model.rows
    w._choose(28, "page")
    assert 28 in n.model.rows and len(n.model.rows) == count
    assert w.inspector.current == "h6"


def test_local_edits_and_resume_only_on_identical_input(window, tmp_path):
    w = window
    source = tmp_path / "演示文稿.docx"
    source.write_bytes((ASSETS / "demo.docx").read_bytes())
    w.open_path(source)
    until(lambda: w.source.original == source and not w._opening)
    w.nav.view.setCurrentIndex(w.nav.model.index(w.nav.model.lookup[5]))
    i = w.inspector
    i.scope.buttons["one"].click()
    i.size.setEditText("23.5")
    i._read_size()
    choose(i.line_mode, "exact")
    i.line_size.setValue(28)
    choose(i.color, "000000")
    choose(i.style_widgets["italic"], "on")
    wait_result(w)
    assert w.result.blocks[5].local and w.result.blocks[5].target["size"] == 23.5
    assert w.result.blocks[5].target["color"] == "000000"
    assert w.result.blocks[11].target["size"] == 14
    assert w.result.blocks[11].target["line_mode"] == "auto"
    assert w.state.profile.rules["h2"].size == 14
    w._classify([58], "h3")
    w._keep([8], True)
    wait_result(w)
    w._save_draft()
    persisted = Settings(w.cfg.folder)
    state = persisted.recall(w.source)
    assert state and state.key() == w.state.key()
    assert "星地链路几何关系" not in w.cfg.path.read_text(encoding="utf8")
    from dataclasses import replace

    assert persisted.recall(replace(w.source, fingerprint="a" * 64)) is None
    w._reset_document()
    wait_result(w)
    assert w.state.local == {} and w.state.kept == set() and w.state.overrides == {}
    w.undo.click()
    wait_result(w)
    assert w.state.key() == state.key()
    w._clear_recent()
    assert not w.cfg.drafts


def test_zero_progress_reject_bad_input_retains_preview(window, tmp_path):
    w = window
    src = w.source
    b = tmp_path / "not-docx.docx"
    b.write_text("not a zip")
    w.open_path(b)
    until(lambda: not w._opening)
    assert w.test_errors.pop()[0] == "打开文档失败"
    assert w.source == src and w.result and w.stage.fresh


def test_pdf_handle_released_before_cleanup(window, tmp_path):
    w = window
    f = tmp_path / "即时清理测试.pdf"
    f.write_bytes((ASSETS / "original.pdf").read_bytes())
    view = w.stage.views[0]
    view.load(f, w.result.blocks)
    view.grab()
    assert view.doc is not None and view.num_pages > 0
    view.clear()
    # 不执行 processEvents，模拟 Windows 在最后一个窗口关闭时立即清理。
    f.unlink()
    assert not f.exists() and view.doc is None and not view.cache


def test_content_sync_and_page_mode(window):
    w = window
    stage = w.stage
    assert stage.content_sync
    stage._set_link(False)
    stage.go(1)
    assert [v.position()[0] for v in stage.views] == [1, 1]
    stage._set_link(None)
    stage.go(0)
    assert [v.position()[0] for v in stage.views] == [1, 0]
    stage._set_link(True)
    assert [v.position()[0] for v in stage.views] == [0, 0]
    stage.change_mode("details")
    w._choose(28, "nav")
    stage.change_mode("split")
    assert [v.position()[0] for v in stage.views] == [1, 1]


def test_content_mapping_uses_paragraphs_over_page_number():
    from types import SimpleNamespace
    from studio.linking import linked_position
    from PyQt6.QtCore import QRectF

    para = SimpleNamespace(table=-1, heading=True, text="标题")
    rect = QRectF(80, 170, 200, 22)
    left = SimpleNamespace(
        num_pages=21, mode="fit", heights=[800] * 21, anchor=SimpleNamespace(blocks=[para], pages={10: {0: rect}})
    )
    right = SimpleNamespace(
        num_pages=18, mode="fit", heights=[800] * 18, anchor=SimpleNamespace(locations={0: (6, rect)})
    )
    assert linked_position(left, right, 10, 0) == (6, 0.0)
    assert linked_position(left, right, 20, 0) == (17, 0.0)
    assert linked_position(left, right, 0, 0) == (0, 0.0)
    assert linked_position(left, right, 16, 0) == (14, 0.0)


def test_waiting_pdf_export_is_keyed_and_cancellable(window, tmp_path, monkeypatch):
    w = window
    called = []
    monkeypatch.setattr(w, "manual_proof", lambda: called.append(True))
    path = tmp_path / "pending.pdf"
    w.stage.invalidate()
    w.export_file("pdf", path)
    assert called and not path.exists() and w._pdf_request
    w._edit("body", "size", 15)
    wait_result(w)
    assert not w._pdf_request and not path.exists() and w.stage.stale
    w._step(True)
    wait_result(w)
    w.stage.invalidate()
    w.export_file("pdf", path)
    w.cancel_proof()
    assert w._pdf_request is None and not path.exists()
    w.export_file("pdf", path)
    w._show_proof(ASSETS / "original.pdf", ASSETS / "typeset.pdf", "Word", True)
    until(lambda: path.exists() and not w._exporting)
    assert digest(path) == digest(ASSETS / "typeset.pdf") and not w.stage.stale


def test_changed_original_refuses_stale_export(window, tmp_path):
    w = window
    f = tmp_path / "论文.docx"
    f.write_bytes((ASSETS / "demo.docx").read_bytes())
    w.open_path(f)
    until(lambda: w.source.original == f)
    modified = f.read_bytes() + b"modified"
    f.write_bytes(modified)
    w.export_file("word", tmp_path / "wrong.docx")
    until(lambda: not w._exporting)
    assert "已被其他程序修改" in w.test_errors.pop()[1]
    assert not (tmp_path / "wrong.docx").exists() and f.read_bytes() == modified


def test_reference_selection_end_to_end(window, monkeypatch):
    from studio.sampling import SampleDialog

    w = window
    actions = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(ASSETS / "demo.docx"), ""))

    def choose_profile(dialog):
        dialog._filter("none")
        actions.append(not dialog.apply.isEnabled())
        dialog._filter("headings")
        actions.append((dialog.checks["h6"].isChecked(), dialog.checks["body"].isChecked()))
        dialog.margins.setChecked(True)
        dialog.name.setText("论文提取 · 标题")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SampleDialog, "exec", choose_profile)
    w.inspector.import_button.click()
    until(lambda: w.inspector.import_button.isEnabled() and not w.tasks)
    wait_result(w)
    assert actions == [True, (True, False)]
    assert w.state.profile.name == "论文提取 · 标题"
    assert w.state.profile.settings.margins and w.state.profile.settings.top == 2.35
    assert w.state.profile.rules["h6"].cn == "楷体"
    assert w.state.profile.rules["h4"].italic == "on"
    assert not w.state.profile.rules["body"].enabled
    assert not w.result.blocks[6].modified and w.result.blocks[28].modified
    assert w.state.profile.name in Settings(w.cfg.folder).profiles
    w.undo.click()
    wait_result(w)
    assert w.stage.fresh


def test_review_step_shortcut(window):
    w = window
    w.result.blocks[5].review = "模拟人工核对"
    w.result.stats["review"] += 1
    w._review()
    assert w._selection == 5
    w._review()
    assert w._selection == 58
    w._review_step(-1)
    assert w._selection == 5
    w._review_step(-1)
    assert w._selection == 58


def test_tour_clicks_keyboard_narrow_restore(window):
    w = window
    old = w.state.key()
    rolls = w.stage.segment.value()
    assert w.stage.intro.isVisible()
    w.stage.start_intro.click()
    t = w.tour
    assert t.isVisible() and t.step == 0 and not w.acceptDrops()
    QTest.keyClick(t.forward, Qt.Key.Key_Right)
    assert t.step == 1
    w.resize(800, 546)
    QTest.qWait(210)
    for i in range(7):
        t.go(i)
        t.reposition()
        assert t.rect().contains(t.card.geometry())
        assert not t.focus_rect.intersects(t.card.geometry().toRectF())
    t.forward.click()
    assert not t.isVisible() and w.acceptDrops()
    assert not Settings(w.cfg.folder).show_intro
    assert not w.stage.intro.isVisible()
    assert w.state.key() == old and w.stage.segment.value() == rolls and not w.history.undo
    w.help.click()
    QTest.keyClick(w.tour.forward, Qt.Key.Key_Escape)
    assert not w.tour.isVisible()


def test_library_preview_apply_and_undo(window, monkeypatch):
    from studio.library import ProfileLibrary

    w = window

    def select(d):
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        d.filter("my")
        assert not d.apply.isEnabled()
        d.filter("old")
        assert d.names.count() >= 4
        d.filter("builtin")
        d.names.setCurrentRow(1)
        assert d.title.text() == ENGINEERING and w.state.profile.name == DEFAULT
        assert "3.175" in d.page.text()
        d.apply.click()
        return d.result()

    monkeypatch.setattr(ProfileLibrary, "exec", select)
    w.inspector.library.click()
    wait_result(w)
    assert w.state.profile.name == ENGINEERING and w.stage.fresh
    assert w.stage.revision.ids and w.stage.revision.page_change
    assert w.stage.views[1].path.name == "engineering.pdf"
    w.undo.click()
    wait_result(w)
    assert w.state.profile.name == DEFAULT and w.cfg.last == DEFAULT and w.stage.fresh


def test_recent_change_on_local_and_global_edits(window):
    w = window
    w._edit("body", "line", 1.75)
    wait_result(w)
    targets = tuple(b.id for b in w.result.blocks if b.role == "body" and b.target)
    assert w.stage.revision.ids == targets
    assert "1.5 倍 → 1.75 倍" in w.stage.recent_label.full_text
    w.stage.recent_next.click()
    assert w._selection == targets[0]
    w.stage.recent_prev.click()
    assert w._selection == targets[-1]
    w.stage.recent_detail.click()
    assert w.stage.details.filters.currentData() == "recent"
    assert tuple(w.stage.details.model.rows) == targets
    w.inspector.scope.buttons["one"].click()
    w.inspector.line_size.setValue(1.25)
    wait_result(w)
    assert w.stage.revision.ids == (targets[-1],)
    assert w.stage.details.model.rows == [targets[-1]]
    assert w.result.stats["changed"] > 1
    w.undo.click()
    wait_result(w)
    assert "1.25 倍 → 1.75 倍" in w.stage.recent_label.full_text


def test_motion_and_black_undo(window, app):
    w = window
    w._motion_changed(True)
    assert Settings(w.cfg.folder).reduce_motion
    w._choose(28)
    assert w.stage._pulse.state() == w.stage._pulse.State.Stopped and not w.stage.views[1].strength
    choose(w.inspector.color, "203557")
    wait_result(w)
    assert w.result.blocks[28].target["color"] == "203557"
    w.inspector.black_all.click()
    wait_result(w)
    assert w.result.blocks[28].target["color"] == "000000"
    assert w.state.profile.settings.black_lists
    w.undo.click()
    wait_result(w)
    assert w.result.blocks[28].target["color"] == "203557"
    w._motion_changed(False)
    if not app.property("systemReduceMotion"):
        w._choose(19)
        assert w.stage.views[1].strength > 0 and 19 in w.stage.views[1].flashes
        until(lambda: not w.stage.views[1].strength)
        assert not w.stage.views[1].flashes


def test_sampling_excludes_filename_and_preserves_choice(window, tmp_path, monkeypatch):
    from studio.sampling import SampleDialog

    name = "file-not-to-be-saved-1621"
    sample = tmp_path / (name + ".docx")
    sample.write_bytes((ASSETS / "demo.docx").read_bytes())
    w = window
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(sample), ""))

    def select(d):
        assert name not in d.name.text()
        d.black.setChecked(True)
        d._filter("headings")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SampleDialog, "exec", select)
    w.inspector.import_button.click()
    until(lambda: w.inspector.import_button.isEnabled() and not w.tasks)
    wait_result(w)
    assert w.state.profile.rules["h1"].color == "000000"
    assert w.state.profile.name == "样稿方案"
    saved = w.cfg.path.read_text(encoding="utf8")
    assert name not in saved and str(sample) not in saved and "缺测标记" not in saved
    assert not w.cfg.recent and not w.cfg.drafts


def test_line_mode_change_is_one_undo(window):
    w = window
    i = w.inspector
    choose(i.line_mode, "exact")
    wait_result(w)
    assert w.state.profile.rules["body"].line_mode == "exact" and i.line_size.value() == 18
    assert len(w.history.undo) == 1
    w.undo.click()
    wait_result(w)
    assert i.line_size.value() == 1.5 and i.line_mode.currentData() == "auto"
    assert w.stage.fresh


def test_manual_search_and_return_to_navigation(window):
    from studio.review import GuideDialog

    d = GuideDialog(window)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    assert d.list.count() == 7 and "开始排版" in d.content.toPlainText()
    d.query.setText("公式")
    assert "分式" in d.content.toPlainText()
    d.query.setText("NoResults555")
    assert "没有找到" in d.content.toPlainText()
    d.list.setCurrentRow(6)
    assert not d.query.text() and "Shift + F1" in d.content.toPlainText()
    d.close()
    d.deleteLater()


def test_click_right_side_and_middle_of_short_options(window):
    w = window
    i = w.inspector
    i.tabs.buttons["object"].click()
    for k in ("three_line", "repeat_header", "no_split"):
        opt = i.opts[k]
        off = not opt.isChecked()
        assert opt.isVisible()
        QTest.mouseClick(opt, Qt.MouseButton.LeftButton)
        assert opt.isChecked() == off and getattr(w.state.profile.settings, k) == off
    wait_result(w)
    assert "三线表" in w.result.blocks[31].modified
    box = i.opts["three_line"]
    point = box.rect().center()
    point.setX(box.width() - 6)
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=point)
    wait_result(w)
    assert "三线表" not in w.result.blocks[31].modified


def test_category_filters_and_detail_header_do_not_overlap(window):
    w = window
    w.stage.change_mode("details")
    d = w.stage.details
    for width in (1430, 1000, 800):
        w.resize(width, 600)
        QTest.qWait(70)
        choose(d.category, "math")
        assert all(w.result.blocks[i].contains_formula for i in d.model.rows)
        assert len(d.model.rows) < w.result.stats["formulas"]
        assert "7 个公式" in d.count.text()
        assert d.filters.geometry().right() < d.category.geometry().left()
        assert d.category.geometry().right() < d.hint.geometry().left()
        assert d.count.geometry().right() <= d.width()
        choose(d.category, "structure")
        assert len(d.model.rows) == 2
        choose(d.category, "heading")
        choose(d.filters, "changes")
        assert d.model.rows and all(
            w.result.blocks[i].heading and w.result.blocks[i].modified for i in d.model.rows
        )
        w.stage.show_changes("changes")
        assert d.category.currentData() == "all"
        choose(d.filters, "all")
    w.stage.reset()
    assert d.category.currentData() == "all" and d.filters.currentData() == "all"


def test_pages_confirm_keyboard_reopen_and_invalidate(window, app):
    w = window
    app.setActiveWindow(w)
    stage = w.stage
    QTest.keyClick(w, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    QTest.qWait(60)
    browser = w.nav.browser
    after = stage.views[1]
    assert browser.isVisible() and browser.can_review
    assert len(browser.model.items) == after.num_pages == 3
    stage.go(0)
    QTest.keyClick(w, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert browser.confirmed == {0} and after.current_page() == 1
    stage.change_mode("details")
    assert not browser.can_review and not browser.check.isVisible()
    item = browser.model.index(1)
    QTest.mouseClick(
        browser.view.viewport(), Qt.MouseButton.LeftButton, pos=browser.view.visualRect(item).center()
    )
    assert stage.stack.currentIndex() == 0 and after.current_page() == 1
    browser.filter.choose("pending")
    assert len(browser.model.items) == 2
    browser.check.click()
    assert after.current_page() == 2
    browser.check.click()
    assert browser.confirmed == {0, 1, 2} and not browser.model.items
    browser.filter.choose("all")
    browser.check.click()
    assert w._reviewed_pages() == (1, 2)
    w._scheme(ENGINEERING)
    wait_result(w)
    until(lambda: stage.fresh and browser.can_review)
    assert after.num_pages == 4
    assert browser.confirmed == set()
    assert not w._reviewed_pages()
    stage.change_mode("before")
    assert not browser.can_review and not browser.check_panel.isVisible()
    stage.change_mode("split")
    assert browser.can_review and browser.paper == after


def test_mixed_page_size_fit_and_slider(window, tmp_path):
    from PyQt6.QtGui import QPdfWriter, QPageLayout, QPainter

    doc = tmp_path / "mixed.pdf"
    pdf = QPdfWriter(str(doc))
    p = QPainter(pdf)
    p.drawText(100, 300, "P1")
    pdf.setPageOrientation(QPageLayout.Orientation.Landscape)
    assert pdf.newPage()
    p.drawText(100, 300, "L2")
    pdf.setPageOrientation(QPageLayout.Orientation.Portrait)
    assert pdf.newPage()
    p.drawText(100, 300, "P3")
    p.end()
    del pdf
    w = window
    stage = w.stage
    stage.show_proof(doc, doc)
    stage.change_mode("after")
    stage.set_zoom("fit")
    w._pages()
    browser = w.nav.browser
    until(lambda: not stage.views[1].index_timer.isActive())
    browser.filter.choose("wide")
    assert [x.number for x in browser.model.items] == [1]
    view = stage.views[1]
    for n in [0, 1, 2, 1, 0]:
        stage.go(n)
        assert view.current_page() == n and stage.page.value() == n + 1
        rect = view._rect(n)
        assert rect.width() <= view.viewport().width() and rect.height() <= view.viewport().height()
        assert (rect.width() > rect.height()) == (n == 1)
    stage.focus_page()
    QTest.keyClicks(stage.page.lineEdit(), "2")
    QTest.keyClick(stage.page.lineEdit(), Qt.Key.Key_Return)
    assert view.current_page() == 1 and browser.active == 1
    assert "横向" in stage.page_nums[1].text()


def test_only_unique_plain_paragraph_endings_can_be_tightened():
    from studio.analysis import Block
    from studio.anchors import AnchorMap

    text = "这一段是用于测试末行匹配的普通文字，最后一行只能出现单个汉字和句号。"
    lines = text[:-2] + "\n" + text[-2:]

    def make(i=0, **kwargs):
        return Block(i, "paragraph", text, "body", target={"size": 12}, **kwargs)

    a = AnchorMap([make()])
    a._review_last_lines(2, lines, {0: None})
    assert a.short_lines == {0: 2}
    a = AnchorMap([make(), make(1)])
    a._review_last_lines(2, lines, {0: None, 1: None})
    assert not a.short_lines
    for key in ("locked", "numbered", "formula", "figures", "fixed_tracking", "skipped"):
        a = AnchorMap([make(**{key: True})])
        a._review_last_lines(2, lines, {0: None})
        assert not a.short_lines


def test_proof_marks_and_report_stay_separate(window, tmp_path):
    w = window
    w._pages()
    w.nav.browser.confirm()
    w.export_file("report", tmp_path / "review.html")
    until(lambda: not w._exporting)
    text = (tmp_path / "review.html").read_text(encoding="utf8")
    assert "1 / 3 页" in text and 'data-page="1"' in text
    assert "已确认该页" in text and 'id="cat"' in text
    assert "Content-Security-Policy" in text and "http://" not in text
    w.stage.invalidate()
    assert not w._reviewed_pages() and not w._report_locations()


def test_status_clock_and_staying_in_details(window):
    w = window
    s = w.stage
    s.change_mode("details")
    s.status("正在准备", "loading")
    assert not s.show_when_ready.isChecked() and s.proof_tick.isActive() and s.show_when_ready.isVisible()
    s.change_mode("split")
    s.change_mode("details")
    toggle = s.show_when_ready
    QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
    s.status("正在分页", "loading")
    assert toggle.isChecked()
    until(lambda: "秒" in s.doc_state.full_text, 2000)
    assert "正在分页" in s.doc_state.full_text
    QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
    before, after = (v.path for v in s.views)
    s.show_proof(before, after, switch=toggle.isChecked())
    assert s.stack.currentIndex() == 1 and not s.proof_tick.isActive() and not toggle.isVisible()
    s.status("重试", "loading")
    assert s.proof_tick.isActive()
    s.reset()
    assert not s.proof_tick.isActive() and toggle.isChecked() and not toggle.isVisible()


def test_audit_resume_pending_pages(window):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QPushButton, QProgressBar
    from studio.review import AuditDialog

    w = window
    w._pages()
    w.stage.go(0)
    browser = w.nav.browser
    browser.check.click()
    w.stage.go(0)
    w.stage.change_mode("before")
    w.nav.segment.buttons["outline"].click()
    record = []

    def confirm():
        for dialog in QApplication.topLevelWidgets():
            if isinstance(dialog, AuditDialog) and dialog.isVisible():
                bar = dialog.findChild(QProgressBar)
                record.append((bar.value(), bar.maximum()))
                next(b for b in dialog.findChildren(QPushButton) if b.text() == "继续逐页确认").click()
                return
        QTimer.singleShot(50, confirm)

    QTimer.singleShot(100, confirm)
    w.audit.click()
    assert record == [(1, 3)] and w.stage.layout_mode == "after"
    assert browser.isVisible() and browser.filter.currentData() == "pending"
    assert browser.active == 1 and browser.model.lookup == {1: 0, 2: 1}
    browser.filter.choose("all")
    w.stage.go(0)
    browser.filter.choose("pending")
    assert browser.active == 0
    browser.filter.activated.emit(browser.filter.currentIndex())
    assert browser.active == 1


def test_equation_crop_includes_left_and_right_and_ignores_other_lines(window, tmp_path):
    from PyQt6.QtGui import QPdfWriter, QPainter, QColor
    from studio.fragments import equation_crop

    doc = tmp_path / "equation.pdf"
    writer = QPdfWriter(str(doc))
    writer.setResolution(72)
    painter = QPainter(writer)
    # 以可控的实心块标出公式、它的编号、以及上下两段正文。
    for x, y, w, h in ((80, 60, 380, 10), (162, 90, 174, 20), (430, 94, 21, 11), (80, 140, 380, 10)):
        painter.fillRect(x, y, w, h, QColor("black"))
    painter.end()
    offset = writer.pageLayout().paintRectPixels(72).top()
    del writer
    s = window.stage
    s.show_proof(doc, doc)
    view = s.views[1]
    image = equation_crop(view.doc, 0, 100 + offset)
    assert image is not None and not image.isNull()
    assert 13 < image.width() / image.height() < 15
    assert equation_crop(view.doc, 0, 480) is None
    assert equation_crop(view.doc, 0, -12) is None


def test_wrapped_table_header_keeps_coordinate_offsets():
    from studio.anchors import AnchorMap
    from studio.analysis import Block

    cells = ["站号", "漂移 / (μs/s)", "绝对偏差"]
    table = Block(0, "table", "测试表", "table")
    doc = AnchorMap([table] + [Block(i + 1, "paragraph", s, "cell", table=0, row=0) for i, s in enumerate(cells)])
    rows = ["站号 漂移 /\r\n", "(μs/s)\r\n", "绝对偏差\r\n", "下一段"]
    assert doc._joined_row(rows, 0) == 2
    assert doc._joined_row(rows[:-2], 0) == 0
    assert doc._joined_row(rows, 1) == 1
    assert doc._joined_row(["站号 漂移 /\r\n", "(ms)", "绝对偏差"], 0) == 0


def test_compare_gallery_hotkeys_outline_follow_and_trust(window, app):
    w = window
    app.setActiveWindow(w)
    stage = w.stage
    d = stage.details
    QTest.keyClick(w, Qt.Key.Key_5, Qt.KeyboardModifier.ControlModifier)
    until(lambda: stage.stack.currentIndex() == 1 and d.category.currentData() == "gallery")
    assert len(d.model.rows) >= 2
    assert all(w.result.blocks[i].role in ("picture", "table") for i in d.model.rows)
    assert "节选" in d.hint.full_text
    assert d.view.sizeHintForRow(0) > 200
    d.view.scrollToBottom()
    QTest.qWait(180)
    reading = d.reading()
    assert w.nav.delegate.reading == max(
        (b.id for b in w.result.blocks if b.heading and b.id <= reading), default=-1
    )
    assert w._selection == -1
    index = d.model.index(0)
    d.view.scrollTo(index)
    QTest.qWait(40)
    pos = d.view.visualRect(index).center()
    QTest.mouseClick(d.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseDClick(d.view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    until(lambda: stage.stack.currentIndex() == 0)
    assert w._selection == d.model.rows[0]
    QTest.keyClick(w, Qt.Key.Key_4, Qt.KeyboardModifier.ControlModifier)
    until(lambda: d.category.currentData() == "math" and stage.stack.currentIndex() == 1)
    assert w._selection == -1
    assert d.view.sizeHintForRow(0) < 200 and "公式" in d.hint.full_text
    stage.invalidate()
    assert "刷新" in d.hint.full_text


def test_clipped_table_sample_near_foot_is_bounded_and_complete(window, tmp_path):
    from PyQt6.QtGui import QPdfWriter, QPainter, QColor, QPageLayout
    from PyQt6.QtCore import QRectF
    from studio.fragments import object_crop, _gray

    pdf = tmp_path / "lines.pdf"
    writer = QPdfWriter(str(pdf))
    writer.setResolution(72)
    layout = writer.pageLayout()
    layout.setMode(QPageLayout.Mode.FullPageMode)
    writer.setPageLayout(layout)
    p = QPainter(writer)
    for y in (700, 717, 734, 751):
        p.fillRect(55, y, 460, 1, QColor("black"))
        p.fillRect(60, y + 4, 53, 7, QColor("black"))
    p.end()
    del writer
    stage = window.stage
    stage.show_proof(pdf, pdf)
    doc = stage.views[1].doc
    im = object_crop(doc, 0, QRectF(59, 704, 398, 41))
    assert im is not None and im.width() > 600
    data, stride = _gray(im)
    across = [data[i * stride : i * stride + im.width()].count(b"\x01") for i in range(im.height())]
    # 第一条和最后一条横线完整，且没带入下一行数字。
    assert max(across[:6]) > 0.9 * im.width() and max(across[-4:]) > 0.9 * im.width()
    assert object_crop(doc, 0, QRectF(10, 10, 220, 5)) is None
    assert object_crop(doc, 0, QRectF(10, 32, 220, 7), (400, 300)) is None


def test_page_progress_resets_even_when_sidebar_switched(window):
    w = window
    w._pages()
    w.stage.go(0)
    w.nav.browser.confirm()
    assert w._reviewed_pages() == (1,)
    w.nav.segment.buttons["outline"].click()
    assert not w.nav.browser.isVisible()
    w._scheme(ENGINEERING)
    wait_result(w)
    until(lambda: w.stage.fresh)
    assert not w.nav.browser.confirmed
    w.undo.click()
    wait_result(w)
    until(lambda: w.stage.fresh)
    assert not w._reviewed_pages()
    w._pages()
    assert not w.nav.browser.confirmed
