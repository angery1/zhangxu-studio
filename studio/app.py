"""章序 Studio 入口。预览与交付共享同一份经过校验的 DOCX。"""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QKeySequence, QShortcut, QDesktopServices
from PyQt6.QtWidgets import (
    QMainWindow,
    QApplication,
    QWidget,
    QFrame,
    QSplitter,
    QMenu,
    QFileDialog,
    QMessageBox,
    QInputDialog,
    QProgressBar,
    QDialog,
    QLineEdit,
    QAbstractSpinBox,
    QComboBox,
)

from . import NAME, VERSION
from .coach import Tour
from .changes import compare_results
from .library import ProfileLibrary
from .analysis import sample_document
from .sampling import SampleDialog
from .docxio import DocumentError, digest, atomic_output, same_file
from .presets import LABELS, HEADINGS, DEFAULT, preset, read_templates
from .session import Settings, State, Task, History, create_source, calculate, ProofProcess, ProofPool
from .visual import (
    box,
    line,
    label,
    glyph,
    button,
    ElidedLabel,
    Combo,
    setname,
    icon,
    ASSETS,
    init_ui,
    A,
    GREEN,
    ORANGE,
    SP,
)
from .navigation import Navigation
from .inspector import Inspector
from .stage import CompareStage
from .review import BlockDialog, help_dialog, report_html, indicators


class Studio(QMainWindow):
    def __init__(self, initial=None, settings=None):
        super().__init__()
        self.cfg = settings or Settings()
        QApplication.instance().setProperty("reduceMotion", self.cfg.reduce_motion)
        self.setWindowTitle(NAME + "  ·  Word 智能排版")
        self.setAcceptDrops(True)
        self.setMinimumSize(800, 546)
        self.resize(1420, 860)
        self.session = tempfile.TemporaryDirectory(prefix="ZhangXu-", ignore_cleanup_errors=True)
        self.workspace = Path(self.session.name)
        self.source = None
        self.result = None
        self.result_key = ""
        self.applied_profile = ""
        self.state = State(deepcopy(self.cfg.profiles[self.cfg.last]))
        self.history = History()
        self.tasks = set()
        self._processing = False
        self._pending = False
        self._opening = False
        self._exporting = False
        self._closing = False
        self._delayed_close = False
        self._focus_mode = False
        self._pane_visibility = (True, True)
        self._active_proof = None
        self._proof_queue = None
        self._convert = None
        self._requested = False
        self._force_once = False
        self._selection = -1
        self._drafts = {}
        self._block_auto = False
        self._latest_export = None
        self._pdf_request = None
        self._active_files = set()
        self.proof_pool = ProofPool(self)
        self.proof_pool.drained.connect(self._finish_close)
        self.proof_pool.drained.connect(self._clean_workspaces)
        self._build()
        self.tour = Tour(self)
        self.tour.guide.connect(lambda: help_dialog(self))
        self.tour.done.connect(self._dismiss_intro)
        self._wire()
        self._shortcuts()
        self.calc_timer = QTimer(self)
        self.calc_timer.setSingleShot(True)
        self.calc_timer.setInterval(240)
        self.calc_timer.timeout.connect(self._process)
        self.proof_timer = QTimer(self)
        self.proof_timer.setSingleShot(True)
        self.proof_timer.setInterval(1800)
        self.proof_timer.timeout.connect(self._auto_proof)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.toast.hide)
        self.inspector.set_schemes(self.cfg.profiles, self.cfg.custom)
        self.inspector.load(self.state.profile)
        self.draft_timer = QTimer(self)
        self.draft_timer.setSingleShot(True)
        self.draft_timer.setInterval(850)
        self.draft_timer.timeout.connect(self._save_draft)
        self._buttons()
        self._set_status("正在准备文稿…")
        self.stage.reset()
        self.initial = Path(initial) if initial else ASSETS / "demo.docx"
        QTimer.singleShot(0, self._first_open)

    def _first_open(self):
        wide = self.width() >= 1090
        if not wide:
            self._toggle_panel(0, False)
        if self.width() < 854:
            self._toggle_panel(1, False)
        sizes = self.cfg.sizes
        if isinstance(sizes, list) and len(sizes) == 3 and all(isinstance(i, int) and i > 0 for i in sizes):
            self.splitter.setSizes(sizes)
        else:
            right = 286 if self.width() >= 1300 else 266
            left = 253 if self.width() >= 1330 else 225
            self.splitter.setSizes([left, max(425, self.width() - left - right - 2), right])
        self.open_path(self.initial, self.initial == ASSETS / "demo.docx")
        if self.cfg.warnings:
            QTimer.singleShot(800, lambda: self.message(self.cfg.warnings[0]))

    def _build(self):
        central = setname(QWidget(), "panel")
        self.setCentralWidget(central)
        layout = box(central, True)
        bar = setname(QWidget(), "top")
        bar.setFixedHeight(62)
        hd = box(bar, margin=(17, 0, 16, 0), gap=7)
        self.brand = glyph("logo", size=32)
        self.brand.setToolTip("章序 Studio " + VERSION)
        hd.addWidget(self.brand)
        self.wordmark = label("章序 Studio", "brand")
        self.wordmark.setStyleSheet("padding-right:6px;")
        hd.addWidget(self.wordmark)
        hd.addWidget(line(True))
        hd.addSpacing(2)
        self.open = button(" 打开文档", "folder", "打开文件，或拖放一份 Word 文稿  Ctrl+O", "flat", 17)
        self.open.setStyleSheet("padding: 0 10px;")
        self.open_arrow = button("", "down", "最近使用、打开示例与偏好设置", size=15, width=23)
        hd.addWidget(self.open)
        hd.addWidget(self.open_arrow)
        hd.addSpacing(8)
        self.doc_glyph = glyph("word", "#426CB9", 18)
        hd.addWidget(self.doc_glyph)
        self.filename = ElidedLabel("准备文档", "bold", middle=True)
        self.filename.setMinimumWidth(55)
        hd.addWidget(self.filename)
        self.demo_badge = label(
            "内置示例", "pill", "这是可操作的练习稿。点击「打开文档」或将文稿拖入窗口即可替换。"
        )
        self.demo_badge.setFixedHeight(24)
        hd.addWidget(self.demo_badge)
        hd.addStretch(1)
        hd.addSpacing(8)
        self.undo = button("", "undo", "撤销  Ctrl+Z")
        self.redo = button("", "redo", "重做  Ctrl+Y")
        self.help = button(" 操作教程", "read", "逐步操作教程  Shift+F1，使用手册  F1", "ghost", 17)
        self.help.setStyleSheet("QPushButton{padding:0 7px;color:#43506C;}")
        for c in (self.undo, self.redo, self.help):
            hd.addWidget(c)
        hd.addSpacing(3)
        export_group = box()
        self.export = button(" 导出副本", "export", "另存为新 Word 文稿  Ctrl+S", "primary", 17)
        self.export.setProperty("split", True)
        self.export_arrow = button("", "down", "导出 PDF、排版清单或原稿副本", "primaryArrow", 16, "#FFFFFF", 30)
        export_group.addWidget(self.export)
        export_group.addWidget(self.export_arrow)
        hd.addLayout(export_group)
        layout.addWidget(bar)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(2)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)
        self.nav = Navigation()
        self.stage = CompareStage()
        self.inspector = Inspector()
        self.splitter.addWidget(self.nav)
        self.splitter.addWidget(self.stage)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(line())
        self.bottom = setname(QWidget(), "bottom")
        self.bottom.setFixedHeight(44)
        foot = box(self.bottom, margin=(15, 0, 16, 0), gap=8)
        self.protected = glyph("shield", GREEN, 17)
        foot.addWidget(self.protected)
        self.status = ElidedLabel("", "caption")
        self.status.setMinimumWidth(85)
        foot.addWidget(self.status, 1)
        self.selection_bar = QWidget()
        selection = box(self.selection_bar, gap=5)
        self.classify = Combo()
        self.classify.setSizePolicy(SP.Fixed, SP.Fixed)
        self.classify.setFixedWidth(162)
        self.classify.setAccessibleName("更正所选段落的类别")
        self.classify.setToolTip("更正当前段落类别。可在右侧选择修改同类段落或仅调整此段。")
        self.classify.activated.connect(self._reclassify)
        selection.addWidget(self.classify)
        self.keep = button("保留原样", "lock", "仅对此段保留原样", "type", 15)
        self.inspect = button("详情", "info", "查看当前段落的识别依据与变化", "type", 15)
        self.clear = button("", "close", "取消选择  Esc", size=15, width=24)
        for c in (self.keep, self.inspect, self.clear):
            selection.addWidget(c)
        self.selection_bar.hide()
        foot.addWidget(self.selection_bar)
        self.changes = button("调整 0 项", "changes", "逐段核对所有改动", "link", 16, A)
        self.review = button("待核对 0 项", "alert", "下一项 F6，上一项 Shift+F6", "type", 15, ORANGE)
        self.audit = button("检查结果", "shield", "检查文件结构和排版结果", "type", 15, GREEN)
        self.check_sep = line(True)
        foot.addWidget(self.changes)
        foot.addWidget(self.review)
        foot.addWidget(self.check_sep)
        foot.addWidget(self.audit)
        layout.addWidget(self.bottom)
        self.toast = setname(QFrame(central), "toast")
        self.toast.setStyleSheet(
            "QFrame#toast{background:#22293D;border:1px solid #242E46;border-radius:11px;}"
            "QLabel {color:#FFFFFF;font-size:13px;} QPushButton{color:#D4D5FF;font-weight:600;}"
            "QPushButton:hover{background:#3C4258;}"
        )
        tl = box(self.toast, margin=(14, 6, 9, 6), gap=8)
        self.toast_text = label()
        self.toast_text.setWordWrap(True)
        tl.addWidget(self.toast_text, 1)
        self.toast_action = button("打开", kind="ghost")
        self.toast_action.clicked.connect(self._open_latest)
        self.toast_folder = button("所在目录", kind="ghost")
        self.toast_folder.clicked.connect(lambda: self._open_latest(folder=True))
        tl.addWidget(self.toast_action)
        tl.addWidget(self.toast_folder)
        self.toast_close = button("", "close", "关闭提示", size=15, color="#DBDEEE", width=25)
        self.toast_close.clicked.connect(self.toast.hide)
        tl.addWidget(self.toast_close)
        self.toast.hide()

    def _wire(self):
        self.open.clicked.connect(self.open_file)
        self.open_arrow.clicked.connect(self._file_menu)
        self.export.clicked.connect(lambda: self.export_file("word"))
        self.export_arrow.clicked.connect(self._export_menu)
        self.undo.clicked.connect(lambda: self._step(True))
        self.redo.clicked.connect(lambda: self._step(False))
        self.help.clicked.connect(self.tour.start)
        self.stage.jump_requested.connect(lambda idx: self._choose(idx, "revision"))
        self.stage.begin_tour.connect(self.tour.start)
        self.stage.dismiss_intro.connect(self._dismiss_intro)
        self.changes.clicked.connect(lambda: self.stage.show_changes("changes"))
        self.review.clicked.connect(self._review)
        self.audit.clicked.connect(self._audit)
        self.clear.clicked.connect(lambda: self._choose(-1))
        self.keep.clicked.connect(
            lambda: self._keep(
                [self._selection],
                self._selection not in self.state.kept and self._selection not in self.state.overrides,
            )
        )
        self.inspect.clicked.connect(lambda: self._inspect(self._selection))
        self.nav.chosen.connect(lambda i: self._choose(i, "nav"))
        self.nav.inspect.connect(self._inspect)
        self.nav.keep_requested.connect(self._keep)
        self.nav.classify_requested.connect(self._classify)
        self.nav.hide_requested.connect(lambda: self._toggle_panel(0))
        self.stage.chosen.connect(
            lambda idx: self._choose(idx, "details" if self.stage.stack.currentIndex() else "page")
        )
        self.stage.inspect.connect(self._inspect)
        self.stage.request_proof.connect(self.manual_proof)
        self.stage.cancel_proof.connect(self.cancel_proof)
        self.stage.toggle_left.connect(lambda: self._toggle_panel(0, True))
        self.stage.toggle_right.connect(lambda: self._toggle_panel(1, True))
        self.stage.notify.connect(self.message)
        self.stage.focus_mode.connect(self.focus_view)
        self.inspector.edit.connect(self._edit)
        self.inspector.scheme.connect(self._scheme)
        self.inspector.action.connect(self._profile_action)
        self.inspector.notify.connect(self.message)
        self.inspector.role_selected.connect(self._selected_role)
        self.inspector.hide_requested.connect(lambda: self._toggle_panel(1))

    def _shortcuts(self):
        binds = [
            ("Ctrl+O", self.open_file),
            ("Alt+Up", lambda: self.stage.step_change(-1)),
            ("Alt+Down", lambda: self.stage.step_change(1)),
            ("Ctrl+S", lambda: self.export_file("word")),
            ("Ctrl+Shift+S", lambda: self._profile_action("save")),
            ("Ctrl+F", self.find),
            ("Ctrl+Z", lambda: self._step(True)),
            ("Ctrl+Y", lambda: self._step(False)),
            ("Ctrl+Shift+Z", lambda: self._step(False)),
            ("Ctrl+1", lambda: self._toggle_panel(0)),
            ("Ctrl+2", lambda: self._toggle_panel(1)),
            ("F11", self.focus_view),
            ("F5", self.manual_proof),
            ("F6", self._review),
            ("Shift+F6", lambda: self._review_step(-1)),
            ("Ctrl+0", lambda: self.stage.set_zoom("fit")),
            ("Ctrl++", lambda: self.stage.change_zoom(1.18)),
            ("Ctrl+=", lambda: self.stage.change_zoom(1.18)),
            ("Ctrl+-", lambda: self.stage.change_zoom(1 / 1.18)),
            ("PgDown", lambda: self.stage.step(1)),
            ("PgUp", lambda: self.stage.step(-1)),
            ("F1", lambda: help_dialog(self)),
            ("Shift+F1", self.tour.start),
            ("Ctrl+T", lambda: self._profile_action("library")),
            ("Escape", self._escape),
        ]
        for key, fn in binds:
            QShortcut(QKeySequence(key), self, activated=fn)

    def _escape(self):
        if self.toast.isVisible():
            self.toast.hide()
        elif self._selection >= 0:
            self._choose(-1)
        elif self._focus_mode:
            self.focus_view()
        else:
            self.nav.search.clear()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "wordmark"):
            self.wordmark.setVisible(self.width() >= 1030)
            self.help.setText(" 操作教程" if self.width() >= 962 else " 教程")
            if self.width() < 1000 and not (self.nav.isHidden() or self.inspector.isHidden()):
                self._toggle_panel(0, False)
            self._footer_width()
            if self.toast.isVisible():
                self._toast_position()

    def _footer_width(self):
        compact = self.width() < 1170 and self._selection >= 0
        self.audit.setVisible(not compact and self.width() >= 930)
        self.check_sep.setVisible(not compact and self.width() >= 930)
        self.changes.setVisible(self.width() >= 965 or self._selection < 0)

    def _toggle_panel(self, side, show=None):
        pane = self.inspector if side else self.nav
        other = self.nav if side else self.inspector
        toggle = self.stage.right if side else self.stage.left
        on = pane.isHidden() if show is None else show
        if on and self.width() < 1000 and not other.isHidden():
            self._toggle_panel(1 - side, False)
        pane.setVisible(on)
        toggle.setVisible(not on)
        if on:
            self._focus_mode = False

    def focus_view(self):
        if not self._focus_mode:
            self._pane_visibility = (not self.nav.isHidden(), not self.inspector.isHidden())
            self._toggle_panel(0, False)
            self._toggle_panel(1, False)
            self._focus_mode = True
        else:
            self._toggle_panel(0, self._pane_visibility[0])
            self._toggle_panel(1, self._pane_visibility[1])
            self._focus_mode = False

    def find(self):
        self._toggle_panel(0, True)
        self.nav.segment.set("all")
        self.nav.filter_key = "all"
        self.nav.refresh()
        self.nav.search.setFocus()
        self.nav.search.selectAll()

    def message(self, text, exported=False):
        self.toast_text.setText(text)
        self.toast_action.setVisible(exported)
        self.toast_folder.setVisible(exported)
        self.toast.show()
        self.toast.raise_()
        self._toast_position()
        self.toast_timer.start(11000 if exported else 4500)

    def _toast_position(self):
        maxwidth = max(220, min(720, self.width() - 54))
        metrics = self.toast_text.fontMetrics()
        length = (
            metrics.horizontalAdvance(self.toast_text.text()) + 80 + (148 if self.toast_action.isVisible() else 0)
        )
        width = min(maxwidth, max(240, length))
        text_w = max(100, width - 80 - (148 if self.toast_action.isVisible() else 0))
        height = max(
            48,
            metrics.boundingRect(0, 0, text_w, 600, Qt.TextFlag.TextWordWrap, self.toast_text.text()).height()
            + 24,
        )
        self.toast.setGeometry(
            (self.width() - width) // 2, self.centralWidget().height() - height - 57, width, height
        )

    def _open_latest(self, _=None, folder=False):
        if self._latest_export:
            path = self._latest_export.parent if folder else self._latest_export
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self.toast.hide()

    def _set_status(self, text, tip=""):
        self.status.setText(text)
        if tip:
            self.status.setToolTip(tip)

    def _buttons(self):
        ready = self.result is not None and not self._opening
        current = ready and self.result_key == self.state.key() and not self._processing
        self.export.setEnabled(current and not self._exporting)
        self.export_arrow.setEnabled(current and not self._exporting)
        self.undo.setEnabled(bool(self.history.undo) and not self._opening)
        self.redo.setEnabled(bool(self.history.redo) and not self._opening)
        self.open.setEnabled(not self._opening)
        self.open_arrow.setEnabled(not self._opening)
        self.inspect.setEnabled(ready)
        self.review.setEnabled(ready and self.result.stats["review"] > 0)
        self.audit.setEnabled(current)
        self.changes.setEnabled(ready)
        self.inspector.setEnabled(not self._opening)
        self.stage.proof.setEnabled(ready)
        self.inspector.edited.setVisible(self.cfg.profiles.get(self.state.profile.name) != self.state.profile)

    def _save_draft(self):
        if (
            self.source
            and self.result
            and self.result_key == self.state.key()
            and not self.source.demo
            and self.cfg.remember
            and self.cfg.recent_enabled
            and str(self.source.original) in self.cfg.recent
        ):
            self.cfg.remember_document(self.source, self.state)
            self._save_settings()

    def _save_settings(self):
        try:
            self.cfg.save()
        except OSError as exc:
            self.message("无法保存偏好。" + str(exc))

    def _task(self, fn, complete, failed, show_progress=True):
        task = Task(fn, self)
        self.tasks.add(task)
        task.result.connect(complete)
        task.failed.connect(failed)
        if show_progress:
            task.progress.connect(self._progress)
        task.finished.connect(lambda: self._task_done(task))
        task.start()
        return task

    def _task_done(self, task):
        self.tasks.discard(task)
        task.deleteLater()
        self._clean_workspaces()
        self._finish_close()

    def _progress(self, amount, message):
        self.progress.setValue(amount if amount < 100 else 0)
        if amount < 100:
            self._set_status(message + "…")

    def open_file(self):
        if self._opening or self._closing:
            return
        start = str(self.source.original.parent) if self.source and not self.source.demo else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 Word 文稿", start, "Word 文稿 (*.docx *.doc);;Word 文档 (*.docx);;旧版 Word 文档 (*.doc)"
        )
        if path:
            self.open_path(Path(path))

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if (
            len(urls) == 1
            and urls[0].isLocalFile()
            and Path(urls[0].toLocalFile()).suffix.lower() in (".docx", ".doc")
        ):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.open_path(Path(urls[0].toLocalFile()))

    def open_path(self, path, demo=False):
        if self.tour.isVisible():
            self.tour.stop()
        if self._opening or self._closing or self._exporting:
            self.message("当前文件正在处理，请稍后打开。")
            return
        path = Path(path)
        if path.suffix.lower() == ".doc":
            ans = QMessageBox.question(
                self,
                "转换旧版文件",
                "需要让本机 Office 打开这份 .doc 的只读副本，"
                "并临时转换为 .docx。转换可能改变旧格式的版面。请仅打开可信文件。\n\n继续转换吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._opening = True
        self._pdf_request = None
        self.proof_timer.stop()
        self.calc_timer.stop()
        self._buttons()
        self._set_status("正在建立只读工作副本…")
        self.progress.setValue(4)
        self._task(lambda _: create_source(path, self.workspace, demo), self._source_ready, self._open_failed)

    def _source_ready(self, source):
        if self._closing:
            return
        if source.snapshot.suffix == ".doc":
            worker = ProofProcess(self, source.folder, [source.snapshot], True)
            self._convert = worker
            worker.phase.connect(self._set_status)

            def done(paths, engine, err):
                self._convert = None
                worker.deleteLater()
                if self._closing:
                    self._finish_close()
                    return
                if err:
                    self._open_failed("旧版文档转换失败。" + err)
                    return
                source.snapshot = paths[0].replace(source.folder / "converted.docx")
                source.converted = True
                self._prepare(source)

            worker.finished.connect(done)
            worker.start()
        else:
            self._prepare(source)

    def _prepare(self, source):
        if self._closing:
            return
        # 在切换文稿时保留本次会话的方案，只重置逐段选择。练习文稿始终从科研模板开始。
        if self.source and not self.source.demo:
            self._save_draft()
            self._drafts[self.source.fingerprint] = deepcopy(self.state)
            if len(self._drafts) > 12:
                self._drafts.pop(next(iter(self._drafts)))
        if source.demo:
            state = State(preset())
        elif (
            source.fingerprint in self._drafts
            and self._drafts[source.fingerprint].profile.name in self.cfg.profiles
        ):
            state = deepcopy(self._drafts[source.fingerprint])
            source.restored = True
        elif (saved := self.cfg.recall(source)) is not None:
            state = saved
            source.restored = True
        elif self.source and self.source.demo and self.state.profile == preset():
            state = State(deepcopy(self.cfg.profiles.get(self.cfg.last, preset())))
        else:
            state = State(deepcopy(self.state.profile))
        dest = source.next_path()
        self._task(
            lambda progress: calculate(source, dest, state, progress),
            lambda pair: self._opened(source, state, pair),
            self._open_failed,
        )

    def _open_failed(self, err):
        if self._closing:
            return
        self._opening = False
        self.progress.setValue(0)
        self._buttons()
        self._set_status("未能打开文档，当前工作区已保留。" if self.result else "请打开一份 Word 文稿。")
        QMessageBox.warning(self, "打开文档失败", err)
        if not self.result and not self._closing and self.initial != ASSETS / "demo.docx":
            self.initial = ASSETS / "demo.docx"
            self.open_path(self.initial, True)
        elif self.result and self.result_key != self.state.key():
            self.calc_timer.start()

    def _opened(self, source, state, pair):
        if self._closing:
            return
        self._proof_queue = None
        self.proof_pool.close_idle()
        if self._active_proof:
            self._active_proof.cancel()
        self._opening = self._processing = self._pending = False
        self._requested = self._force_once = self._block_auto = False
        self.stage.reset()
        self.source = source
        self.result = None
        self.state = state
        self.history = History()
        self._selection = -1
        self.filename.setFixedWidth(min(465, self.filename.fontMetrics().horizontalAdvance(source.title) + 9))
        self.filename.setSizePolicy(SP.Preferred, SP.Preferred)
        self.filename.setMinimumWidth(54)
        self.filename.setText(source.title)
        self.filename.setToolTip("内置示例，未读取私人文档" if source.demo else str(source.original))
        self.demo_badge.setText("内置示例" if source.demo else "已转换")
        self.demo_badge.setVisible(source.demo or source.converted)
        self.setWindowTitle(f"{source.title}    —    {NAME}")
        self.inspector.bind_selection(None, {}, reset=True)
        self.inspector.load(state.profile)
        self.inspector.select("body", reveal=True)
        self.stage.intro.setVisible(bool(self.cfg.show_intro and source.demo and self.width() >= 880))
        self._apply_result(pair, first=True)
        if not source.demo:
            self.cfg.add_recent(source.original)
            self._save_settings()
            if source.restored:
                self.message("已恢复这份原稿上次的排版调整，可在打开菜单中重置。")
        self._clean_workspaces()

    def _clean_workspaces(self):
        if (
            self.proof_pool.hosts
            or self._active_proof
            or self._processing
            or self._opening
            or self._exporting
            or self._closing
        ):
            return
        if any(t.isRunning() for t in self.tasks):
            return
        for directory in self.workspace.glob("doc-*"):
            if self.source and directory == self.source.folder:
                continue
            if (
                directory.is_dir()
                and not directory.is_symlink()
                and directory.resolve().parent == self.workspace.resolve()
            ):
                shutil.rmtree(directory, ignore_errors=True)

    def _update(self, refresh=False):
        if self._closing:
            return
        if refresh:
            self.inspector.local_values = self.state.local.get(self._selection, {})
            self.inspector.load(self.state.profile)
        if self._pdf_request and self._pdf_request[1] != self.state.key():
            self._pdf_request = None
            self.message("版式已变化，已取消上一版的 PDF 导出。")
        self._block_auto = False
        self.proof_timer.stop()
        self._requested = False
        self._proof_queue = None
        if self.result:
            self.stage.invalidate()
            self._set_status("正在应用方案…")
            self.calc_timer.start()
        self._buttons()

    def _process(self):
        if not self.source or self._closing or self._opening:
            return
        if self._processing:
            self._pending = True
            return
        self._processing = True
        self._pending = False
        source, state = self.source, deepcopy(self.state)
        key = state.key()
        target = source.next_path()
        self._buttons()

        def finish(pair=None, error=None):
            if self._closing or source is not self.source:
                return
            self._processing = False
            self.progress.setValue(0)
            if key != self.state.key() or self._pending:
                if target.exists():
                    self._discard(target)
                self._pending = False
                self.calc_timer.stop()
                self._process()
                return
            if error:
                self._set_status("设置未应用。请检查参数后重试。", error)
                self.stage.status("当前版式无法生成", "warning", error)
                self.message(error)
                self._buttons()
                return
            self._apply_result(pair)

        self._task(
            lambda progress: calculate(source, target, state, progress), finish, lambda err: finish(error=err)
        )

    def _discard(self, path):
        if path in self._active_files or not self.source:
            return
        if path.parent == self.source.folder and path.name.startswith("typeset-") and path.suffix == ".docx":
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _apply_result(self, pair, first=False):
        old = self.result
        self.result, baked = pair
        self.result_key = self.state.key()
        self.progress.setValue(0)
        if not first and not self.source.demo:
            self.draft_timer.start()
        s = self.result.stats
        self.nav.assign(self.result, first)
        self.inspector.set_counts(self.result.blocks)
        revision = compare_results(old, self.result, self.applied_profile, self.state.profile.name)
        self.applied_profile = self.state.profile.name
        self.stage.assign(self.result.blocks, revision)
        self.changes.setText(f"{s['changed']} 项调整")
        self.review.setText(f"待核对 {s['review']} 项")
        self.review.setIcon(icon("alert" if s["review"] else "check", ORANGE if s["review"] else GREEN, 15))
        self._buttons()
        self._update_selection()
        if old and old.path != self.result.path:
            self._discard(old.path)
        source = self.source
        if baked:
            source.before_pdf = baked[0]
            source.proofs[self.result_key] = baked[1:]
        if source.before_pdf and self.result_key in source.proofs:
            after, engine = source.proofs[self.result_key]
            self._show_proof(
                source.before_pdf, after, engine, first or self._requested or not self.stage.views[0].doc
            )
        elif self.result.proof_block:
            self.stage.change_mode("details")
            self.stage.status("仅逐段对照", "warning", self.result.proof_block)
            if first:
                self.message(self.result.proof_block)
        elif self._requested:
            self._start_proof(True)
        elif self.cfg.auto and not self._block_auto:
            self.stage.status("准备 Word 分页", "loading")
            delay = 4200 if s["paragraphs"] >= 1200 else 1750
            self.proof_timer.start(120 if first else delay)
        else:
            self.stage.status("逐段预览已更新" if not self.stage.stale else "上次分页，点击刷新", "info")
        self._requested = False

    def _auto_proof(self):
        if self.cfg.auto and not self._block_auto:
            self._start_proof(False)

    def manual_proof(self):
        if self._opening or self._closing or not self.result:
            return
        self.proof_timer.stop()
        if self.result_key != self.state.key() or self._processing:
            self._requested = True
            if not self._processing:
                self.calc_timer.stop()
                self._process()
            return
        self._block_auto = False
        if self.stage.fresh and self.stage.stack.currentIndex() == 1:
            self.stage.change_mode(self.stage.layout_mode)
            return
        self._start_proof(True)

    def _start_proof(self, manual):
        if (
            not self.source
            or self._closing
            or self._opening
            or not self.result
            or self.result_key != self.state.key()
        ):
            return
        if self.result.proof_block:
            self.message(self.result.proof_block)
            return
        if self._active_proof:
            self._proof_queue = (self.source, self.result_key, manual)
            self.stage.status("等待更新分页", "loading")
            return
        source, key = self.source, self.result_key
        switch = manual or not self.stage.views[0].doc
        files = ([source.snapshot] if not source.before_pdf else []) + [self.result.path]
        self._active_files.update(files)
        worker = ProofProcess(self, source.folder, files)
        self._active_proof = worker
        self.stage.status("正在生成分页", "loading")

        def track(text):
            if self.source is source and key == self.state.key() and not worker.cancelled:
                self.stage.status(text, "loading")

        def done(paths, engine, error):
            self._active_files.difference_update(files)
            self._active_proof = None
            worker.deleteLater()
            if self._closing:
                self._finish_close()
                return
            if source is self.source:
                if not error:
                    if len(paths) == 2:
                        source.before_pdf = paths[0]
                    old = source.proofs.pop(key, None)
                    source.proofs[key] = (paths[-1], engine)
                    if key == self.state.key() == self.result_key:
                        self._show_proof(source.before_pdf, paths[-1], engine, switch)
                    self._purge_proofs(source, old)
                elif key == self.state.key() and not self._proof_queue:
                    self._pdf_request = None
                    if not self.stage.fresh:
                        self.stage.change_mode("details")
                    if error != "已取消":
                        self.stage.status("分页未完成", "warning", error)
                        self.message("未能完成分页。仍可逐段查看和导出 Word 副本。" if not manual else error[:150])
                    else:
                        self.stage.status("已取消分页", "info")
                if self.result.path != files[-1]:
                    self._discard(files[-1])
            pending = self._proof_queue
            self._proof_queue = None
            if pending and pending[0] is self.source and pending[1] == self.result_key == self.state.key():
                if not self.stage.fresh:
                    self._start_proof(pending[2])
            self._clean_workspaces()

        worker.phase.connect(track)
        worker.finished.connect(done)
        worker.start()

    def _purge_proofs(self, source, old):
        retired = [old] if old else []
        while len(source.proofs) > 3:
            key = next(iter(source.proofs))
            retired.append(source.proofs.pop(key))
        for p, engine in retired:
            if p.parent.parent == source.folder and p != self.stage.views[1].path:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass

    def _show_proof(self, before, after, engine, switch):
        try:
            self.stage.show_proof(before, after, engine, switch)
            if self._pdf_request:
                QTimer.singleShot(0, self._resume_pdf)
        except (ValueError, OSError) as exc:
            self._pdf_request = None
            self.stage.fresh = False
            self.stage.change_mode("details")
            self.stage.status("页面不可用", "warning", str(exc))
            self.message(str(exc))

    def _resume_pdf(self):
        pending, self._pdf_request = self._pdf_request, None
        if (
            not self._closing
            and pending
            and pending[0] is self.source
            and self.stage.fresh
            and pending[1] == self.state.key() == self.result_key
        ):
            self.export_file("pdf", pending[2])

    def cancel_proof(self):
        self._pdf_request = None
        self._block_auto = True
        self.proof_timer.stop()
        self._proof_queue = None
        self._requested = False
        if self._active_proof:
            self._active_proof.cancel()
        self.stage.status("已取消分页", "info")
        if not self.stage.fresh:
            self.stage.change_mode("details")

    def _edit(self, scope, key, value):
        if self._opening or self._closing:
            return
        owner = self.state.profile.settings if scope == "options" else self.state.profile.rules[scope]
        group = {"line_mode": "line", "before_unit": "before", "after_unit": "after"}.get(key, key)
        if scope != "options" and self.inspector.is_local() and self.inspector.local_id == self._selection:
            idx = self._selection
            self.history.checkpoint(self.state, (idx, scope, group))
            edits = self.state.local.setdefault(idx, {})
            if getattr(owner, key) == value:
                edits.pop(key, None)
                if not edits:
                    self.state.local.pop(idx, None)
            else:
                edits[key] = value
            if edits:
                for x, y in (("line", "line_mode"), ("before", "before_unit"), ("after", "after_unit")):
                    if key in (x, y) and (x in edits or y in edits):
                        edits.setdefault(x, getattr(owner, x))
                        edits.setdefault(y, getattr(owner, y))
                        if (edits[x], edits[y]) == (getattr(owner, x), getattr(owner, y)):
                            edits.pop(x)
                            edits.pop(y)
                if not edits:
                    self.state.local.pop(idx, None)
            self.inspector.local_values = edits
            self._update()
            return
        if getattr(owner, key) == value:
            return
        self.history.checkpoint(self.state, (scope, group))
        setattr(owner, key, value)
        self._update()

    def _step(self, backwards):
        if self._opening:
            return
        self.state = self.history.step(self.state, backwards)
        if self.state.profile.name in self.cfg.profiles:
            self.cfg.last = self.state.profile.name
        self._update(True)

    def _scheme(self, name):
        if name not in self.cfg.profiles or self._opening:
            return
        self.history.checkpoint(self.state)
        self.state.profile = deepcopy(self.cfg.profiles[name])
        self.cfg.last = name
        self._update(True)
        if str(name).startswith("旧版 · "):
            self.message("已载入旧版样式。自动插入题注和浮动图片重排不会随旧配置启用。")

    def _new_profile(self, p, save=True):
        name = self.cfg.unique(p.name)
        p.name = name
        self.cfg.custom[name] = deepcopy(p)
        self.inspector.set_schemes(self.cfg.profiles, self.cfg.custom)
        self._scheme(name)
        if save:
            self._save_settings()

    def _profile_action(self, key):
        if self._opening:
            return
        profile = self.state.profile
        if key == "library":
            dialog = ProfileLibrary(self, self.cfg, profile)
            picked = dialog.exec() == QDialog.DialogCode.Accepted
            choice = dialog.pick
            dialog.deleteLater()
            if picked and choice is None:
                self._profile_action("learn")
            elif picked and choice in self.cfg.profiles:
                if profile != self.cfg.profiles[choice]:
                    self._scheme(choice)
                else:
                    self.message("正在使用这套方案。可继续在右侧调整细节。")
            return
        if key == "black":
            self._black_text()
            return
        if key == "save":
            title = "方案名称（不包含逐段调整）" if self.state.local or self.state.kept else "方案名称"
            name, ok = QInputDialog.getText(self, "保存为新方案", title, text=self.cfg.unique(profile.name))
            if not ok:
                return
            if not name.strip() or len(name.strip()) > 50:
                self.message("请输入 1 至 50 个字符的名称。")
                return
            p = deepcopy(profile)
            p.name = name.strip()
            self._new_profile(p)
            self.message("已保存方案「" + p.name + "」。")
        elif key == "delete":
            if profile.name not in self.cfg.custom:
                return
            if (
                QMessageBox.question(
                    self,
                    "删除自定义方案",
                    f"删除「{profile.name}」？已导出的文稿不会受影响。",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                == QMessageBox.StandardButton.Yes
            ):
                del self.cfg.custom[profile.name]
                self.inspector.set_schemes(self.cfg.profiles, self.cfg.custom)
                self.state.profile = preset()
                self.history = History()
                self.cfg.last = DEFAULT
                self._update(True)
                self._save_settings()
        elif key == "reset":
            self._scheme(profile.name)
        elif key == "reset_rule":
            current = self.inspector.current
            self.history.checkpoint(self.state)
            if self.inspector.is_local():
                self.state.local.pop(self.inspector.local_id, None)
                self.inspector.local_values = {}
            else:
                profile.rules[current] = deepcopy(self.cfg.profiles[profile.name].rules[current])
            self._update(True)
        elif key == "export":
            path, _ = QFileDialog.getSaveFileName(
                self, "导出排版方案", profile.name + ".json", "排版方案 (*.json)"
            )
            if path:
                try:
                    if Path(path).suffix.lower() != ".json":
                        raise DocumentError("排版方案需保存为 .json 文件。")
                    atomic_output(
                        json.dumps(profile.data(), ensure_ascii=False, indent=2).encode("utf8"),
                        Path(path),
                        self.source.original if self.source else None,
                        overwrite=True,
                    )
                    self.message("方案已导出。")
                except Exception as exc:
                    QMessageBox.warning(self, "无法导出方案", str(exc))
        elif key == "import":
            path, _ = QFileDialog.getOpenFileName(self, "导入排版方案或旧版模板", "", "JSON 方案 (*.json)")
            if not path:
                return
            try:
                profiles = read_templates(Path(path))
                if not profiles:
                    raise ValueError("文件中没有可用方案。")
                for p in profiles:
                    p.name = self.cfg.unique(p.name)
                    self.cfg.custom[p.name] = p
                self.inspector.set_schemes(self.cfg.profiles, self.cfg.custom)
                self._scheme(profiles[0].name)
                self._save_settings()
                self.message(f"已导入 {len(profiles)} 个排版方案。")
            except Exception as exc:
                QMessageBox.warning(self, "导入方案失败", str(exc))
        elif key == "learn":
            path, _ = QFileDialog.getOpenFileName(self, "选择排版合格的 Word 样稿", "", "Word 文档 (*.docx)")
            if path:
                base = deepcopy(self.state.profile)
                self.inspector.import_button.setEnabled(False)
                self.message("正在识别样稿中的标题与正文格式…")

                current_source = self.source

                def complete(sample):
                    self.inspector.import_button.setEnabled(True)
                    if self._closing:
                        return
                    if current_source is not self.source or self._opening:
                        self.message("文稿已经切换，未应用上一次提取的样式。")
                        return
                    self.toast.hide()
                    dialog = SampleDialog(self, sample, base, self.cfg.unique(sample.profile.name))
                    try:
                        if dialog.exec() == QDialog.DialogCode.Accepted:
                            self._new_profile(dialog.selected_profile())
                            self.message("新方案已保存。可随时撤销当前文稿的版式切换。")
                    except ValueError as exc:
                        QMessageBox.warning(self, "无法保存样稿方案", str(exc))
                    finally:
                        dialog.deleteLater()

                def failed(err):
                    self.inspector.import_button.setEnabled(True)
                    if not self._closing:
                        QMessageBox.warning(self, "样稿读取失败", err)

                self._task(lambda _: sample_document(Path(path), base), complete, failed, False)

    def _choose(self, i, origin="nav"):
        if not self.result or self._closing or i >= len(self.result.blocks):
            return
        self._selection = i
        if origin != "nav" or i < 0:
            self.nav.choose(i)
        self.stage.select(i, origin)
        if i >= 0:
            b = self.result.blocks[i]
            if b.role in self.state.profile.rules:
                self.inspector.select(b.role, reveal=True)
            elif b.role in ("picture", "table"):
                self.inspector.show_tab("object")
        self._update_selection()

    def _selected_role(self, role):
        if self.result and self._selection >= 0 and self.result.blocks[self._selection].role != role:
            self._choose(-1)

    def _update_selection(self):
        if not self.result:
            return
        idx = self._selection
        self._footer_width()
        self.selection_bar.setVisible(idx >= 0)
        block = self.result.blocks[idx] if idx >= 0 else None
        self.inspector.bind_selection(block, self.state.local.get(idx, {}))
        stats = self.result.stats
        if idx < 0:
            name = "示例文稿" if self.source.demo else "原稿未修改"
            self._set_status(
                f"{name}    ·    {stats['paragraphs']} 段    ·    {stats['formulas']} 个公式    ·    内容校验通过",
                indicators(stats) + "\n单击文稿或左侧条目可定位，双击条目可校对。",
            )
            return
        b = self.result.blocks[idx]
        manual = self.state.overrides.get(idx)
        self._set_status(
            ("单独调整    ·    " if b.local else "")
            + f"{LABELS[b.role]}   ·   "
            + (b.review or b.outcome or b.reason),
            "\n".join(x for x in [b.display[:180], b.reason, b.review, b.outcome, "、".join(b.modified)] if x),
        )
        self.keep.setVisible(not b.locked)
        self.keep.setText("恢复自动" if idx in self.state.kept or manual else "保留原样")
        self.classify.setVisible(not b.locked and b.kind == "paragraph" and b.role != "picture")
        self.classify.clear()
        self.classify.addItem("自动 · " + LABELS[b.auto_role], "")
        for role in (
            "body",
            *HEADINGS,
            "title",
            "abstract_head",
            "abstract",
            "keywords",
            "figcap",
            "tabcap",
            "cell",
            "ref_head",
            "ref",
            "appendix",
        ):
            self.classify.addItem(LABELS[role], role)
        self.classify.choose(manual or "")

    def _reclassify(self, *_):
        self._classify([self._selection], self.classify.currentData())

    def _keep(self, ids, keep):
        if not self.result or self._opening:
            return
        self.history.checkpoint(self.state)
        for idx in ids:
            if not 0 <= idx < len(self.result.blocks) or self.result.blocks[idx].locked:
                continue
            if keep:
                self.state.kept.add(idx)
            else:
                self.state.kept.discard(idx)
                self.state.overrides.pop(idx, None)
                self.state.local.pop(idx, None)
        self._update()

    def _classify(self, ids, role):
        if not self.result or self._opening:
            return
        self.history.checkpoint(self.state)
        for idx in ids:
            if not 0 <= idx < len(self.result.blocks) or self.result.blocks[idx].locked:
                continue
            self.state.local.pop(idx, None)
            if role:
                self.state.overrides[idx] = role
            else:
                self.state.overrides.pop(idx, None)
            self.state.kept.discard(idx)
        if role:
            self.inspector.select(role, reveal=True)
        self._update()

    def _inspect(self, idx):
        if not self.result or idx < 0:
            return
        self._choose(idx)
        b = self.result.blocks[idx]
        d = BlockDialog(self, b, self.state)
        d.exec()
        command = d.command
        d.deleteLater()
        if command:
            if command[0] == "role":
                self._classify([idx], command[1])
            else:
                self._keep([idx], command[1])

    def _review(self):
        self._review_step(1)

    def _review_step(self, direction):
        if not self.result or self._opening:
            return
        if not self.result.review_count:
            self.message("当前没有待核对的项目。")
            return
        within = self.nav.segment.value() == "review"
        self._toggle_panel(0, True)
        self.nav.segment.set("review")
        self.nav._switch()
        rows = self.nav.model.rows
        if rows:
            if direction > 0:
                target = next((i for i in rows if within and i > self._selection), rows[0])
            else:
                target = next((i for i in reversed(rows) if within and i < self._selection), rows[-1])
            self._choose(target, "review")
            self.nav.view.setFocus()

    def _proof_info(self):
        if self.stage.fresh:
            return (self.stage.engine, *(v.num_pages for v in self.stage.views))
        return None

    def _audit(self):
        if not self.result:
            return
        d = QDialog(self)
        d.setMinimumWidth(480)
        d.setMaximumWidth(560)
        d.setWindowTitle("排版检查")
        layout = box(d, True, 22, 14)
        head = box(gap=8)
        head.addWidget(glyph("shield", GREEN, 23))
        head.addWidget(label("内容校验通过", "title"))
        head.addStretch()
        s = self.result.stats
        head.addWidget(
            label(f"耗时 {self.result.elapsed:.2f} 秒", "dimPill", "仅计算识别、排版与文档校验，不含 Word 分页。")
        )
        layout.addLayout(head)

        def note(text, kind="caption"):
            l = label(text, kind)
            l.setWordWrap(True)
            l.setMaximumWidth(491)
            layout.addWidget(l)

        note(indicators(s), "regular")
        layout.addWidget(line())
        note(f"已调整 {s['changed']} 项，变更 {s['margins']} 个分节的页边距，新增 {s['added']} 处题注。")
        note(
            f"已核对原有文字、公式、图形、域代码、书签及 {s['parts']} 个正文之外的包条目。"
            "这项检查针对文档内容和结构，仍需查看分页与图表的位置。"
        )
        proof = self._proof_info()
        if proof:
            note(f"{proof[0]} 预览　原稿 {proof[1]} 页　排版后 {proof[2]} 页", "bold")
        else:
            note("当前版式尚无有效分页，请在定稿前核对版面。", "amber")
        for info in self.result.notices + ([self.result.proof_block] if self.result.proof_block else []):
            note(info, "amber")
        if s["review"]:
            note(f"建议人工核对 {s['review']} 项。尚未确定的标题保留原样。", "amber")
        layout.addWidget(line())
        row = box(gap=8)
        save = button("导出排版清单", kind="flat")
        save.clicked.connect(lambda: (d.accept(), self.export_file("report")))
        row.addWidget(save)
        row.addStretch()
        if s["review"]:
            review = button("逐项核对", kind="flat")
            review.clicked.connect(lambda: (d.accept(), self._review()))
            row.addWidget(review)
        close = button("完成", kind="primary")
        close.clicked.connect(d.accept)
        row.addWidget(close)
        layout.addLayout(row)
        d.exec()
        d.deleteLater()

    def _black_text(self):
        updated = deepcopy(self.state)
        for rule in updated.profile.rules.values():
            if rule.enabled:
                rule.color = "000000"
        updated.profile.settings.black_lists = True
        for idx, values in updated.local.items():
            if self.result and 0 <= idx < len(self.result.blocks):
                role = self.result.blocks[idx].role
                rule = updated.profile.rules.get(role)
                if rule and values.get("enabled", rule.enabled):
                    if rule.color == "000000":
                        values.pop("color", None)
                    else:
                        values["color"] = "000000"
        updated.local = {k: v for k, v in updated.local.items() if v}
        if updated.key() == self.state.key():
            self.message("已启用的文字样式和普通列表均为黑色。图形、公式与保护内容沿用原稿。")
            return
        self.history.checkpoint(self.state)
        self.state = updated
        self._update(True)

    def _dismiss_intro(self):
        self.cfg.show_intro = False
        self.stage.intro.hide()
        self._save_settings()

    def _motion_changed(self, on):
        self.cfg.reduce_motion = on
        QApplication.instance().setProperty("reduceMotion", on)
        if on:
            self.stage.stop_pulse()
        self._save_settings()

    def _file_menu(self):
        m = QMenu(self)
        m.addAction("打开 Word 文稿…     Ctrl+O").triggered.connect(self.open_file)
        if self.source and not self.source.demo:
            m.addAction("重新读取原稿").triggered.connect(lambda: self.open_path(self.source.original))
            m.addAction("重置这份文稿的调整").triggered.connect(self._reset_document)
        m.addAction("打开内置研究样稿").triggered.connect(lambda: self.open_path(ASSETS / "demo.docx", True))
        if self.cfg.recent_enabled and self.cfg.recent:
            m.addSeparator()
            m.addAction("最近打开").setEnabled(False)
            for item in self.cfg.recent:
                path = Path(item)
                a = m.addAction(path.name.replace("&", "&&") + "    ·    " + path.parent.name.replace("&", "&&"))
                a.setToolTip(item)
                a.triggered.connect(lambda _, p=path: self.open_path(p))
            m.addAction("清空最近记录").triggered.connect(self._clear_recent)
        m.addSeparator()
        auto = m.addAction("自动生成本机分页预览")
        auto.setCheckable(True)
        auto.setChecked(self.cfg.auto)
        auto.triggered.connect(self._auto_changed)
        recent = m.addAction("记录最近打开的文件路径")
        recent.setCheckable(True)
        recent.setChecked(self.cfg.recent_enabled)
        recent.triggered.connect(self._recent_changed)
        remember = m.addAction("记住最近 10 份文稿的排版调整")
        remember.setCheckable(True)
        remember.setChecked(self.cfg.remember and self.cfg.recent_enabled)
        remember.setEnabled(self.cfg.recent_enabled)
        remember.triggered.connect(self._remember_changed)
        m.addSeparator()
        reduce = m.addAction("减少动态效果")
        reduce.setCheckable(True)
        reduce.setChecked(self.cfg.reduce_motion)
        reduce.triggered.connect(self._motion_changed)
        m.addAction("操作教程     Shift+F1").triggered.connect(self.tour.start)
        m.addAction("使用手册与快捷键    F1").triggered.connect(lambda: help_dialog(self))
        m.setToolTipsVisible(True)
        m.exec(self.open.mapToGlobal(self.open.rect().bottomLeft()))
        m.deleteLater()

    def _auto_changed(self, on):
        self.cfg.auto = on
        if on and not self.stage.fresh:
            self.manual_proof()
        elif not on and self.stage.busy:
            self.cancel_proof()
        self._save_settings()

    def _reset_document(self):
        self.history.checkpoint(self.state)
        self.state = State(deepcopy(self.cfg.profiles.get(self.state.profile.name, preset())))
        self._update(True)
        self.message("已恢复方案初始值，清除逐段调整。可撤销。")

    def _remember_changed(self, enabled):
        self.cfg.remember = enabled
        if not enabled:
            self.cfg.drafts.clear()
        else:
            self.cfg.remember_document(self.source, self.state)
        self._save_settings()

    def _clear_recent(self):
        self.cfg.drafts.clear()
        self.cfg.recent.clear()
        self._save_settings()

    def _recent_changed(self, on):
        self.cfg.recent_enabled = on
        if not on:
            self._clear_recent()
        else:
            self._save_settings()

    def _export_menu(self):
        m = QMenu(self)
        for key, text in (
            ("word", "排版后的 Word 副本…"),
            ("pdf", "排版后的 PDF…"),
            ("report", "排版清单（含摘录）…"),
            ("before", "原稿的 Word 副本…"),
        ):
            item = m.addAction(text)
            item.triggered.connect(lambda _, k=key: self.export_file(k))
        m.exec(self.export.mapToGlobal(self.export.rect().bottomLeft()))
        m.deleteLater()

    def export_file(self, kind="word", dest=None):
        if not self.result or not self.source or self._exporting or self._closing or self._opening:
            return
        # Enter/Tab commits editable combos and spin boxes before comparing the state.
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QComboBox, QAbstractSpinBox)):
            focus.clearFocus()
        if self.result_key != self.state.key() or self._processing:
            self.message("正在生成最新副本，请在排版完成后导出。")
            return
        if kind == "pdf" and not self.stage.fresh:
            if self.result.proof_block:
                self.message(self.result.proof_block)
            else:
                self._pdf_request = (self.source, self.result_key, dest)
                self.message("正在生成最新分页，完成后将继续导出 PDF。")
                if not self.stage.busy or self.proof_timer.isActive():
                    self.manual_proof()
            return
        formats = {
            "word": (".docx", "Word 文档"),
            "before": (".docx", "Word 原稿副本"),
            "report": (".html", "网页清单"),
            "pdf": (".pdf", "PDF 文档"),
        }
        ext, title = formats[kind]
        source, result, state = self.source, self.result, deepcopy(self.state)
        proof = self._proof_info()
        data = (
            self.stage.views[1].path
            if kind == "pdf"
            else source.snapshot
            if kind == "before"
            else result.path
            if kind == "word"
            else None
        )
        explicit = dest is not None
        if not explicit:
            proposed = source.export_default(ext)
            if kind == "before":
                proposed = proposed.with_name(Path(source.title).stem + "_原稿副本.docx")
            name, _ = QFileDialog.getSaveFileName(self, "另存为" + title, str(proposed), f"{title} (*{ext})")
            if not name:
                return
            dest = Path(name)
        dest = Path(dest).absolute()
        if dest.suffix.lower() != ext:
            self.message(f"请使用 {ext} 文件扩展名。")
            return
        if same_file(source.original, dest):
            self.message("当前路径是原稿。请选择其他文件名。")
            return
        if kind != "pdf":
            self._pdf_request = None
        if data:
            self._active_files.add(data)
        self._exporting = True
        self._buttons()
        self._set_status("正在核对原稿并导出…")

        def work(progress):
            if not source.demo:
                try:
                    if digest(source.original) != source.fingerprint:
                        raise DocumentError(
                            "打开后原稿已被其他程序修改。为避免导出过期内容，请从打开菜单重新读取原稿。"
                        )
                except FileNotFoundError:
                    raise DocumentError("找不到原稿，无法确认当前版本。请恢复文件路径后再导出。") from None
            payload = report_html(source, state, result, proof) if kind == "report" else data
            atomic_output(payload, dest, source.original, overwrite=not explicit)
            return dest

        def end(path=None, error=""):
            self._exporting = False
            self._active_files.discard(data)
            if self._closing:
                return
            self._buttons()
            self._update_selection()
            if error:
                QMessageBox.warning(self, "无法导出", error)
            else:
                self._latest_export = path
                self.message("已导出  " + path.name, True)

        self._task(work, end, lambda err: end(error=err), False)

    def _finish_close(self):
        if (
            self._closing
            and not self.tasks
            and not self._active_proof
            and not self._convert
            and not self.proof_pool.hosts
        ):
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if not self._closing:
            self._closing = True
            self.tour.stop()
            self.proof_timer.stop()
            self.calc_timer.stop()
            sizes = self.splitter.sizes()
            if all(sizes):
                self.cfg.sizes = sizes
            self.cfg.maximized = self.isMaximized()
            self.draft_timer.stop()
            if self.source and str(self.source.original) in self.cfg.recent and not self._opening:
                self.cfg.remember_document(self.source, self.state)
            self._save_settings()
            self._proof_queue = None
            self.proof_pool.shutdown()
            for task in list(self.tasks):
                if not self._exporting:
                    task.requestInterruption()
        if self.tasks or self._active_proof or self._convert or self.proof_pool.hosts:
            event.ignore()
            self._delayed_close = True
            self.hide()
            self._finish_close()
            return
        self.stage.close_docs()
        self.session.cleanup()
        event.accept()
        if self._delayed_close and QApplication.instance().quitOnLastWindowClosed():
            QTimer.singleShot(0, QApplication.instance().quit)


def run(argv=None):
    argv = argv if argv is not None else sys.argv
    import ctypes

    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ZhangXu.Studio.Word5")
        except Exception:
            pass
    app = QApplication(argv)
    app.setApplicationName(NAME)
    app.setApplicationVersion(VERSION)
    init_ui(app)
    initial = next((s for s in argv[1:] if s.lower().endswith((".docx", ".doc"))), None)
    window = Studio(initial)
    area = app.primaryScreen().availableGeometry()
    window.resize(min(window.width(), area.width() - 36), min(window.height(), area.height() - 60))
    if window.cfg.maximized:
        window.showMaximized()
    else:
        window.show()
    return app.exec()
