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
    # 各测试共用 QApplication。释放上一个窗口，切换主题时只处理仍在使用的控件。
    w.deleteLater()
    QTest.qWait(15)
    assert not errors


def approve_intake(w):
    until(lambda: w.intake is not None)
    page = w.intake
    if page.source is not w.source:
        assert not list(page.source.folder.glob("typeset-*.docx"))
    for _ in range(len(page.book.pending)):
        assert not page.continue_btn.isEnabled()
        page.keep.click()
    assert not page.book.pending and page.continue_btn.isEnabled()
    page.continue_btn.click()
    until(lambda: w.intake is None and not w._opening)


def wait_result(w):
    until(lambda: w.result_key == w.state.key() and not w._processing and not w.calc_timer.isActive())


def choose(combo, key):
    from studio.measures import MeasureBox

    idx = combo.findData(key)
    assert idx >= 0
    if isinstance(combo, MeasureBox):
        combo.setValue(key)
        return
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
    approve_intake(w)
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
    approve_intake(w)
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
    approve_intake(w)
    wait_result(w)
    assert w.state.local == {} and w.state.kept == {58} and w.state.overrides == {}
    w.undo.click()
    wait_result(w)
    assert w.state.key() == state.key()
    w._clear_recent()
    assert not w.cfg.recent and not w.cfg.drafts
    # 清空记录不影响当前操作。延迟保存和退出也不能重新写入这份文稿。
    assert w.state.key() == state.key()
    w._save_draft()
    w.close()
    persisted = Settings(w.cfg.folder)
    assert not persisted.recent and not persisted.drafts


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
        num_pages=21,
        mode="fit",
        heights=[800] * 21,
        anchor=SimpleNamespace(blocks=[para], pages={10: {0: rect}}),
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
    approve_intake(w)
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
    from studio.coach import STEPS

    for i in range(len(STEPS)):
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
    assert d.list.count() == 8 and "开始排版" in d.content.toPlainText()
    d.query.setText("公式")
    assert "分式" in d.content.toPlainText()
    for term in ("表2-1", "自动安装", "单个段落的风格", "手打引用", "聚焦校对", "工作台外观"):
        d.query.setText(term)
        assert term in d.content.toPlainText()
    d.query.setText("NoResults555")
    assert "没有找到" in d.content.toPlainText()
    d.list.setCurrentRow(d.list.count() - 1)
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
    doc = AnchorMap(
        [table] + [Block(i + 1, "paragraph", s, "cell", table=0, row=0) for i, s in enumerate(cells)]
    )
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


def test_gate_app_shortcuts_context_and_revisit(window, app, tmp_path):
    from scripts.make_mixed_report import make_mixed_report

    path = tmp_path / "normal.docx"
    make_mixed_report(path)
    fingerprint = digest(path)
    w = window
    prior = w.source
    w.open_path(path)
    until(lambda: w.intake)
    p = w.intake
    app.setActiveWindow(w)
    p.view.setFocus()
    QTest.qWait(50)
    assert w._opening and w.source is prior and not p.continue_btn.isEnabled()
    assert p.focus_code == "7:0" and p.purpose.isVisible() and p.preview.isVisible()
    assert p.role.currentData() == "math" and "【此处】" in p.excerpt.text()
    assert len(p.book.pending) == 6 and not list(p.source.folder.glob("typeset-*"))
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(p.view, Qt.Key.Key_Return, ctrl)
    QTest.keyClick(p.view, Qt.Key.Key_F5)
    w._authorize()
    assert not w._active_proof and w.source is prior and not list(p.source.folder.glob("typeset-*"))
    QTest.keyClick(p.view, Qt.Key.Key_Return)
    until(lambda: len(p.book.pending) == 5)
    QTest.keyClick(p.view, Qt.Key.Key_Z, ctrl)
    until(lambda: len(p.book.pending) == 6)
    QTest.keyClick(p.view, Qt.Key.Key_Y, ctrl)
    until(lambda: len(p.book.pending) == 5)
    p.apply.click()
    assert p.focus_code == "18:0"
    p.apply.click()
    assert p.focus_code == "21"
    idx = p.model.index(1)
    QTest.mouseClick(p.view.viewport(), Qt.MouseButton.LeftButton, ctrl, p.view.visualRect(idx).center())
    assert len(p.selection()) == 2
    p.role.choose("list")
    p.apply.click()
    assert p.book.pending == {"24:0"} and p.preview.isVisible()
    p.purpose.buttons["picture"].click()
    assert p.role.currentData() == "picture"
    p.apply.click()
    assert not p.book.pending and p.continue_btn.isEnabled()
    p.filter("symbol")
    assert p.model.rowCount() == 2
    p.view.setCurrentIndex(p.model.index(1))
    assert "【此处】" in p.excerpt.text() and p.focus_code == "5:1"
    p.filter("heads")
    assert p.model.rowCount() == 9
    p.filter("all")
    p.search.setText("SVG")
    assert p.model.rowCount() == 1 and not p._thumb.isNull()
    p.search.setText("###none###")
    assert not p.selection() and not p.decisions.isVisible()
    p.search.clear()
    w.resize(800, 546)
    QTest.qWait(80)
    assert p.quick.isVisible() and not p.side_area.isVisible() and p.width() <= 800
    assert p.continue_btn.mapTo(p, p.continue_btn.rect().bottomRight()).x() < p.width()
    p.view.setFocus()
    QTest.keyClick(p.view, Qt.Key.Key_Return, ctrl)
    until(lambda: w.intake is None and w.source is not prior)
    wait_result(w)
    assert w.result.stats["formulas"] == 3 and w.result.stats["figures"] == 3
    assert w.result.blocks[21].role == "list" and w.result.blocks[22].role == "list"
    assert w.state.media["24:0"] == "picture" and w.result.blocks[24].locked
    original = w.state.key()
    w._decide_blocks([21], "")
    until(lambda: w.intake)
    assert w.intake.book.pending == {"21"}
    w.intake.close_btn.click()
    assert w.state.key() == original
    w.revisit()
    until(lambda: w.intake)
    p = w.intake
    assert not p.book.pending
    p.filter("done")
    assert p.model.rowCount() == 6
    p.reset.click()
    assert p.book.pending and not p.continue_btn.isEnabled()
    p.close_btn.click()
    assert not w.intake and w.state.key() == original and digest(path) == fingerprint


def test_wizard_steps_cancel_profiles_and_accept_before_output(window, tmp_path, monkeypatch):
    from studio.wizard import TemplateWizard
    from copy import deepcopy
    import studio.wizard as maker
    from docx import Document

    w = window
    w.cfg.reduce_motion = True
    src = tmp_path / "wizard-demo.docx"
    d = Document()
    d.add_paragraph("一、系统方案")
    d.add_paragraph("1.1 试验步骤")
    d.add_paragraph("本段用于验证模板的落地效果。")
    d.save(src)
    w.open_path(src)
    until(lambda: w.intake)
    p = w.intake
    choices = deepcopy(w.cfg.profiles)
    monkeypatch.setattr(
        maker.TemplateWizard,
        "exec",
        lambda d: (d.goto(2), d.edit("body", "size", 22), d.reject(), d.result())[-1],
    )
    p.new.click()
    assert w.cfg.profiles == choices and not w.intake.book.state.profile.rules["body"].size == 22

    def complete(d):
        assert isinstance(d, TemplateWizard)
        d.bases[ENGINEERING][0].click()
        d.next.click()
        d.editor.opts["left"].setValue(2.79)
        d.next.click()
        d.editor.size.setCurrentText("13.5")
        d.editor._read_size()
        d.next.click()
        d.pick("h5")
        d.editor.size.setCurrentText("14")
        d.editor._read_size()
        d.copy.click()
        assert d.draft.rules["h6"].size == 14 and d.active == "h6"
        d.next.click()
        d.pick("math")
        d.editor.opts["space_equations"].click()
        choose(d.editor.opts["equation_minimum"], 18)
        assert d.draft.settings.equation_minimum == 18 and "最小行距 18 磅" in d.key_info.text()
        assert d.draft.settings.space_equations
        assert not d.draft.settings.space_image_equations
        d.next.click()
        d.pick("ref")
        d.back.click()
        assert d.active == "math"
        d.next.click()
        d.next.click()
        d.name.setText(ENGINEERING)
        assert not d.next.isEnabled()
        d.name.setText("A/B")
        assert not d.next.isEnabled()
        d.name.setText("项目格式")
        assert d.next.isEnabled()
        d.next.click()
        return d.result()

    monkeypatch.setattr(maker.TemplateWizard, "exec", complete)
    p.new.click()
    assert p.profile.currentText() == "项目格式"
    assert not list(p.source.folder.glob("typeset-*"))
    assert w.cfg.profiles[ENGINEERING] == choices[ENGINEERING]
    assert "项目格式" in Settings(w.cfg.folder).custom
    p.continue_btn.click()
    until(lambda: w.intake is None)
    wait_result(w)
    assert w.state.profile.settings.space_equations and w.state.profile.settings.left == 2.79
    assert w.state.profile.rules["h6"].size == 14
    assert w.result.blocks[-1].target["size"] == 13.5


def test_pdfium_page_selection_equivalent_and_fallback(window, monkeypatch):
    from studio.coordinates import TextCoordinates
    from studio.anchors import AnchorMap

    view = window.stage.views[1]
    qt = view.doc
    batch = TextCoordinates(qt, view.path)
    try:
        assert batch.doc is not None
        positions = AnchorMap(view.anchor.blocks, qt)
        fast = []
        for page in range(view.num_pages):
            positions.index(batch, page)
            fast.append(batch.number == page)
        assert any(fast)
        assert positions.locations == view.anchor.locations
        assert positions.pages == view.anchor.pages
        assert positions.equation_lines == view.anchor.equation_lines
        assert positions.table_samples == view.anchor.table_samples
        import pypdfium2 as pdfium

        monkeypatch.setattr(pdfium.PdfTextPage, "get_text_range", lambda *_: "different")
        assert batch.getAllText(0).text() == qt.getAllText(0).text()
        assert batch.number == -1
        assert (
            batch.getSelectionAtIndex(0, 2, 3).boundingRectangle()
            == qt.getSelectionAtIndex(0, 2, 3).boundingRectangle()
        )
    finally:
        batch.close()
    assert batch.text is None and batch.doc is None
    batch.close()


def test_thumbnails_embedded_pdf_ole_svg_fallback_and_limits(window, tmp_path):
    from scripts.make_mixed_report import make_mixed_report
    from studio.assetview import thumbnail
    from studio.docxio import read_package
    from studio.analysis import analyze
    from dataclasses import replace
    from zipfile import ZipFile
    from PyQt6.QtCore import QSize

    mixed = tmp_path / "mixed.docx"
    make_mixed_report(mixed)
    records = analyze(read_package(mixed)).blocks
    svg = records[16].assets[0]
    pdf = records[24].assets[0]
    assert not thumbnail(mixed, svg).isNull()
    assert not thumbnail(mixed, pdf).isNull()
    images = tmp_path / "pictures.docx"
    with ZipFile(mixed) as source, ZipFile(images, "w") as target:
        target.writestr("word/media/plain.pdf", source.read("word/embeddings/residual.pdf"))
        target.writestr("word/media/invalid.pdf", b"invalid")
        target.writestr(
            "word/media/graphic.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.invalid/dot.png"/></svg>',
        )
        target.writestr("word/media/static.png", source.read(svg.fallback))
        target.writestr("word/embeddings/full.pdf", source.read("word/embeddings/residual.pdf"))
    box = QSize(138, 37)
    pic = replace(pdf, member="word/media/plain.pdf", fallback="", fmt="PDF")
    pix = thumbnail(images, pic, box)
    assert not pix.isNull() and pix.width() <= box.width() and pix.height() <= box.height()
    for member in (
        "word/media/invalid.pdf",
        "word/embeddings/full.pdf",
        "word/media/graphic.svg",
        "word/media/missing.png",
    ):
        assert thumbnail(images, replace(pic, member=member), box).isNull()
    assert not thumbnail(
        images, replace(svg, member="word/media/graphic.svg", fallback="word/media/static.png"), box
    ).isNull()


def test_unchanged_proof_user_refresh_and_clear_history(window, monkeypatch):
    w = window
    w.proof_store.put(w.source.before_key, w.stage.views[0].path, "Word")
    w.proof_store.put(w.result.proof_key, w.stage.views[1].path, "Word")
    w.stage.invalidate()
    assert w._reuse_proof(True)
    assert w.stage.fresh and w.proof_store.hits == 1
    assert w.stage.views[1].path.name.startswith("reuse-")
    w.manual_proof()
    assert w.stage.fresh and not w._active_proof
    w._clear_proofs()
    assert not w.proof_store.records and w.stage.fresh
    assert w.stage.views[1].path.exists()
    forced = []
    monkeypatch.setattr(w, "_start_proof", lambda manual: forced.append((manual, w._force_once)))
    w.manual_proof(True)
    assert forced == [(True, True)] and not w.stage.fresh


def test_practice_pagination_and_decisions_are_isolated(window):
    from studio.session import exercise_pdf

    w = window
    previous = w.state.key()
    initial = list(w.cfg.recent)
    w.open_practice()
    until(lambda: w.intake is not None)
    p = w.intake
    assert p.source.exercise and p.source.before_pdf == exercise_pdf(p.source)
    assert p.original.isEnabled() and not w._active_proof
    assert p.profile.currentData() == ENGINEERING and not p.continue_btn.isEnabled()
    p.apply.click()
    p.close_btn.click()
    assert w.state.key() == previous and not w.intake
    w.open_practice()
    until(lambda: w.intake)
    p = w.intake
    assert len(p.book.pending) == 6
    for _ in range(6):
        p.apply.click()
    p.continue_btn.click()
    until(lambda: not w._opening)
    wait_result(w)
    assert w._proof_info() == ("Word", 2, 2)
    assert w.stage.views[1].path == ASSETS / "exercise-after.pdf"
    assert initial == w.cfg.recent and not w.cfg.drafts
    w._edit("h2", "size", 15.5)
    wait_result(w)
    assert w.stage.stale and not w.stage.fresh
    w.undo.click()
    wait_result(w)
    assert w.stage.fresh and w._proof_info() == ("Word", 2, 2)


def test_on_demand_original_does_not_authorize_word_formatting(window, tmp_path, monkeypatch):
    from PyQt6.QtCore import QObject, pyqtSignal
    from shutil import copyfile

    w = window
    input_file = tmp_path / "user.docx"
    copyfile(ASSETS / "exercise.docx", input_file)
    visited = []

    class OriginalWorker(QObject):
        counted = pyqtSignal(int, int)
        finished = pyqtSignal(object, str, str)

        def __init__(self, parent, folder, files):
            super().__init__(parent)
            self.root = folder / "manual"
            self.root.mkdir()
            self.cancelled = False
            self.files = files

        def start(self):
            assert (self.root / "original").exists()
            assert (self.root / "count").exists()
            self.counted.emit(0, 2)

    monkeypatch.setattr("studio.app.ProofProcess", OriginalWorker)
    w.open_path(input_file)
    until(lambda: w.intake)
    p = w.intake
    assert not w.cfg.auto and not w._active_proof
    assert p.original.isEnabled() and p.original.isVisible()
    p.original.click()
    worker = w._active_proof
    assert worker.files == [p.source.snapshot] and not p.original.isEnabled()
    assert p.source.early_pages == 2 and not p.source.before_pdf
    monkeypatch.setattr(p, "open_original", lambda: visited.append(p.source.before_pdf))
    pdf = worker.root / "original.pdf"
    copyfile(ASSETS / "exercise-before.pdf", pdf)
    worker.finished.emit([pdf], "Word", "")
    until(lambda: visited)
    assert visited == [pdf] and p.original.isEnabled()
    assert len(p.book.pending) == 6 and not p.continue_btn.isEnabled()
    assert not list(p.source.folder.glob("typeset-*")) and not w._active_proof
    p.close_btn.click()
    assert not w.intake and w.source.demo


def test_starting_with_bundled_practice_path_opens_review(app, tmp_path):
    cfg = Settings(tmp_path / "state")
    cfg.auto = False
    w = Studio(initial=str(ASSETS / "exercise.docx"), settings=cfg)
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.show()
    try:
        until(lambda: w.intake is not None)
        p = w.intake
        assert p.source.exercise and p.source.before_pdf == ASSETS / "exercise-before.pdf"
        assert not w.result and p.original.isEnabled() and not w._active_proof
    finally:
        w.close()
        until(lambda: not w.tasks and not w.proof_pool.hosts)


def _test_paper_files(tmp_path):
    from PyQt6.QtGui import QPdfWriter, QPainter

    paths = []
    for n in range(2):
        path = tmp_path / f"pages-{n}.pdf"
        writer = QPdfWriter(str(path))
        writer.setResolution(72)
        painter = QPainter(writer)
        for i in range(10):
            if i:
                assert writer.newPage()
            painter.drawText(24, 48, "Reference sample " + str(i + n))
        painter.end()
        del writer
        paths.append(path)
    return paths


def test_full_index_handoff_checks_page_bytes_and_blocks(app, tmp_path):
    from studio.analysis import Block
    from studio.paper import Paper

    path, changed = _test_paper_files(tmp_path)
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(path.read_bytes())
    blocks = [Block(i, "paragraph", "Reference sample " + str(i), "body") for i in range(10)]
    view = Paper()
    try:
        view.pause_index(True)
        view.load(path, blocks)
        assert view.completed_index() is None
        view.pause_index(False)
        until(lambda: not view.index_timer.isActive())
        saved = view.completed_index()
        assert saved and saved[1].locations and not saved[1].prefixes
        assert saved[2:] == (view.widths, view.heights)
        view.clear()
        view.load(copy, blocks, saved)
        assert view.anchor is saved[1] and not view.index_timer.isActive()
        assert view.widths is saved[2] and view.heights is saved[3]
        view.clear()
        view.load(changed, blocks, saved)
        assert view.anchor is not saved[1]
        view.clear()
        view.load(copy, list(blocks), saved)
        assert view.anchor is not saved[1]
        until(lambda: not view.index_timer.isActive())
        view.bind_blocks(blocks)
        assert view.completed_index() is None
    finally:
        view.clear()
        view.deleteLater()


def test_reopen_requires_review_and_only_hands_off_confirmed_index(window, tmp_path):
    from docx import Document

    w = window
    p = tmp_path / "ordinary.docx"
    doc = Document()
    for i in range(10):
        doc.add_paragraph("Reference sample " + str(i))
    doc.add_paragraph("1.1 GHz 参考频率")
    doc.save(p)
    w.open_path(p)
    approve_intake(w)
    before, after = _test_paper_files(tmp_path)
    w.proof_store.put(w.source.before_key, before, "Word")
    w.proof_store.put(w.result.proof_key, after, "Word")
    assert w._reuse_proof(True)
    until(lambda: all(not v.index_timer.isActive() for v in w.stage.views))
    current = w.result
    anchors = [v.anchor for v in w.stage.views]
    w.open_path(p)
    until(lambda: w.intake is not None)
    assert w.result is current
    assert not list(w.intake.source.folder.glob("typeset-*.docx"))
    assert "GHz" in w.intake.book.blocks[-1].reason
    approve_intake(w)
    assert w.stage.fresh
    assert w.result is not current and w.result.path != current.path and w.result.blocks is current.blocks
    assert all(v.anchor is a for v, a in zip(w.stage.views, anchors))
    w.open_path(p)
    until(lambda: w.intake is not None)
    entry = w.intake.book.entries[2]
    assert w.intake.book.decide([entry], "h2")
    approve_intake(w)
    assert w.result.blocks is not current.blocks and w.result.blocks[2].role == "h2"
    assert not w.stage.fresh and not w._active_proof


def test_cold_images_lossless_repeated_restore_and_full_eviction(app, monkeypatch):
    from PyQt6.QtGui import QImage, QColor
    from studio.paper import Paper
    from studio import pagecache

    pytest.importorskip("lz4.block")
    paper = Paper()
    paper.visible_pages = lambda: range(1, 2)
    store = paper.cache
    keys = []
    try:
        for i in range(5):
            im = QImage(517, 451, QImage.Format.Format_ARGB32)
            im.fill(QColor(i, 108, 93, 42))
            im.setPixelColor(51, 22, QColor(51, 78, 91, 30))
            k = (i, 517, 451)
            keys.append(k)
            store.store(k, im)
        original = store[keys[0]].copy()
        size = sum(v.sizeInBytes() for v in store.values())
        until(lambda: not store.timer.isActive())
        assert sum(v.sizeInBytes() for v in store.values()) < size * 0.75
        assert isinstance(store[keys[1]], QImage) and all(isinstance(store[k], QImage) for k in keys[-2:])
        decoded = store.image(keys[0])
        assert decoded == original
        # 移除解码器时回到渲染路径，不能返回其他页或半张图。
        monkeypatch.setattr(pagecache, "_codec", lambda: None)
        assert store.image(keys[2]) is None and keys[2] not in store
        for i in range(12):
            store.store((i, 517, 451), original.copy())
            assert len(store) <= 5
        assert store.timer.isActive()
        paper.clear()
        assert not store and not store.timer.isActive()
    finally:
        paper.clear()
        paper.deleteLater()


@pytest.mark.parametrize("ratio", [1.0, 1.25, 1.5, 1.75, 2.0, 2.5])
def test_paper_edges_match_full_antialiasing(app, ratio):
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QImage, QPainter, QColor
    from studio.sheet import paint_fitted_sheet, paint_sheet, _edges
    from studio.visual import CANVAS

    def render(paint, rect, offset):
        image = QImage(round(430 * ratio), round(520 * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(QColor(CANVAS))
        pen = QPainter(image)
        pen.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        pen.translate(*offset)
        paint(pen, rect)
        pen.end()
        return image

    _edges.cache_clear()
    for rect in (QRectF(75, 13, 281, 493), QRectF(13, 115, 401, 281)):
        for offset in [(0, 0), (0.5, 0.25), (2, 3)]:
            assert render(paint_fitted_sheet, rect, offset) == render(paint_sheet, rect, offset)
    assert _edges.cache_info().currsize <= 2
    if ratio > 2:
        assert not _edges.cache_info().currsize
    else:
        assert _edges.cache_info().currsize


def test_partial_animation_covers_previous_frame_and_margin(window):
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtGui import QRegion, QImage

    class Listener(QObject):
        def __init__(self):
            super().__init__()
            self.changed = QRegion()

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Paint:
                self.changed |= event.region()
            return False

    stage = window.stage
    stage.stop_pulse()
    view = stage.views[1]
    page = view.current_page()
    ids = list(view.anchor.pages[page])
    assert ids
    viewport = view.viewport()
    idx = ids[len(ids) // 2]
    view.current = -1
    view.mark = False
    view.flashes = frozenset((idx,))
    stage._pulse_frame(1.0)
    QTest.qWait(65)
    before = viewport.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    listener = Listener()
    viewport.installEventFilter(listener)
    try:
        stage.stop_pulse()
        until(lambda: not listener.changed.isEmpty())
    finally:
        viewport.removeEventFilter(listener)
    after = viewport.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    assert before != after
    dirty = listener.changed.boundingRect()
    assert dirty.height() < viewport.height() / 2
    # 由实际绘制结果判断，不能遗漏高亮外沿、左侧标记或跨像素的抗锯齿颜色。
    dpr = before.devicePixelRatio()
    x0, y0 = int(dirty.x() * dpr), int(dirty.y() * dpr)
    x1, y1 = round((dirty.right() + 1) * dpr), round((dirty.bottom() + 1) * dpr)
    a = before.constBits().asstring(before.sizeInBytes())
    b = after.constBits().asstring(after.sizeInBytes())
    pitch = before.bytesPerLine()
    for y in range(before.height()):
        lo, hi = y * pitch, (y + 1) * pitch
        if y < y0 or y >= y1:
            assert a[lo:hi] == b[lo:hi]
        else:
            assert a[lo : lo + x0 * 4] == b[lo : lo + x0 * 4]
            assert a[lo + x1 * 4 : hi] == b[lo + x1 * 4 : hi]


def test_style_studio_save_selection_and_apply(window, monkeypatch, tmp_path):
    from studio.styles import StyleStudio

    w = window
    b = next(b for b in w.result.blocks if b.role == "body" and not b.skipped)
    w._choose(b.id)
    original = w.state.key()
    file = tmp_path / "style.json"

    def change(dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()
        assert dialog.scope.currentData() == "one"
        assert not dialog.sample.isHidden()
        dialog.sample.click()
        dialog.name_edit.setText("定时样本")
        dialog.editor._style_set("size", 15.5)
        dialog.write()
        dialog.use.click()
        return dialog.result()

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(file), ""))
    monkeypatch.setattr(StyleStudio, "exec", change)
    w.inspector.styles_button.click()
    wait_result(w)
    assert file.exists() and b.text not in file.read_text("utf8")
    assert Settings(w.cfg.folder).styles["定时样本"][1].size == 15.5
    assert w.result.blocks[b.id].local and w.result.blocks[b.id].target["size"] == 15.5
    assert w.state.profile.rules["body"].size != 15.5
    w._step(True)
    wait_result(w)
    assert w.state.key() == original

    def apply(dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()
        dialog.list.setCurrentRow(1)
        assert dialog.rule.size == 15.5
        choose(dialog.scope, "tabcap")
        dialog.use.click()
        return dialog.result()

    monkeypatch.setattr(StyleStudio, "exec", apply)
    w._styles()
    wait_result(w)
    assert w.state.profile.rules["tabcap"].size == 15.5
    assert w.state.profile.rules["body"].size != 15.5
    w._step(True)
    wait_result(w)
    assert w.state.key() == original


def test_style_multiple_selection_and_single_undo(window):
    from dataclasses import replace

    w = window
    blocks = [b for b in w.result.blocks if b.role == "body" and not b.skipped][:2]
    previous = w.state.key()
    w._apply_style(
        [x.id for x in blocks], "one", replace(w.state.profile.rules["body"], cn="黑体", bold="on")
    )
    wait_result(w)
    assert len(w.state.local) == 2
    assert all(w.result.blocks[b.id].target["cn"] == "黑体" for b in blocks)
    w._step(True)
    wait_result(w)
    assert previous == w.state.key()


def test_math_spacing_toggle_is_one_undo_and_excludes_images(window):
    w = window
    before = w.state.key()
    assert not w.state.profile.settings.space_equations
    w.inspector.opts["space_equations"].click()
    wait_result(w)
    assert w.state.profile.settings.space_equations
    assert not w.state.profile.settings.space_image_equations
    w._step(True)
    wait_result(w)
    assert w.state.key() == before


def test_engineering_equation_profile_and_caption_pane(window):
    from studio.presets import ENGINEERING_MATH

    w = window
    w._scheme(ENGINEERING_MATH)
    wait_result(w)
    assert w.result.stats["math_formatted"]
    i = w.inspector
    i.select("tabcap", user=True)
    assert i.caption_fields["tabcap"].isVisible() and i.caption_fields["figcap"].isHidden()
    assert i.caption_examples["tabcap"].text().startswith("表2-1 ")
    choose(i.opts["tabcap_join"], ".")
    choose(i.opts["tabcap_title_gap"], "wide")
    wait_result(w)
    assert i.caption_examples["tabcap"].text().startswith("表2.1　")
    assert w.state.profile.settings.figcap_title_gap == "one"
    w._step(True)
    wait_result(w)
    assert w.state.profile.settings.tabcap_title_gap == "one"


def test_update_dialog_manual_cancel_and_automatic(window, monkeypatch):
    from studio import installer, releases
    from studio.updates import UpdatePanel

    w = window
    calls = []
    assert w.cfg.update_mode == "manual" and w.updates is None
    controller = w._updater()
    assert not controller.timer.isActive()
    controller.automatic()
    assert not controller.task
    controller.app = w.cfg.folder
    bundle = releases.Asset("test", 32000000, "x" * 64, "https://example.invalid/")
    monkeypatch.setattr(releases, "latest", lambda: releases.Release("9.0.0", "", "重编号", bundle, bundle))
    monkeypatch.setattr(
        installer, "prepare", lambda root, release, progress: calls.append("download") or "ticket"
    )
    monkeypatch.setattr(installer, "discard", lambda app, ticket: calls.append("discard"))
    panel = UpdatePanel(w, controller)
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    panel.show()
    panel.action.click()
    until(lambda: controller.phase == "available")
    assert not calls and panel.action.text() == "下载更新"
    choose(panel.mode, "notify")
    assert Settings(w.cfg.folder).update_mode == "notify"
    controller.automatic()
    assert not controller.task and controller.timer.isActive()
    choose(panel.mode, "install")
    until(lambda: controller.phase == "ready")
    assert calls == ["download"] and not w._closing
    panel.cancel.click()
    until(lambda: controller.phase == "available")
    assert not controller.ticket and calls == ["download", "discard"]
    choose(panel.mode, "manual")
    assert not controller.timer.isActive()

    def unavailable():
        raise releases.UpdateError("暂时无法连接 GitHub")

    monkeypatch.setattr(releases, "latest", unavailable)
    controller.check()
    until(lambda: controller.phase == "failed")
    assert "无法连接" in panel.details.text() and w.result.stats["formulas"]
    monkeypatch.setattr(releases, "latest", lambda: releases.Release("7.1.0", "", ""))
    panel.action.click()
    until(lambda: controller.phase == "latest")
    assert panel.status.text() == "已是最新版本"
    panel.close()
    panel.deleteLater()


def test_confirm_references_undo_redo_search_and_stale_guard(window, tmp_path, monkeypatch):
    from studio.number_dialog import NumberDialog
    from studio.renumber import preview_catalog
    from scripts.make_layout_report import create
    from docx import Document

    w = window
    src = tmp_path / "手打编号.docx"
    create(src, renumber=True)
    original = digest(src)
    w.open_path(src)
    approve_intake(w)
    until(lambda: w.source.original == src)
    wait_result(w)
    checked = {}

    def interact(d):
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.resize(1130, 742)
        d.show()
        QTest.qWait(40)
        checked["opened"] = True
        checked["blocked"] = not d.submit.isEnabled()
        checked["quick"] = all(b.isVisible() for b in d.shortcuts)
        checked["count"] = len(d.plan.pending)
        d.shortcuts[1].click()
        checked["label"] = d.transition.text()
        d.resolve.click()
        checked["accepted"] = d.submit.isEnabled()
        d.back.click()
        checked["undone"] = not d.submit.isEnabled()
        d.resize(800, 548)
        QTest.qWait(40)
        checked["compact"] = not any(b.isVisible() for b in d.shortcuts)
        choose(d.pick, d.current().options[1])
        d.resolve.click()
        d.query.setText("表2-1")
        checked["found"] = len(d.model.rows)
        d.submit.click()
        return d.result()

    monkeypatch.setattr(NumberDialog, "exec", interact)
    w.numbers_btn.click()
    until(lambda: "found" in checked)
    assert checked["opened"] and checked["blocked"] and checked["quick"] and checked["count"] == 1
    assert "表2-1" in checked["label"]
    assert checked["accepted"] and checked["undone"] and checked["compact"] and checked["found"] >= 4
    wait_result(w)
    assert w.result.stats["manual_refs"] == 5 and w.result.stats["word_refs"] == 2
    assert w.result.stats["renumbered"] == 9
    assert len(w.state.numbering["answers"]) == 1
    target = w.result.path
    assert Document(target).paragraphs[15].text.startswith("表2-1中的数据")
    w.undo.click()
    wait_result(w)
    assert not w.state.numbering
    assert Document(w.result.path).paragraphs[15].text.startswith("表1中的数据")
    w.redo.click()
    wait_result(w)
    assert w.state.numbering
    w.nav.search.setText("表2-1中的数据")
    QTest.qWait(200)
    assert len(w.nav.model.rows) == 1
    dest = tmp_path / "result.docx"
    w.export_file("word", dest)
    until(lambda: not w._exporting)
    assert Document(dest).paragraphs[15].text.startswith("表2-1中的数据")
    assert digest(src) == original
    c = preview_catalog(w.source, w.result)
    w.nav.classify_requested.emit([c.targets[0].block], "body")
    wait_result(w)
    assert w.result.stats["numbering_invalid"] and not w.export.isEnabled()
    w.export_file("word", tmp_path / "stale.docx")
    assert not (tmp_path / "stale.docx").exists()
    w._apply_numbering({})
    wait_result(w)
    assert not w.state.numbering and w.export.isEnabled()


def test_theme_trial_preserves_document_pdf_and_compact_header(window, app):
    from studio.appearance import Appearance
    from studio.themes import THEMES, apply_theme, current
    from PyQt6.QtGui import QPalette

    w = window
    initial = (w.result, w.result_key, digest(w.result.path), w.stage.views[1].doc)
    d = Appearance(w)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    assert len(d.cards) == 6
    try:
        for key, t in THEMES.items():
            d.cards[key].click()
            QTest.qWait(35)
            assert t == current()
            assert not w._processing and not w.calc_timer.isActive()
            assert initial == (w.result, w.result_key, digest(w.result.path), w.stage.views[1].doc)
            assert d.status.text().endswith(t.name)
            assert not d.grab().isNull()
            assert app.palette().color(QPalette.ColorRole.Window).name().upper() == t.paper
        d.reject()
        assert current() == THEMES["porcelain"]
        for width in (800, 939, 940, 950, 1000, 1079, 1080, 1189, 1190, 1260, 1440):
            w.resize(width, 688)
            QTest.qWait(30)
            assert w.leading.minimumSizeHint().width() <= w.leading.width()
            assert w.trailing.minimumSizeHint().width() <= w.trailing.width()
            assert w.filename.x() >= w.leading.geometry().right()
            assert w.filename.geometry().right() <= w.trailing.x()
            assert w.trailing.geometry().right() < width
            assert "工具" in w.tools_btn.text() and w.tools_btn.isVisible()
    finally:
        d.deleteLater()
        apply_theme(app, "porcelain")


def test_theme_preference_is_local_and_invalid_values_fall_back(window, app, monkeypatch):
    import json
    from studio.appearance import Appearance
    from studio.themes import THEMES, apply_theme, current

    w = window

    def pick(d):
        d.cards["ocean"].click()
        d.submit.click()
        return d.result()

    monkeypatch.setattr(Appearance, "exec", pick)
    try:
        w.appearance_btn.click()
        assert current() == THEMES["ocean"]
        assert Settings(w.cfg.path.parent).theme == "ocean"
        assert "theme" not in w.state.recipe()
        data = json.loads(w.cfg.path.read_text("utf8"))
        data["theme"] = {"unexpected": 1}
        w.cfg.path.write_text(json.dumps(data), "utf8")
        assert Settings(w.cfg.path.parent).theme == "porcelain"
    finally:
        w.cfg.theme = "porcelain"
        apply_theme(app, "porcelain")


def test_focus_compare_uses_current_pages_and_tracks_only_current_result(window, monkeypatch):
    from studio.compare import CompareDialog

    w = window
    d = CompareDialog(w, w.compared, 2)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    try:
        until(lambda: d.halves[0].paper.slice.image is not None)
        assert d.current().id == 2
        assert all(h.paper.slice.page == 0 for h in d.halves)
        assert all(0 < h.paper.slice.image.height() < 600 for h in d.halves)
        d.mode.buttons["full"].click()
        assert all(h.paper.slice.note == "整页" for h in d.halves)
        d.mode.buttons["text"].click()
        assert d.halves[0].text.isVisible()
        assert d.current().display in d.halves[0].text.toPlainText()
        d.done_btn.click()
        assert 2 in w.compared and d.current().id != 2
        d.unread.click()
        assert not any(b.id == 2 for b in d.model.rows)
        d.query.setText("no-results-here")
        until(lambda: not d.model.rows)
        assert not d.done_btn.isEnabled() and not d.return_btn.isEnabled()
        d.query.clear()
        choose(d.scope, "headings")
        assert d.model.rows and all(b.heading for b in d.model.rows)
        d.mode.buttons["clip"].click()
        w.stage.stale = True
        d.show_diff()
        assert not d.halves[0].paper.isVisible() and "最新分页" in d.help.full_text
        w.stage.stale = False
        d.resize(800, 540)
        QTest.qWait(40)
        assert d.width() <= 800 and d.height() <= 540
    finally:
        d.close()
        d.deleteLater()
        w.stage.stale = False

    def choose_first(d):
        d.queue.setCurrentIndex(d.model.index(0, 0))
        d.return_btn.click()
        return d.result()

    monkeypatch.setattr(CompareDialog, "exec", choose_first)
    w.compare_btn.click()
    assert w._selection == next(b.id for b in w.result.blocks if b.modified)
    assert 2 in w.compared
    w.keep.click()
    wait_result(w)
    assert not w.compared


def test_page_cache_budget_and_lossless_idle_recall(app):
    from studio.pagecache import PageImages
    from PyQt6.QtGui import QImage, QColor
    from PyQt6.QtCore import QObject

    class Owner(QObject):
        def visible_pages(self):
            return [5]

    host = Owner()
    cache = PageImages(host)

    def sample(n):
        image = QImage(900, 1024, QImage.Format.Format_ARGB32)
        image.fill(QColor(250, 245, n))
        image.setPixel(671, 355, 0x02040506 + n)
        return image

    for n in range(6):
        key = (n, 900, 1024)
        cache.reserve(key, 900 * 1024 * 4)
        cache.store(key, sample(n))
        assert len(cache) <= 5 and sum(v.sizeInBytes() for v in cache.values()) <= 16 * 1024**2
    assert (0, 900, 1024) not in cache
    before = sum(v.sizeInBytes() for v in cache.values())
    QTest.qWait(715)
    assert cache[(5, 900, 1024)] == sample(5)
    if __import__("importlib").util.find_spec("lz4"):
        assert sum(v.sizeInBytes() for v in cache.values()) < before / 2
    assert cache.image((4, 900, 1024)) == sample(4)
    cache.clear()
    assert len(cache) == 0 and not cache.timer.isActive()


def test_index_compatible_unicode_utf16_and_number_ranges():
    from studio.anchors import indexed_text, clean_text
    import unicodedata

    value = "章３.４ 𝑖 𝜈 + 𝕬 需要核对 \t𠀀　Ⅱ e\u0301 表２-１，ﬀ ℉；😃χ𝑎₁ A_2"

    def baseline(s):
        pos = 0
        parts = []
        indexes = []
        for c in s:
            for v in unicodedata.normalize("NFKC", c).lower():
                if v.isalnum():
                    parts.append(v)
                    indexes.append(pos)
            pos += 1 + (ord(c) > 65535)
        return "".join(parts), indexes + [pos]

    assert indexed_text(value) == baseline(value)
    assert clean_text(value) == "".join(
        x for x in unicodedata.normalize("NFKC", value).lower() if x.isalnum()
    )


def test_number_lab_real_word_crops_undo_and_standalone_report(window, tmp_path):
    from studio.compare import CompareDialog
    from studio.renumber import preview_catalog, make_plan

    w = window
    old = w.cfg.recent[:]
    w.open_number_lab()
    approve_intake(w)
    until(lambda: w.stage.fresh and w.source.number_lab)
    assert w.stage.views[1].path.name == "renumber-layout.pdf" and w.cfg.recent == old
    plan = make_plan(preview_catalog(w.source, w.result))
    assert len(plan.pending) == 1
    row = plan.pending[0]
    plan.options["answers"][row.token.code] = row.options[1]
    w._apply_numbering(plan.options)
    wait_result(w)
    until(lambda: w.stage.fresh and all(not v.index_timer.isActive() for v in w.stage.views))
    assert w.stage.views[1].path.name == "renumber-after.pdf"
    assert w.result.stats["manual_refs"] == 5
    d = CompareDialog(w, w.compared, row.token.block)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    try:
        choose(d.scope, "refs")
        until(lambda: all(h.paper.slice.rect for h in d.halves))
        assert all(len(h.paper.slice.rect) == 1 and h.paper.slice.page == 1 for h in d.halves)
        assert d.current().id == row.token.block
        d.done_btn.click()
        until(lambda: all(len(h.paper.slice.rect) == 2 for h in d.halves))
        assert d.current().number_changes == ("交叉引用",)
        assert all(h.paper.slice.rect[0].right() < h.paper.slice.rect[1].left() for h in d.halves)
        from studio.compare import text_excerpt

        formulas = [b for b in w.result.blocks if b.number_changes and b.role == "equation"]
        assert len(formulas) == 4
        for b in formulas:
            assert all(b.id in v.anchor.equation_lines for v in w.stage.views)
            assert all(v.formula_image(b.id) is not None for v in w.stage.views)
            assert "〔公式〕" in b.number_source
            assert "<span " in text_excerpt(b.number_source, b, False)
            assert "<span " in text_excerpt(b.after_display, b, True)
        choose(d.scope, "math")
        d.refresh(initial=formulas[0].id)
        until(lambda: all(h.paper.slice.note == "独立公式" for h in d.halves))
    finally:
        d.close()
        d.deleteLater()
    path = tmp_path / "改动清单.html"
    w.export_file("report", path)
    until(lambda: not w._exporting)
    html = path.read_text("utf8")
    assert "已核对此项" in html and "表1 → 表2-1" in html and "改后摘录" in html
    assert 'value="typed"' in html and 'value="wordref"' in html
    w.undo.click()
    wait_result(w)
    assert not w.compared and not w.state.numbering
    assert w.stage.views[1].path.name == "renumber-layout.pdf"
    plan.options["answers"][row.token.code] = row.options[0]
    w._apply_numbering(plan.options)
    wait_result(w)
    assert not w.stage.fresh and not w._active_proof
    assert w.cfg.recent == old


def test_shared_counter_review_has_explicit_group_and_restart_choices(window, tmp_path):
    from docx import Document
    from scripts.make_layout_report import field
    from studio.renumber import catalog
    from studio.docxio import read_package
    from studio.analysis import analyze
    from studio.number_dialog import NumberDialog

    d = Document()
    d.add_heading("第二章 测量", 1)
    p = d.add_paragraph("表")
    field(p, r"SEQ Point \r 7", "7")
    p.add_run(" 分组结果")
    p = d.add_paragraph("另有独立编号 ")
    field(p, r"SEQ Point \* ARABIC", "8")
    p.add_run("。")
    src = tmp_path / "sequence.docx"
    d.save(src)
    popup = NumberDialog(window, catalog(analyze(read_package(src))))
    popup.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    popup.resize(800, 540)
    popup.show()
    try:
        QTest.qWait(95)
        r = popup.current()
        assert r.token.kind == "counter" and r.token.old == "8" and r.pending
        assert popup.keep.text() == "整组保留" and popup.resolve.isVisible()
        assert not popup.submit.isEnabled()
        popup.keep.click()
        assert not popup.plan.pending and not popup.plan.changed and not popup.submit.isEnabled()
        popup.back.click()
        assert popup.current().pending and not popup.submit.isEnabled()
        popup.resolve.click()
        assert popup.plan.stats()["seq_preserved"] == 1
        assert popup.submit.isEnabled() and "独立序号" in popup.stat.text()
        popup.submit.click()
        assert popup.output["answers"][r.token.code] == "apply"
    finally:
        popup.close()
        popup.deleteLater()


def _duplicate_number_dialog(parent, tmp_path):
    from docx import Document
    from studio.renumber import catalog
    from studio.docxio import read_package
    from studio.analysis import analyze
    from studio.number_dialog import NumberDialog

    d = Document()
    for i, name in enumerate(("输入", "输出", "复核"), 1):
        d.add_heading(f"第{i}章 {name}检查", 1)
        d.add_paragraph(f"表1 {name}参数")
        d.add_paragraph(f"表2 {name}条件")
        d.add_paragraph(f"{name}数据见表1，约束见表2。")
    src = tmp_path / "duplicate.docx"
    d.save(src)
    dialog = NumberDialog(parent, catalog(analyze(read_package(src))))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.resize(794, 540)
    dialog.show()
    dialog.filter.buttons["pending"].click()
    QTest.qWait(65)
    return dialog


def test_search_target_and_advance_to_second_number_of_same_sentence(window, tmp_path):
    from studio.target_picker import TargetMenu

    d = _duplicate_number_dialog(window, tmp_path)
    try:
        assert d.batch.isVisible() and not d.submit.isEnabled()
        assert len(d.plan.pending) == 6
        first, second = d.plan.pending[:2]
        assert d.current() is first and first.token.block == second.token.block
        assert d.model.index(0, 4).data() == "输入数据见表1，"
        assert d.model.index(1, 4).data() == "约束见表2。"
        assert "<u>表1</u>" in d.detail.text()
        menu = d.pick.popup = TargetMenu(d.pick)
        menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        QTest.mouseClick(d.pick, Qt.MouseButton.LeftButton)
        until(menu.isVisible)
        assert menu.results.rowCount() == 6
        menu.search.setText("没有匹配的题名")
        assert menu.results.rowCount() == 0
        QTest.keyClick(menu.search, Qt.Key.Key_Return)
        QTest.keyClick(menu.search, Qt.Key.Key_Escape)
        assert not menu.isVisible() and not d.answers
        QTest.mouseClick(d.pick, Qt.MouseButton.LeftButton)
        until(menu.isVisible)
        assert not menu.search.text()
        menu.search.setText("第３章 复核 参数")
        assert menu.results.rowCount() == 1
        QTest.keyClick(menu.search, Qt.Key.Key_Return)
        assert not menu.isVisible() and d.pick.currentData() == "t9"
        assert d.resolve.isEnabled() and not d.batch.isEnabled() and not d.answers
        assert not d.submit.isEnabled()
        d.resolve.click()
        assert d.answers == {first.token.code: "t9"}
        assert d.current().token.code == second.token.code
        assert d.current().token.old == "2" and d.batch.isEnabled()
        d.back.click()
        assert d.current().token.code == first.token.code
        assert not d.answers and len(d.plan.pending) == 6
    finally:
        d.close()
        d.deleteLater()


def test_chapter_review_cancel_select_subset_undo_and_submit(window, tmp_path, monkeypatch):
    from studio.reference_review import ReferenceReview

    d = _duplicate_number_dialog(window, tmp_path)

    def select(dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.resize(698, 435)
        dialog.show()
        QTest.qWait(65)
        assert dialog.section.isVisible()
        assert dialog.section.geometry().right() < dialog.query.geometry().left()
        assert not dialog.adopt.isEnabled() and not dialog.model.checked
        assert dialog.model.rowCount() == 6
        dialog.section.choose(2)
        assert dialog.model.rowCount() == 2
        rect = dialog.view.visualRect(dialog.model.index(0))
        QTest.mouseClick(dialog.view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        assert len(dialog.model.checked) == 1
        QTest.keyClick(dialog.view, Qt.Key.Key_Space)
        assert not dialog.model.checked and not dialog.adopt.isEnabled()
        dialog.mark_all.click()
        assert len(dialog.model.checked) == 2
        dialog.query.setText("不存在")
        assert not dialog.mark_all.isEnabled() and "筛选外" in dialog.status.text()
        dialog.query.clear()
        dialog.section.choose(0)
        dialog.query.setText("输入条件")
        assert dialog.model.rowCount() == 1
        dialog.mark_all.click()
        assert len(dialog.model.checked) == 3
        dialog.clear()
        assert not dialog.model.checked
        dialog.mark_all.click()
        dialog.adopt.click()
        return dialog.result()

    def cancel(dialog):
        dialog.mark_all.click()
        dialog.reject()
        return dialog.result()

    def confirm(dialog):
        assert dialog.model.rowCount() == 6
        dialog.mark_all.click()
        dialog.adopt.click()
        return dialog.result()

    try:
        original = {r.token.code: r.suggestion for r in d.plan.pending}
        assert all(original.values())
        monkeypatch.setattr(ReferenceReview, "exec", cancel)
        d.batch.click()
        assert not d.answers and not d.steps and len(d.plan.pending) == 6
        monkeypatch.setattr(ReferenceReview, "exec", select)
        d.batch.click()
        assert len(d.plan.pending) == 5
        assert d.answers == {k: v for k, v in original.items() if v == "t2"}
        assert not d.submit.isEnabled()
        d.back.click()
        assert not d.answers and len(d.plan.pending) == 6
        monkeypatch.setattr(ReferenceReview, "exec", confirm)
        d.batch.click()
        assert d.answers == original and d.submit.isEnabled() and not d.batch.isVisible()
        d.filter.buttons["manual"].click()
        assert d.pick.isVisible()
        d.pick.choose("t9")
        d._picked()
        assert not d.submit.isEnabled() and d.answers == original
        d.commit()
        assert d.output is None and d.answers != original
        d.back.click()
        assert d.answers == original
        d.back.click()
        assert not d.answers and len(d.plan.pending) == 6
        d.batch.click()
        d.submit.click()
        assert d.output["answers"] == original
    finally:
        d.close()
        d.deleteLater()


def test_table_note_option_is_off_and_undo_restores_preview(window):
    w = window
    i = w.inspector
    choose(i.schemes, ENGINEERING)
    wait_result(w)
    i.tabs.buttons["object"].click()
    small, notes = i.opts["keep_small"], i.opts["keep_table_notes"]
    assert small.isChecked() and notes.isVisible() and notes.isEnabled() and not notes.isChecked()
    initial = w.state.key()
    original = digest(w.result.path)
    before = w.stage.views[1].path
    QTest.mouseClick(notes, Qt.MouseButton.LeftButton, pos=notes.rect().center())
    wait_result(w)
    assert w.state.profile.settings.keep_table_notes and w.state.key() != initial
    assert not w.cfg.profiles[ENGINEERING].settings.keep_table_notes
    small.click()
    wait_result(w)
    assert not notes.isEnabled() and not w.state.profile.settings.keep_small
    assert not w.result.stats.get("table_notes_kept")
    w._step(True)
    wait_result(w)
    assert small.isChecked() and notes.isEnabled() and notes.isChecked()
    w._step(True)
    wait_result(w)
    assert not notes.isChecked() and w.state.key() == initial
    assert digest(w.result.path) == original
    assert w.stage.fresh and w.stage.views[1].path == before and not w.state.numbering


def test_float_keep_or_use_confirmed_side_space(window, tmp_path):
    from docx import Document
    from docx.shared import Mm
    from scripts.make_mixed_report import floating
    from studio.docxio import read_package, WP

    path = tmp_path / "side-space.docx"
    d = Document()
    p = d.add_paragraph("通道间的记录使用相同时间戳。" * 8)
    p.paragraph_format.right_indent = Mm(57)
    floating(p, "wrapNone")
    d.save(path)
    original = digest(path)
    w = window
    w.open_path(path)
    until(lambda: w.intake is not None)
    page = w.intake
    assert page.focus_code == "0:0" and page.role.isVisible()
    assert page.role.currentData() == "picture" and not page.purpose.isVisible()
    assert "右侧留白" in page.reason.text()
    page.role.choose("aside")
    assert "右侧" in page.explanation.text()
    page.apply.click()
    assert page.continue_btn.isEnabled() and not page.book.pending
    page.continue_btn.click()
    until(lambda: w.intake is None and not w._opening)
    wait_result(w)
    assert w.result.stats["side_aligned"] == 1
    assert next(read_package(w.result.path).document.iter(WP + "positionH")).get("relativeFrom") == "margin"
    assert digest(path) == original


def _popup_pick(control, value):
    """走 Qt 列表的真实点击，不能以 setValue 代替用户交互。"""
    control.view().window().setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    control.setFocus()
    QTest.keyClick(control, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    view = control.view()
    until(view.isVisible)
    index = view.model().index(control.findData(value), 0)
    assert index.isValid()
    view.scrollTo(index)
    QApplication.processEvents()
    rect = view.visualRect(index)
    assert view.viewport().rect().contains(rect.center())
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    until(lambda: not view.isVisible())


def test_equation_choices_editing_keys_and_undo(window):
    from studio.presets import SIZES

    w = window
    w.activateWindow()
    i = w.inspector
    i.show_tab("object")
    size, height = i.opts["equation_size"], i.opts["equation_minimum"]
    i.stack.widget(1).ensureWidgetVisible(size)
    before = w.state.key()
    values, errors = [], []
    size.valueChanged.connect(values.append)
    size.invalid.connect(errors.append)
    assert size.currentText() == height.currentText() == "保留原稿"
    assert all(size.findData(n) >= 0 for n in SIZES.values())
    assert height.findData(18) >= 0
    size.setFocus()
    QTest.qWait(35)
    QTest.mouseClick(size, Qt.MouseButton.LeftButton)
    assert size.selectedText() == "保留原稿"
    QTest.keyClicks(size, "15")
    QTest.keyClick(size, Qt.Key.Key_Escape)
    assert size.currentText() == "保留原稿" and w.state.key() == before
    size.setEditText("999 磅")
    QTest.keyClick(size, Qt.Key.Key_Return)
    assert len(errors) == 1 and "96" in errors[0] and size.currentText() == "保留原稿"
    assert not values and not w.history.undo and w.stage.fresh
    _popup_pick(size, 12)
    assert values == [12] and "小四" in size.currentText() and len(w.history.undo) == 1
    assert w.state.profile.settings.equation_size == 12
    _popup_pick(size, None)
    assert size.hasSelectedText() and values == [12]
    QTest.keyClicks(size, "15")
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(size, Qt.Key.Key_Z, ctrl)
    assert "小四" in size.currentText() and w.state.profile.settings.equation_size == 12
    assert values == [12] and len(w.history.undo) == 1
    size.selectAll()
    QTest.keyClicks(size, "11.5")
    QTest.keyClick(size, Qt.Key.Key_Down)
    assert size.value() == 11 and values[-1] == 11
    size.setEditText("五号")
    QTest.keyClick(size, Qt.Key.Key_Tab)
    assert w.state.profile.settings.equation_size == 10.5
    height.setFocus()
    height.setEditText("１９．７５ pt")
    QTest.keyClick(height, Qt.Key.Key_Return)
    wait_result(w)
    assert w.state.profile.settings.equation_minimum == 19.75
    assert height.currentText() == "19.75 磅"
    QTest.keyClick(height, Qt.Key.Key_Z, ctrl)
    wait_result(w)
    assert height.value() == w.state.profile.settings.equation_minimum == 0
    assert w.state.profile.settings.equation_size == 10.5
    QTest.keyClick(height, Qt.Key.Key_Y, ctrl)
    wait_result(w)
    assert height.value() == w.state.profile.settings.equation_minimum == 19.75
    _popup_pick(height, 0)
    _popup_pick(size, 0)
    wait_result(w)
    assert w.state.key() == before and w.stage.fresh


def test_measure_units_and_dynamic_choices_keep_custom_values(window):
    from studio.measures import MeasureBox

    i = window.inspector
    style, opts = i.style_widgets, i.opts
    assert all(isinstance(c, MeasureBox) for c in (i.size, i.line_size, i.indent, i.tracking))
    choose(i.line_mode, "keep")
    assert not i.line_size.isEnabled() and i.line_size.currentText() == "—"
    choose(i.line_mode, "atLeast")
    assert i.line_size.isEnabled() and i.line_size.currentText() == "18 磅"
    assert i.line_size.findData(24) >= 0 and i.line_size.findData(1.5) == -1
    choose(i.line_mode, "auto")
    assert i.line_size.currentText() == "1.5" and i.line_size.findData(1.15) >= 0
    for field, text, value in (
        (i.size, "小四号", 12),
        (i.size, "13.5pt", 13.5),
        (i.line_size, "1.375 倍", 1.375),
        (i.indent, "1.25字符", 1.25),
        (i.tracking, "−0.15 磅", -0.15),
        (opts["left"], "2.735 厘米", 2.735),
        (opts["skip_first"], "7 段", 7),
        (opts["equation_minimum"], "17.25", 17.25),
    ):
        field.setEditText(text)
        field.commit()
        assert field.value() == value
    choose(style["before_unit"], "line")
    assert style["before"].findData(0.25) >= 0 and style["before"].findData(18) == -1
    choose(style["before"], 0.75)
    opts["skip_first"].setEditText("7.5")
    opts["skip_first"].commit()
    wait_result(window)
    assert window.state.profile.settings.skip_first == 7
    assert type(window.state.profile.settings.skip_first) is int
    body = window.state.profile.rules["body"]
    assert (body.size, body.indent, body.tracking, body.line) == (13.5, 1.25, -0.15, 1.375)
    assert (body.before, body.before_unit) == (0.75, "line")
    key = window.state.key()
    i.load(window.state.profile)
    assert key == window.state.key() and not window.calc_timer.isActive()
    assert i.size.currentText() == "13.5 磅" and i.tracking.currentText() == "-0.15 磅"
    assert opts["equation_minimum"].currentText() == "17.25 磅"
    i.tracking.setEditText("")
    i.tracking.commit()
    i.indent.setEditText("")
    i.indent.commit()
    assert body.tracking is None and body.indent is None
    wait_result(window)


def test_chapter_start_choices_and_manual_number(window, tmp_path):
    dialog = _duplicate_number_dialog(window, tmp_path)
    try:
        assert dialog.start.currentText() == "自动"
        choose(dialog.start, 2)
        assert dialog.plan.options["start"] == 2
        dialog.start.setEditText("第 75 章")
        dialog.start.commit()
        assert dialog.plan.options["start"] == 75
        dialog.start.setEditText("3.5")
        dialog.start.commit()
        assert dialog.plan.options["start"] == 75 and "9999" in dialog.stat.text()
        choose(dialog.start, 0)
        assert dialog.start.currentText() == "自动" and dialog.plan.options["start"] == 0
    finally:
        dialog.reject()
        dialog.deleteLater()


def _items(menu):
    return {a.objectName(): a for a in menu.actions() if not a.isSeparator()}


def test_menu_routes_hints_and_real_file_actions(window, tmp_path, monkeypatch):
    from studio.menus import file_menu, tools_menu, export_menu, profile_menu, link_menu

    w = window
    assert list(_items(file_menu(w))) == ["open", "recent", "samples"]
    path = tmp_path / "A & B.docx"
    path.write_bytes((ASSETS / "demo.docx").read_bytes())
    w.open_path(path)
    approve_intake(w)
    until(lambda: w.source.original == path)
    wait_result(w)
    calls = []
    monkeypatch.setattr(w, "open_path", lambda p, *_: calls.append(p))
    monkeypatch.setattr(w, "_reset_document", lambda: calls.append("reset"))
    monkeypatch.setattr(w, "export_file", lambda fmt: calls.append(fmt))
    monkeypatch.setattr(w, "manual_proof", lambda force=False: calls.append(force))
    monkeypatch.setattr(w, "_styles", lambda: calls.append("styles"))
    monkeypatch.setattr(w, "_manual", lambda: calls.append("manual"))
    w.cfg.recent = [str(path)] + [str(tmp_path / ("重复的长文件名" * 12 + f"{k}.docx")) for k in range(9)]
    doc = _items(file_menu(w))
    assert list(doc) == ["open", "recent", "samples", "reload", "reset"]
    assert set(_items(doc["samples"].menu())) == {"practice", "number-lab", "demo"}
    recent = _items(doc["recent"].menu())
    assert len(recent) == 11 and recent["recent-0"].toolTip() == str(path)
    recent["recent-0"].trigger()
    doc["reload"].trigger()
    doc["reset"].trigger()
    tools = _items(tools_menu(w))
    assert list(tools) == [
        "recognize",
        "numbers",
        "compare",
        "pagination",
        "styles",
        "theme",
        "preferences",
        "help",
    ]
    proof = _items(tools["pagination"].menu())
    proof["proof"].trigger()
    proof["refresh"].trigger()
    tools["styles"].trigger()
    _items(tools["help"].menu())["manual"].trigger()
    kinds = _items(export_menu(w))
    for k in ("word", "pdf", "report", "before"):
        kinds[k].trigger()
    assert calls == [path, path, "reset", False, True, "styles", "manual", "word", "pdf", "report", "before"]
    assert not _items(profile_menu(w.inspector))["delete"].isEnabled()
    assert all(a.statusTip() for mapping in (doc, recent, tools, proof, kinds) for a in mapping.values())
    for key in ("page", "independent", "content"):
        _items(link_menu(w.stage))[key].trigger()
        choices = _items(link_menu(w.stage))
        assert [name for name, a in choices.items() if a.isChecked()] == [key]
    w.cfg.recent_enabled = False
    assert list(_items(_items(file_menu(w))["recent"].menu())) == ["manage"]


def test_menu_keyboard_mouse_and_geometry(window, monkeypatch):
    from studio.menus import tools_menu, file_menu

    w = window
    calls = []
    monkeypatch.setattr(w, "revisit", lambda: calls.append("recognize"))
    monkeypatch.setattr(w, "_preferences", lambda: calls.append("preferences"))
    w.cfg.recent = ["C:/" + "长文件名" * 40 + f" & 报告{k}.docx" for k in range(10)]
    doc = file_menu(w)
    recent = _items(doc)["recent"].menu()
    for menu in (doc, recent, tools_menu(w)):
        menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        menu.popup(w.open.mapToGlobal(w.open.rect().bottomLeft()))
        QTest.qWait(30)
        assert menu.height() <= menu.screen().availableGeometry().height()
        assert not menu.grab().isNull()
        for action in _items(menu).values():
            rect = menu.actionGeometry(action)
            assert menu.rect().contains(rect)
            assert rect.height() >= (26 if menu._one_line else 37)
            assert menu.actionAt(rect.center()) == action
        if menu not in (doc, recent):
            QTest.keyClick(menu, Qt.Key.Key_Down)
            assert menu.activeAction().objectName() == "recognize"
            QTest.keyClick(menu, Qt.Key.Key_Return)
            menu.popup(w.open.mapToGlobal(w.open.rect().bottomLeft()))
            QTest.qWait(20)
            at = menu.actionGeometry(_items(menu)["preferences"]).center()
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=at)
        menu.hide()
    assert calls == ["recognize", "preferences"]
    doc.deleteLater()
    menu.deleteLater()


def test_preferences_cancel_save_and_clear_once(window, app, monkeypatch):
    from studio.preferences import Preferences

    w = window
    cfg = w.cfg
    cfg.recent = ["C:/模拟测试/示例.docx"]
    cfg.drafts = {"a" * 64: w.state.recipe()}
    before = w.state.key()
    cfg.save()
    original = cfg.path.read_bytes()
    calls = []
    original_save = cfg.save

    def save():
        calls.append("save")
        original_save()

    def cancel(d):
        d.motion.label.click()
        d.clear.click()
        d.reject()
        calls.append("cancel")
        return d.result()

    monkeypatch.setattr(cfg, "save", save)
    monkeypatch.setattr(Preferences, "exec", cancel)
    w.activateWindow()
    QTest.qWait(50)
    QTest.keyClick(w, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert calls == ["cancel"]
    assert cfg.path.read_bytes() == original and cfg.recent and cfg.drafts and not cfg.reduce_motion
    d = Preferences(w)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.resize(395, 350)
    d.show()
    d.clear.click()
    assert d.hint.isVisible() and not d.submit.isDefault() and "清空" in d.submit.text()
    d.clear.click()
    assert not d.hint.isVisible() and d.submit.isDefault()
    d.recent.click()
    assert not d.remember.isEnabled() and not d.remember.isChecked() and not d.clear.isEnabled()
    d.recent.click()
    assert d.remember.isChecked() and d.remember.isEnabled()
    d.close()
    d.deleteLater()

    def confirm(dialog):
        dialog.motion.label.click()
        dialog.auto.click()
        dialog.clear.click()
        dialog.submit.click()
        return dialog.result()

    monkeypatch.setattr(Preferences, "exec", confirm)
    try:
        w._preferences()
        persisted = Settings(cfg.folder)
        assert calls == ["cancel", "save"]
        assert (
            not persisted.drafts and not persisted.recent and persisted.remember and persisted.recent_enabled
        )
        assert persisted.reduce_motion and persisted.auto and app.property("reduceMotion")
        assert before == w.state.key() and w.stage.fresh and not w.history.undo
    finally:
        w._motion_changed(False, save=False)


def test_narrow_inspector_keeps_fraction_and_unit_visible(window):
    from studio.presets import ENGINEERING_MATH

    i = window.inspector
    choose(i.schemes, ENGINEERING_MATH)
    i.size.setValue(10.5)
    choose(i.line_mode, "exact")
    i.line_size.setValue(25.75)
    i.opts["equation_before"].setValue(19.75)
    i.opts["equation_after"].setValue(13.75)
    wait_result(window)
    before = window.state.key()
    for width in (255, 296, 380):
        i.setFixedWidth(width)
        for tab, fields in (
            ("style", [i.size, i.line_size]),
            (
                "object",
                [
                    i.opts[k]
                    for k in ("equation_size", "equation_minimum", "equation_before", "equation_after")
                ],
            ),
            ("layout", [i.opts[k] for k in ("top", "bottom", "left", "right")]),
        ):
            i.show_tab(tab)
            QTest.qWait(35)
            for field in fields:
                assert field.isVisible()
                assert (
                    field.fontMetrics().horizontalAdvance(field.text())
                    <= field.contentsRect().width() - field.textMargins().right()
                ), (width, field.accessibleName(), field.text())
    assert window.state.key() == before


def test_wizard_number_picker_keyboard_cancel_and_lazy_lists(window):
    from PyQt6.QtWidgets import QCompleter
    from studio.measures import MeasureBox
    from studio.wizard import TemplateWizard

    w = window
    d = TemplateWizard(w, w.state.profile, w.cfg)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    try:
        d.goto(4)
        d.pick("math")
        QTest.qWait(60)
        assert all(not field.findChildren(QCompleter) for field in d.findChildren(MeasureBox))
        field = d.editor.opts["equation_size"]
        view = field.view()
        view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        QTest.mouseClick(field.arrow, Qt.MouseButton.LeftButton)
        until(view.isVisible)
        QTest.keyClick(view, Qt.Key.Key_Down)
        QTest.keyClick(view, Qt.Key.Key_Down)
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert not view.isVisible() and d.draft.settings.equation_size == 9
        assert field.value() == 9 and "小五" in field.text()
        field.selectAll()
        QTest.keyClicks(field, "15")
        QTest.keyClick(field, Qt.Key.Key_F4)
        until(view.isVisible)
        QTest.keyClick(view, Qt.Key.Key_Escape)
        assert not view.isVisible() and field.text() == "15" and d.isVisible()
        QTest.keyClick(field, Qt.Key.Key_Escape)
        assert "小五" in field.text() and d.draft.settings.equation_size == 9
        assert d.isVisible() and d.active == "math" and not w.history.undo
        assert len(field.findChildren(QCompleter)) == 1
    finally:
        d.reject()
        d.deleteLater()
