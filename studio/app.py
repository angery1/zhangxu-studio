"""章序 Studio 入口。预览与交付共享同一份经过校验的 DOCX。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, replace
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
    QStackedWidget,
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

from .themes import skin, apply_theme, THEMES
from . import NAME, VERSION
from .coach import Tour
from .polish import EndingDialog
from .changes import compare_results
from .references import page_index, synced_copy
from .proofstore import ProofStore
from .library import ProfileLibrary
from .analysis import sample_document
from .recognition import inspect_source
from .intake import Intake
from .sampling import SampleDialog
from .docxio import DocumentError, digest, atomic_output, same_file
from .presets import LABELS, HEADINGS, DEFAULT, ENGINEERING, ENGINEERING_MATH, preset, read_templates
from .session import (
    Settings,
    State,
    Task,
    History,
    create_source,
    calculate,
    exercise_pdf,
    ProofProcess,
    ProofPool,
)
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
from .review import AuditDialog, BlockDialog, help_dialog, report_html, indicators


class Studio(QMainWindow):
    def __init__(self, initial=None, settings=None):
        super().__init__()
        self.cfg = settings or Settings()
        apply_theme(QApplication.instance(), self.cfg.theme)
        self.updates = None
        self._reading_numbers = False
        QApplication.instance().setProperty("reduceMotion", self.cfg.reduce_motion)
        self.setWindowTitle(NAME + "  ·  Word 智能排版")
        self.setAcceptDrops(True)
        self.setMinimumSize(800, 546)
        self.resize(1420, 860)
        self.session = tempfile.TemporaryDirectory(prefix="ZhangXu-", ignore_cleanup_errors=True)
        self.workspace = Path(self.session.name)
        self.proof_store = ProofStore(self.workspace)
        self._prefetch = None
        self._checking_pages = None
        self.source = None
        self.result = None
        self.result_key = ""
        self.compared = set()
        self.applied_profile = ""
        self.state = State(deepcopy(self.cfg.profiles[self.cfg.last]))
        self.history = History()
        self.tasks = set()
        self._processing = False
        self._pending = False
        self.intake = None
        self._bindings = []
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
        self.initial = Path(initial).absolute() if initial else ASSETS / "demo.docx"
        QTimer.singleShot(0, self._first_open)
        if getattr(sys, "frozen", False) or self.cfg.update_mode != "manual":
            QTimer.singleShot(1800, self._updates_start)

    def _update_indicator(self, phase):
        fresh = phase in ("available", "ready", "loading")
        self.update_btn.setIcon(icon("download", A if fresh else "#626771", 17))
        skin(self.update_btn, "background:#E5F0FF;color:#0769DB;padding:0 3px;" if fresh else "")
        self.update_btn.setToolTip(
            "新版已就绪，退出后安装"
            if phase == "ready"
            else "有可用更新"
            if fresh
            else "检查更新与自动更新设置    Ctrl+U"
        )
        self._size_header()

    def _updater(self):
        if self.updates is None:
            from .updates import Updates

            self.updates = Updates(self)
        return self.updates

    def _updates_start(self):
        if self._closing:
            return
        if getattr(sys, "frozen", False):
            folder = Path(sys.executable).parent
            if folder.name == NAME and next(folder.parent.glob(".zhangxu-update-*"), None):
                from .installer import collect

                def report(messages):
                    if messages and not self._closing:
                        self.message(messages[0])

                self._task(lambda _: collect(folder), report, lambda _: None, False)
        if self.cfg.update_mode != "manual" and (not self.updates or not self.updates.task):
            self._updater().automatic()

    def _check_update(self):
        if not self._closing:
            self._updater().open()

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
            right = 296 if self.width() >= 1300 else 269
            left = 264 if self.width() >= 1330 else 232
            self.splitter.setSizes([left, max(425, self.width() - left - right - 2), right])
        self.open_path(
            self.initial,
            self.initial in (ASSETS / "demo.docx", ASSETS / "exercise.docx", ASSETS / "renumber.docx"),
        )
        if self.cfg.warnings:
            QTimer.singleShot(800, lambda: self.message(self.cfg.warnings[0]))

    def _build(self):
        central = setname(QWidget(), "panel")
        self.screen_stack = QStackedWidget()
        self.screen_stack.addWidget(central)
        self.setCentralWidget(self.screen_stack)
        layout = box(central, True)
        bar = setname(QWidget(), "top")
        bar.setFixedHeight(66)
        hd = box(bar, margin=(18, 0, 18, 0), gap=12)
        self.leading = QWidget()
        dock = box(self.leading, gap=7)
        self.brand = glyph("logo", size=34)
        self.brand.setToolTip("章序 Studio " + VERSION)
        dock.addWidget(self.brand)
        self.wordmark = label("章序 Studio", "brand")
        dock.addWidget(self.wordmark)
        dock.addSpacing(8)
        self.open = button(
            " 打开文档", "folder", "打开文件，或拖放一份 Word 文稿  Ctrl+O", "open", 17, "#323940"
        )
        self.open_arrow = button("", "down", "最近使用、打开示例与偏好设置", "openMore", 15, width=27)
        open_group = box()
        open_group.addWidget(self.open)
        open_group.addWidget(self.open_arrow)
        dock.addLayout(open_group)
        dock.addSpacing(4)
        self.undo = button("", "undo", "撤销  Ctrl+Z", width=28)
        self.redo = button("", "redo", "重做  Ctrl+Y", width=28)
        dock.addWidget(self.undo)
        dock.addWidget(self.redo)
        self.numbers_btn = button(
            " 重排编号", "numbers", "重排图、表与公式编号，同步引用    Ctrl+6", "ghost", 17, A
        )
        self.numbers_btn.clicked.connect(self._numbers)
        dock.addWidget(self.numbers_btn)
        dock.addStretch()
        hd.addWidget(self.leading)
        document_title = box(vertical=True, gap=3)
        document_title.addStretch()
        self.filename = ElidedLabel("准备文档", "document", middle=True)
        self.filename.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.filename.setMinimumWidth(54)
        document_title.addWidget(self.filename)
        sub = box(gap=6)
        sub.addStretch()
        self.doc_glyph = glyph("word", A, 14)
        sub.addWidget(self.doc_glyph)
        self.demo_badge = label("内置示例", "small", "这是可操作的练习稿。打开文件或将文稿拖入窗口即可替换。")
        sub.addWidget(self.demo_badge)
        self.subtitle = ElidedLabel("正在分析…", "small")
        self.subtitle.setFixedWidth(70)
        sub.addWidget(self.subtitle)
        sub.addStretch()
        document_title.addLayout(sub)
        document_title.addStretch()
        hd.addLayout(document_title, 1)
        self.trailing = QWidget()
        commands = box(self.trailing, gap=14)
        commands.addStretch()
        self.help = button(" 操作教程", "read", "逐步操作教程  Shift+F1，使用手册  F1", "ghost", 17)
        skin(self.help, "QPushButton{padding:0 7px;color:#3E444E;}")
        self.analyze_button = button(
            " 全文识别", "spark", "回到全文识别，核对标题和图形用途  Ctrl+R", "ghost", 16, A
        )
        self.analyze_button.clicked.connect(self.revisit)
        commands.addWidget(self.analyze_button)
        commands.addWidget(self.help)
        self.appearance_btn = button("", "palette", "工作台外观    Ctrl+Shift+T", "ghost", 18, width=29)
        self.appearance_btn.clicked.connect(self._appearance)
        commands.addWidget(self.appearance_btn)
        self.update_btn = button(" 检查更新", "download", "检查更新与自动更新设置    Ctrl+U", "ghost", 17)
        self.update_btn.clicked.connect(self._check_update)
        commands.addWidget(self.update_btn)
        export_group = box()
        self.export = button(" 导出副本", "export", "另存为新 Word 文稿  Ctrl+S", "primary", 17)
        self.export.setProperty("split", True)
        self.export_arrow = button(
            "", "down", "导出 PDF、排版清单或原稿副本", "primaryArrow", 16, "#FFFFFF", 30
        )
        export_group.addWidget(self.export)
        export_group.addWidget(self.export_arrow)
        commands.addLayout(export_group)
        hd.addWidget(self.trailing)
        self._size_header()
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
        self.bottom.setFixedHeight(42)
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
        self.compare_btn = button(
            "聚焦校对", "compare", "按改动核对局部、整页或文字    Ctrl+7", "link", 16, A
        )
        self.compare_btn.clicked.connect(self._compare)
        self.changes = button("调整 0 项", "changes", "逐段核对所有改动", "link", 16, A)
        self.review = button("待核对 0 项", "alert", "下一项 F6，上一项 Shift+F6", "type", 15, ORANGE)
        self.audit = button("检查结果", "shield", "检查文件结构和排版结果", "type", 15, GREEN)
        self.check_sep = line(True)
        self.ending_button = button("段尾孤字", "text", "检查实际排版页的段尾孤字  F7", "link", 15, A)
        self.ending_button.clicked.connect(self._short_lines)
        self.ending_button.hide()
        foot.addWidget(self.ending_button)
        foot.addWidget(self.compare_btn)
        foot.addWidget(self.changes)
        foot.addWidget(self.review)
        foot.addWidget(self.check_sep)
        foot.addWidget(self.audit)
        layout.addWidget(self.bottom)
        self.toast = setname(QFrame(central), "toast")
        self.toast.setStyleSheet(
            "QFrame#toast{background:#222327;border:1px solid #23262B;border-radius:11px;}"
            "QLabel {color:#FFFFFF;font-size:13px;} QPushButton{color:#BADCFF;font-weight:600;}"
            "QPushButton:hover{background:#393B40;}"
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
        self.stage.practice.clicked.connect(self.open_practice)
        self.stage.practice_numbers.clicked.connect(self.open_number_lab)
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
        self.stage.position_changed.connect(self._page_changed)
        self.stage.indexed.connect(self._page_changed)
        self.nav.browser.requested.connect(self._browse_page)
        self.nav.segment.changed.connect(lambda _key: self._page_changed())
        self.nav.browser.generate.connect(self.manual_proof)
        self.nav.browser.notify.connect(self.message)
        self.nav.chosen.connect(lambda i: self._choose(i, "nav"))
        self.nav.inspect.connect(self._inspect)
        self.nav.keep_requested.connect(self._keep)
        self.nav.classify_requested.connect(self._classify)
        self.nav.style_requested.connect(self._styles)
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
            ("Ctrl+R", self.revisit),
            ("Ctrl+N", lambda: self._profile_action("wizard")),
            ("Alt+Up", lambda: self.stage.step_change(-1)),
            ("Alt+Down", lambda: self.stage.step_change(1)),
            ("Ctrl+S", lambda: self.export_file("word")),
            ("Ctrl+Shift+S", lambda: self._profile_action("save")),
            ("Ctrl+F", self.find),
            ("Ctrl+G", self.stage.focus_page),
            ("Ctrl+3", self._pages),
            ("Ctrl+4", lambda: self._compare_objects("math")),
            ("Ctrl+5", lambda: self._compare_objects("gallery")),
            ("Ctrl+6", self._numbers),
            ("Ctrl+7", self._compare),
            ("Ctrl+Shift+T", self._appearance),
            ("Ctrl+Return", self._confirm_page),
            ("Ctrl+Enter", self._confirm_page),
            ("Alt+Left", self.stage.go_back),
            ("Alt+Right", self.stage.go_forward),
            ("Ctrl+Z", lambda: self._step(True)),
            ("Ctrl+Y", lambda: self._step(False)),
            ("Ctrl+Shift+Z", lambda: self._step(False)),
            ("Ctrl+1", lambda: self._toggle_panel(0)),
            ("Ctrl+2", lambda: self._toggle_panel(1)),
            ("F11", self.focus_view),
            ("F5", self.manual_proof),
            ("Ctrl+F5", lambda: self.manual_proof(True)),
            ("F6", self._review),
            ("F7", self._short_lines),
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
            ("Ctrl+J", self._styles),
            ("Ctrl+U", self._check_update),
            ("Escape", self._escape),
        ]
        for key, fn in binds:
            self._bindings.append(QShortcut(QKeySequence(key), self, activated=fn))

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
            self._size_header()
            if self.width() < 1000 and not (self.nav.isHidden() or self.inspector.isHidden()):
                self._toggle_panel(0, False)
            self._footer_width()
            if self.toast.isVisible():
                self._toast_position()

    def _size_header(self):
        flag = bool(self.updates and self.updates.phase in ("loading", "ready", "available"))
        expanded = self.width() >= 1190 or 940 <= self.width() < 1080
        wide = self.width() >= 1080
        full = self.width() >= 1260
        side = (
            472
            if full
            else 457
            if expanded and wide
            else 411
            if wide
            else 354
            if self.width() >= 940
            else 295
        )
        self._header_room = max(64, self.width() - side * 2 - 60)
        self._subtitle()
        signature = (wide, full, expanded, self.width() >= 950, flag, bool(self.state.numbering))
        if signature == getattr(self, "_header_layout", None):
            return
        self._header_layout = signature
        self.wordmark.setVisible(wide)
        self.analyze_button.setText(" 全文识别" if wide else "")
        self.analyze_button.setFixedWidth(85 if wide else 29)
        self.help.setText(" 操作教程" if self.width() >= 950 else "")
        self.help.setFixedWidth(92 if self.width() >= 950 else 30)
        self.update_btn.setText(
            (
                " 软件更新"
                if self.updates and self.updates.phase in ("loading", "ready", "available")
                else " 检查更新"
            )
            if full
            else ""
        )
        self.update_btn.setFixedWidth(84 if full else 27)
        self.trailing.layout().setSpacing(8 if wide else 6)
        self.numbers_btn.setText((" 核对编号" if self.state.numbering else " 重排编号") if expanded else "")
        self.numbers_btn.setFixedWidth(87 if expanded else 28)
        self.leading.setFixedWidth(side)
        self.trailing.setFixedWidth(side)

    def _subtitle(self):
        if not (self.result and self.source):
            return
        before, after = self.stage.views
        if self.stage.fresh:
            info = f"原稿 {before.num_pages} 页   →   排版后 {after.num_pages} 页"
        elif self.stage.stale:
            info = "版式已修改  ·  等待分页"
        else:
            info = f"{self.result.stats['paragraphs']:,} 段   ·   {self.result.stats['headings']} 个标题"
        room = self._header_room
        badge = (self.source.demo or self.source.converted) and room >= 191
        self.demo_badge.setVisible(badge)
        room -= 33 + (self.demo_badge.sizeHint().width() + 6 if badge else 0)
        metrics = self.subtitle.fontMetrics()
        prefix = "  /  " if badge else ""
        full = prefix + info
        if metrics.horizontalAdvance(full) > room:
            if self.stage.fresh:
                info = f"{before.num_pages} → {after.num_pages} 页"
            elif self.stage.stale:
                info = "待分页"
            else:
                info = f"{self.result.stats['paragraphs']:,} 段"
        text = prefix + info
        width = max(25, min(room, metrics.horizontalAdvance(text) + 3))
        if self.subtitle.width() != width:
            self.subtitle.setFixedWidth(width)
        if self.subtitle.full_text != text:
            self.subtitle.setText(text)
        self.subtitle.setToolTip(full)

    def _footer_width(self):
        compact = self.width() < 1170 and self._selection >= 0
        self.ending_button.setVisible(bool(self._endings()) and (not compact or self.width() >= 1050))
        self.audit.setVisible(not compact and self.width() >= 930)
        self.check_sep.setVisible(not compact and self.width() >= 930)
        self.changes.setVisible(self.width() >= 965 or self._selection < 0)
        self.compare_btn.setVisible(self.width() >= (1220 if self._selection >= 0 else 890))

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

    def _page_changed(self):
        self._subtitle()
        stage = self.stage
        after = stage.active == 1
        if self.nav.segment.value() == "pages" and stage.layout_mode == "split":
            after = True
        if stage.fresh:
            self.nav.browser.observe_proof(stage.views[1].path)
        self.nav.browser.parked = stage.stack.currentIndex() == 1
        reading = stage.details.reading() if self.nav.browser.parked else None
        self.nav.update_position(stage.views[int(after)], after, stage.fresh, reading)
        count = len(self._endings())
        if count != getattr(self, "_short_count", -1):
            self._short_count = count
            self.ending_button.setText(f" 段尾孤字 {count}")
            self._footer_width()

    def _endings(self):
        if not self.result or not self.stage.fresh or self.stage.views[1].index_timer.isActive():
            return {}
        return self.stage.views[1].anchor.short_lines

    def _short_lines(self):
        if self._opening or self._closing or not self.result:
            return
        if not self.stage.fresh:
            self.message("先按 F5 生成当前分页，再按 F7 检查段尾孤字。")
            return
        if self.stage.views[1].index_timer.isActive():
            self.message("页面仍在定位，请稍后检查。")
            return
        if not self._endings():
            self.message("未发现可定位的正文段尾孤字。")
            return
        source, key, proof = self.source, self.result_key, self.stage.views[1].path
        dialog = EndingDialog(self, self.result.blocks, self._endings())
        try:
            ok = dialog.exec()
            if source is not self.source or key != self.state.key() or proof != self.stage.views[1].path:
                return
            if dialog.jump is not None:
                if self.stage.layout_mode == "before" or self.stage.stack.currentIndex() == 1:
                    self.stage.change_mode("after")
                self._choose(dialog.jump, "revision")
            if not ok:
                return
            ids = dialog.picked()
            value = -dialog.amount.currentData()
            todo = [
                i
                for i in ids
                if i in self._endings() and self.result.blocks[i].target.get("tracking") != value
            ]
            if not todo:
                self.message("这些段落已使用相同字距。可改用其他字距，或保留本次版式。")
                return
            self.history.checkpoint(self.state)
            for idx in todo:
                self.state.local.setdefault(idx, {})["tracking"] = value
            self._choose(-1)
            self._update()
            self._requested = True
        finally:
            dialog.deleteLater()

    def _pages(self):
        self._toggle_panel(0, True)
        self.nav.segment.set("pages")
        self.nav._switch()
        self._page_changed()
        self.nav.browser.view.setFocus()

    def _compare_objects(self, key):
        if not self.result or self._opening or self._closing:
            return
        from .stage import includes

        if not any(includes(b, key) for b in self.result.blocks):
            self.message("未识别到公式。" if key == "math" else "未识别到独立插图或数据表。")
            return
        if self._selection >= 0 and not includes(self.result.blocks[self._selection], key):
            self._choose(-1)
        self.stage.show_changes("all", key)
        # 直接聚焦列表会让 Qt 擅自选中第一个对象，改变当前编辑目标。
        self.stage.details.category.setFocus()

    def _confirm_page(self):
        if self.stage.stack.currentIndex() == 0 and self.stage.fresh and self.nav.browser.isVisible():
            self.nav.browser.confirm()

    def _browse_page(self, index):
        if self.stage.stack.currentIndex() == 1:
            self.stage.change_mode(self.stage.layout_mode)
        if self._selection >= 0:
            self._choose(-1)
        if self.stage.layout_mode == "split":
            self.stage.active = 1
        self.stage.go(index)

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
            metrics.horizontalAdvance(self.toast_text.text())
            + 80
            + (148 if self.toast_action.isVisible() else 0)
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
        stale = bool(ready and self.result.stats.get("numbering_invalid"))
        self.export.setEnabled(current and not stale and not self._exporting)
        self.export_arrow.setEnabled(current and not stale and not self._exporting)
        self.numbers_btn.setEnabled(current and not self._exporting and not self._reading_numbers)
        self.numbers_btn.setToolTip(
            "请重新核对已有编号方案    Ctrl+6" if stale else "重排图、表与公式编号，同步引用    Ctrl+6"
        )
        skin(
            self.numbers_btn,
            "background:#FFF1D9;color:#995514;"
            if stale
            else "background:#E5F0FF;color:#0769DB;"
            if self.state.numbering
            else "",
        )
        self._size_header()
        self.undo.setEnabled(bool(self.history.undo) and not self._opening)
        self.redo.setEnabled(bool(self.history.redo) and not self._opening)
        self.open.setEnabled(not self._opening)
        self.open_arrow.setEnabled(not self._opening)
        self.inspect.setEnabled(ready)
        self.analyze_button.setEnabled(ready and current and not self._exporting)
        self.review.setVisible(bool(self.result and self.result.stats["review"]))
        self.review.setEnabled(ready and self.result.stats["review"] > 0)
        self.audit.setEnabled(current)
        self.compare_btn.setEnabled(bool(current and self.result.stats["changed"] and not stale))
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
            if self.intake:
                QMessageBox.warning(self.intake, "暂时无法保存", "所做更改仅对本次会话生效。\n" + str(exc))
            else:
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
            self,
            "打开 Word 文稿",
            start,
            "Word 文稿 (*.docx *.doc);;Word 文档 (*.docx);;旧版 Word 文档 (*.doc)",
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

    def _pause_index(self, paused):
        for view in self.stage.views:
            view.pause_index(paused)

    def open_number_lab(self):
        self.open_path(ASSETS / "renumber.docx", True)

    def open_practice(self):
        self.open_path(ASSETS / "exercise.docx", True)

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
        self._pause_index(True)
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
                source.before_key = digest(source.snapshot)
                self._prepare(source)

            worker.finished.connect(done)
            worker.start()
        else:
            self._prepare(source)

    def _prepare(self, source):
        if self._closing:
            return
        # 切换文稿时保留本次会话方案，内置样稿和混排练习分别从对应的预设开始。
        if self.source and not self.source.demo:
            self._save_draft()
            self._drafts[self.source.fingerprint] = deepcopy(self.state)
            if len(self._drafts) > 12:
                self._drafts.pop(next(iter(self._drafts)))
        if source.exercise:
            state = State(preset(ENGINEERING_MATH if source.number_lab else ENGINEERING))
            source.before_pdf = exercise_pdf(source)
            if source.before_pdf:
                source.before_engine = "Word"
        elif source.demo:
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
        if not source.demo or source.exercise:
            self._scan(source, state)
            return
        self._format_opening(source, state)

    def _scan(self, source, state):
        if self.source and self.source.before_key == source.before_key and self.source.reusable:
            source.plan = self.source.plan
        self._task(
            lambda progress: inspect_source(source, state, progress),
            lambda book: self._intake_ready(source, book),
            self._open_failed,
        )

    def revisit(self, checked=False, *, reset=False, proposed=None):
        if self._closing or self._opening or not self.source or not self.analyze_button.isEnabled():
            return
        self.tour.stop()
        self._opening = True
        self._pause_index(True)
        self.proof_timer.stop()
        self._buttons()
        self._set_status("正在核对原稿结构…")
        state = (
            State(deepcopy(self.cfg.profiles.get(self.state.profile.name, preset())))
            if reset
            else deepcopy(self.state)
        )
        self._scan(self.source, proposed if proposed is not None else state)

    def _intake_ready(self, source, book):
        if self._closing:
            return
        self.toast.hide()
        page = Intake(source, book)
        self.intake = page
        self._intake_profiles()
        page.accepted.connect(self._authorize)
        page.cancelled.connect(self._dismiss_intake)
        page.wizard.connect(self._wizard)
        page.update_btn.clicked.connect(self._check_update)
        page.request_preview.connect(lambda: self._prepare_original(page, True))
        self.screen_stack.addWidget(page)
        self.screen_stack.setCurrentWidget(page)
        self.setWindowTitle(f"全文识别   ·   {source.title}    —    {NAME}")
        for key in self._bindings:
            key.setEnabled(False)
        self._prepare_original(page)

    def _prepare_original(self, page, manual=False):
        """只处理已通过包检查的原稿。排版副本在确认之前不存在。"""
        source = page.source
        if source.before_pdf:
            page.preview_status()
            return
        if source.demo or page.book.proof_block:
            page.preview_status(page.book.proof_block)
            return
        cached = self.proof_store.get(source.before_key, source.folder) if source.reusable else None
        if cached:
            source.before_pdf, source.before_engine = cached
            page.preview_status()
            if manual:
                page.open_original()
            return
        if (
            (not manual and (not self.cfg.auto or source is self.source))
            or self._active_proof
            or self._convert
        ):
            page.preview_status("只生成当前原稿的只读分页    Ctrl+P", available=True)
            if manual:
                page.keys.setText("另一份文稿正在分页，请稍后再试。")
                page.feedback.start()
            return
        try:
            worker = ProofProcess(self, source.folder, [source.snapshot])
            (worker.root / "original").touch()
            (worker.root / "count").touch()
        except OSError:
            page.preview_status("原稿暂时无法分页，请重试。", available=True)
            return
        self._active_proof = worker
        self._prefetch = source
        page.preview_status("正在准备原稿分页", True)

        def count(idx, n):
            if self._closing or worker.cancelled:
                return
            source.early_pages = n
            if self.intake is page:
                page.preview_status(f"原稿 {n} 页，正在生成预览", True)
            elif self.source is source and not self.stage.fresh and self.stage.busy:
                self.stage.status(f"原稿 {n} 页 · 正在生成预览", "loading")

        def finish(paths, engine, error):
            self._active_proof = self._prefetch = None
            worker.deleteLater()
            if self._closing:
                self._finish_close()
                return
            if self.intake is page or self.source is source:
                if not error:
                    source.before_pdf, source.before_engine = paths[0], engine
                    source.original_error = ""
                    if source.reusable:
                        self.proof_store.put(source.before_key, paths[0], engine)
                elif not worker.cancelled:
                    source.original_error = error
                if self.intake is page:
                    page.preview_status(error, available=bool(error))
                    if manual:
                        if error:
                            page.keys.setText("无法预览原稿。" + error)
                            page.feedback.start()
                        elif not page.busy and not QApplication.activeModalWidget():
                            QTimer.singleShot(
                                0,
                                lambda: (
                                    page.open_original()
                                    if self.intake is page and not self._closing
                                    else None
                                ),
                            )
            self._drain_proofs()

        worker.counted.connect(count)
        worker.finished.connect(finish)
        worker.start()

    def _drain_proofs(self):
        pending, self._proof_queue = self._proof_queue, None
        if pending and pending[0] is self.source and pending[1] == self.result_key == self.state.key():
            if not self.stage.fresh or self._force_once:
                self._start_proof(pending[2])
        self._clean_workspaces()

    def _intake_profiles(self):
        page = self.intake
        if not page:
            return
        current = page.book.state.profile
        page.profile.clear()
        if self.cfg.profiles.get(current.name) != current:
            page.profile.addItem("当前调整 · " + current.name, "")
        for name in self.cfg.profiles:
            page.profile.addItem(name, name)
        if self.cfg.profiles.get(current.name) == current:
            page.profile.choose(current.name)

    def _leave_intake(self):
        page, self.intake = self.intake, None
        if page is not None:
            self.screen_stack.setCurrentIndex(0)
            self.screen_stack.removeWidget(page)
            page.deleteLater()
            for key in self._bindings:
                key.setEnabled(True)

    def _dismiss_intake(self):
        if not self.intake or self.intake.busy or self._closing:
            return
        if self._prefetch is self.intake.source and self._active_proof:
            self._active_proof.cancel()
            self._proof_queue = None
        self._leave_intake()
        self._opening = False
        self._pause_index(False)
        self.progress.setValue(0)
        self._buttons()
        if self.source:
            self.setWindowTitle(f"{self.source.title}    —    {NAME}")
            self._update_selection()
            if self.state.key() != self.result_key:
                self.calc_timer.start()
            elif self.cfg.auto and not self.stage.fresh and not self._active_proof and not self._block_auto:
                self.proof_timer.start(150)
        else:
            self.initial = ASSETS / "demo.docx"
            self.open_path(self.initial, True)
        self._clean_workspaces()

    def _authorize(self):
        page = self.intake
        if not page or page.busy or self._closing or page.book.pending:
            return
        state = page.book.confirmed()
        name = page.profile.currentData()
        if name in self.cfg.profiles:
            state.profile = deepcopy(self.cfg.profiles[name])
        source = page.source
        if source is self.source:
            self._leave_intake()
            self._opening = False
            self._pause_index(False)
            self.setWindowTitle(f"{source.title}    —    {NAME}")
            if state.key() != self.state.key():
                self.history.checkpoint(self.state)
                self.state = state
                self.cfg.last = state.profile.name
                self._update(True)
            else:
                self._buttons()
                self._update_selection()
                if self.cfg.auto and not self.stage.fresh and not self._active_proof and not self._block_auto:
                    self.proof_timer.start(100)
            return
        page.busy = True
        page.state.setText("正在排版并核对内容…")
        page.note.setText("原稿保持不变，完成后自动进入排版工作台。")
        page.setEnabled(False)
        self._format_opening(source, state)

    def _format_opening(self, source, state):
        dest = source.next_path()
        previous = None
        if self.source and self.result and self.source.reusable and not self.source.demo:
            previous = (self.source.before_key, self.result_key, self.result)

        def fail(error):
            if self.intake and not self._closing:
                self.intake.busy = False
                self.intake.setEnabled(True)
                self.intake.refresh()
                QMessageBox.warning(self, "未能完成排版", error)
            else:
                self._open_failed(error)

        self._task(
            lambda progress: calculate(source, dest, state, progress, previous=previous),
            lambda pair: self._opened(source, state, pair),
            fail,
        )

    def _wizard(self):
        from .wizard import create_profile

        page = self.intake
        current = page.book.state.profile if page else self.state.profile
        if page and page.profile.currentData() in self.cfg.profiles:
            current = self.cfg.profiles[page.profile.currentData()]
        profile = create_profile(self, current, self.cfg)
        if profile is None:
            return
        if page:
            self.cfg.custom[profile.name] = profile
            self.inspector.set_schemes(self.cfg.profiles, self.cfg.custom)
            self._intake_profiles()
            page.profile.choose(profile.name)
            self._save_settings()
        else:
            self._new_profile(profile)

    def _open_failed(self, err):
        if self._closing:
            return
        self._opening = False
        self._pause_index(False)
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
        self._leave_intake()
        if not source.demo and state.profile.name in self.cfg.profiles:
            self.cfg.last = state.profile.name
        self._proof_queue = None
        if self.proof_pool.idle and self.proof_pool.idle[1].parent != source.folder:
            self.proof_pool.close_idle()
        if self._active_proof and self._prefetch is not source:
            self._active_proof.cancel()
        self._opening = self._processing = self._pending = False
        self._requested = self._force_once = self._block_auto = False
        indexes = None
        if self.result and self.stage.fresh and pair[0].blocks is self.result.blocks:
            indexes = tuple(view.completed_index() for view in self.stage.views)
        self.stage.reset()
        self._pause_index(False)
        self.source = source
        self.result = None
        self.state = state
        self.history = History()
        self._selection = -1
        self.filename.setText(source.title)
        self.filename.setToolTip("内置示例，未读取私人文档" if source.demo else str(source.original))
        self.demo_badge.setText("内置示例" if source.demo else "已转换")
        self.demo_badge.setVisible(source.demo or source.converted)
        self.setWindowTitle(f"{source.title}    —    {NAME}")
        self.inspector.bind_selection(None, {}, reset=True)
        self.inspector.load(state.profile)
        self.inspector.select("body", reveal=True)
        self.stage.intro.setVisible(
            bool(self.cfg.show_intro and source.demo and not source.exercise and self.width() >= 880)
        )
        self._apply_result(pair, first=True, indexes=indexes)
        if source.number_lab:
            self.message("按 Ctrl+6。两章都有「表1」，请核对第二章的测距数据。")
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
            self.message("版式已变化，已取消上一版的导出。")
        self._block_auto = self._force_once = False
        self.proof_timer.stop()
        self._requested = False
        self._proof_queue = None
        if self.result:
            self._pause_index(True)
            self.stage.invalidate()
            self._page_changed()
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
                self._pause_index(False)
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

    def _apply_result(self, pair, first=False, indexes=None):
        self._pause_index(self._opening)
        old = self.result
        self.result, baked = pair
        self.result_key = self.state.key()
        self.compared.clear()
        self.progress.setValue(0)
        if not first and not self.source.demo:
            self.draft_timer.start()
        s = self.result.stats
        if s.get("numbering_invalid"):
            self.message("文稿类别或保护范围已变。编号已暂停，请按 Ctrl+6 重新核对后导出。")
        self.nav.assign(self.result, first)
        self.inspector.set_counts(self.result.blocks, s.get("section_sizes", ()))
        revision = compare_results(old, self.result, self.applied_profile, self.state.profile.name)
        self.applied_profile = self.state.profile.name
        self.stage.assign(self.result.blocks, revision)
        self._subtitle()
        self.changes.setText(f"{s['changed']:,} 项调整")
        self.review.setText(f"待核对 {s['review']} 项")
        self.review.setIcon(icon("alert" if s["review"] else "check", ORANGE if s["review"] else GREEN, 15))
        self._buttons()
        self._update_selection()
        if old and old.path != self.result.path:
            self._discard(old.path)
        source = self.source
        if baked and not self._force_once:
            source.before_pdf, after, source.before_engine = baked
            self._show_proof(
                source.before_pdf,
                after,
                source.before_engine,
                first or self._requested or not self.stage.views[0].doc,
            )
        elif self.result.proof_block:
            self.stage.change_mode("details")
            self.stage.status("仅逐段对照", "warning", self.result.proof_block)
            if first:
                self.message(self.result.proof_block)
        elif not self._force_once and self._reuse_proof(first or self._requested, indexes=indexes):
            pass
        elif self._requested:
            self._start_proof(True)
        elif self.cfg.auto and not self._block_auto:
            self.stage.status("准备本机分页", "loading")
            # 输入控件本身已有防抖，一次连续操作只为最后可见的版本发起请求。
            self.proof_timer.start(25 if first else 720 if s["paragraphs"] >= 1200 else 510)
        else:
            self.stage.status("逐段预览已更新" if not self.stage.stale else "上次分页，点击刷新", "info")
        self._requested = False

    def _reuse_proof(self, switch, *, indexes=None):
        source = self.source
        if self.result.proof_block or not self.result.proof_key or not source.reusable:
            return False
        if not source.before_pdf:
            pair = self.proof_store.get(source.before_key, source.folder)
            if not pair:
                return False
            source.before_pdf, source.before_engine = pair
        if not source.before_pdf.is_file():
            source.before_pdf = None
            return False
        # 交叉引用索引不可被仅有同版 PDF 的结果代替。
        pair = self.proof_store.get(
            self.result.proof_key, source.folder, bool(self.result.reference_ids), source.before_engine
        )
        if not pair:
            return False
        after, engine = pair
        self._show_proof(
            source.before_pdf, after, engine, switch or not self.stage.views[0].doc, indexes=indexes
        )
        if not self.stage.fresh:
            self.proof_store.forget(self.result.proof_key)
            return False
        self.stage.status(
            engine + " 分页 · 已复用", "ok", "文档内容与已完成的分页一致。按 Ctrl+F5 强制重新分页。"
        )
        return True

    def _auto_proof(self):
        if self.cfg.auto and not self._block_auto:
            self._start_proof(False)

    def manual_proof(self, force=False):
        if self._opening or self._closing or not self.result:
            return
        self.proof_timer.stop()
        self._force_once = bool(force)
        if self.result_key != self.state.key() or self._processing:
            self._requested = True
            if not self._processing:
                self.calc_timer.stop()
                self._process()
            return
        self._block_auto = False
        if self.stage.fresh and not self.source.reusable:
            force = self._force_once = True
        if self.stage.fresh and not force:
            self.stage.change_mode(self.stage.layout_mode)
            self.message("当前已是最新分页。按 Ctrl+F5 可重新调用 Word。")
            return
        if force:
            self.stage.invalidate()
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
        source, key = self.source, self.result_key
        if not self._force_once and self._reuse_proof(manual):
            return
        if self._active_proof:
            self._proof_queue = (source, key, manual)
            status = "正在准备原稿分页" if self._prefetch is source else "等待更新分页"
            if self._prefetch is source and source.early_pages:
                status = f"原稿 {source.early_pages} 页 · 正在生成预览"
            self.stage.status(status, "loading")
            if manual:
                self.stage.show_when_ready.setChecked(True)
            return
        if not manual and source.original_error and not source.before_pdf:
            self.stage.change_mode("details")
            self.stage.status("分页未完成", "warning", source.original_error)
            self.message("原稿分页暂不可用。可继续逐段查看，按 F5 重试。")
            return
        force, self._force_once = self._force_once, False
        output = self.result
        switch = manual or not self.stage.views[0].doc
        same = source.before_key == output.proof_key
        both = not source.before_pdf or force
        files = ([source.snapshot] if both and not same else []) + [output.path]
        if same and both:
            files = [source.snapshot]
        try:
            worker = ProofProcess(self, source.folder, files)
            (worker.root / "count").touch()
            if output.reference_ids:
                (worker.root / "check_pages").touch()
        except OSError as e:
            self._pdf_request = None
            self.stage.status("分页未完成", "warning", str(e))
            return
        self._active_files.update(files)
        self._active_proof = worker
        self.stage.status("正在生成分页", "loading")
        if manual:
            self.stage.show_when_ready.setChecked(True)
        published = False

        def current():
            return (
                not self._closing
                and not worker.cancelled
                and source is self.source
                and key == self.result_key == self.state.key()
            )

        def track(text):
            if current() and not published:
                self.stage.status(text, "loading")

        def counted(index, n):
            if current():
                name = "原稿" if len(files) > 1 and index == 0 else "排版稿"
                self.stage.status(f"{name} {n} 页 · 正在生成预览", "loading")

        def display(paths, engine):
            nonlocal published
            if not current() or published:
                return
            before = paths[0] if both else source.before_pdf
            show = self.stage.show_when_ready.isChecked() if self.stage.stack.currentIndex() == 1 else switch
            self._show_proof(before, paths[-1], engine, show)
            published = self.stage.fresh

        def publish(index, engine):
            if output.reference_ids and index == len(files) - 1 and current():
                # PDF 文件已经完整关闭。仅交叉引用索引还在收集，不必阻塞阅读。
                self._checking_pages = (id(source), key)
                display(worker.outputs, engine)
                if published:
                    self.stage.status(engine + " 分页 · 正在核对页码", "info")

        def done(paths, engine, error):
            self._active_files.difference_update(files)
            self._active_proof = None
            self._checking_pages = None
            worker.deleteLater()
            if self._closing:
                self._finish_close()
                return
            if source is self.source:
                if not error:
                    if both:
                        source.before_pdf, source.before_engine = paths[0], engine
                        source.original_error = ""
                        if not same and source.reusable:
                            self.proof_store.put(source.before_key, paths[0], engine)
                    if source.reusable:
                        self.proof_store.put(output.proof_key, paths[-1], engine)
                    old = source.proofs.pop(key, None)
                    source.proofs[key] = (paths[-1], engine)
                    if current():
                        if not published:
                            display(paths, engine)
                        elif not self._force_once:
                            self.stage.status(engine + " 分页", "ok")
                            if self._pdf_request:
                                QTimer.singleShot(0, self._resume_pdf)
                    self._purge_proofs(source, old)
                elif key == self.state.key() and not self._proof_queue:
                    self._pdf_request = None
                    if not self.stage.fresh:
                        self.stage.change_mode("details")
                    if error != "已取消":
                        self.stage.status("分页未完成", "warning", error)
                        self.message(
                            "未能完成分页。仍可逐段查看和导出 Word 副本。" if not manual else error[:150]
                        )
                    else:
                        self.stage.status("已取消分页", "info")
                if self.result.path != output.path:
                    self._discard(output.path)
            self._drain_proofs()

        worker.phase.connect(track)
        worker.counted.connect(counted)
        worker.published.connect(publish)
        worker.finished.connect(done)
        worker.start()

    def _release_cached_links(self):
        # 当前视图和正在导出的 PDF 持有独立链接，切换后及时释放上一版。
        if not self.source:
            return
        live = {self.source.before_pdf, *self._active_files, *(view.path for view in self.stage.views)}
        for p in self.source.folder.glob("reuse-*.pdf"):
            if p not in live:
                try:
                    p.unlink(missing_ok=True)
                    page_index(p).unlink(missing_ok=True)
                except OSError:
                    pass

    def _clear_proofs(self):
        self.proof_store.clear()
        self._release_cached_links()
        self.message("已清除本次会话的历史分页，当前对照仍可查看。")

    def _purge_proofs(self, source, old):
        retired = [old] if old else []
        while len(source.proofs) > 3:
            key = next(iter(source.proofs))
            retired.append(source.proofs.pop(key))
        for p, engine in retired:
            if (
                p.parent.parent == source.folder
                and p not in (source.before_pdf, self.stage.views[0].path, self.stage.views[1].path)
                and p not in self._active_files
            ):
                try:
                    p.unlink(missing_ok=True)
                    page_index(p).unlink(missing_ok=True)
                except OSError:
                    pass

    def _show_proof(self, before, after, engine, switch, *, indexes=None):
        try:
            self.stage.show_proof(before, after, engine, switch, indexes=indexes)
            self._release_cached_links()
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
            self.export_file(pending[3], pending[2])

    def cancel_proof(self):
        self._pdf_request = None
        self._block_auto = True
        self._force_once = False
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
        if scope == "options" and key == "space_equations" and value:
            # 旧模板可沿用已启用的图片段距。新开关默认只作用于原生公式，单次撤销。
            owner.space_image_equations = False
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

    def _compare(self):
        if self._closing or self.intake or self._opening:
            return
        if not self.compare_btn.isEnabled() or not self.result or self.result_key != self.state.key():
            self.message("暂无可核对的改动。请等待排版完成，或先确认编号。")
            return
        from .compare import CompareDialog

        target = self._selection
        if target < 0 and self.stage.revision.ids:
            target = min(self.stage.revision.ids)
        dialog = CompareDialog(self, self.compared, target)
        try:
            if (
                dialog.exec() == QDialog.DialogCode.Accepted
                and dialog.jump_to >= 0
                and self.result is dialog.report
            ):
                self.stage.change_mode("split" if self.stage.fresh else "details")
                self._choose(dialog.jump_to)
        finally:
            dialog.deleteLater()

    def _numbers(self):
        if self._opening or self.intake or self._closing or self._reading_numbers or self._exporting:
            return
        if not self.result or not self.source or self.result_key != self.state.key() or self._processing:
            self.message("排版完成后，即可核对图表和公式编号。")
            return
        from .renumber import preview_catalog

        source, result, stamp = self.source, self.result, self.result_key
        self._reading_numbers = True
        self._buttons()

        def finish(data=None, error=""):
            self._reading_numbers = False
            if self._closing:
                return
            self.progress.setValue(0)
            self._buttons()
            if (
                self.source is not source
                or self.result is not result
                or self.state.key() != stamp
                or self._opening
            ):
                self.message("文稿已切换，请按 Ctrl+6 重新检查编号。")
                return
            self._set_status("已核对编号与引用" if not error else "无法读取编号")
            if error:
                self.message(error)
                return
            from .number_dialog import NumberDialog

            dialog = NumberDialog(self, data, self.state.numbering)
            try:
                if (
                    dialog.exec() == QDialog.DialogCode.Accepted
                    and dialog.output is not None
                    and self.source is source
                    and self.state.key() == stamp
                    and not self._closing
                ):
                    self._apply_numbering(dialog.output)
            finally:
                dialog.deleteLater()

        self._task(
            lambda progress: preview_catalog(source, result, progress), finish, lambda e: finish(error=e)
        )

    def _apply_numbering(self, config):
        if config == self.state.numbering:
            return
        self.history.checkpoint(self.state)
        self.state.numbering = deepcopy(config)
        self._update()
        self.message(("已应用编号方案" if config else "已还原原稿编号") + "。按 Ctrl+Z 可撤销。")

    def _styles(self, ids=None):
        if self._opening or self._closing or self.intake:
            return
        from .styles import StyleStudio

        profile = self.state.profile
        blocks = self.result.blocks if self.result else []
        if ids is None:
            ids = [i.data(Qt.ItemDataRole.UserRole).id for i in self.nav.view.selectedIndexes()]
            if self._selection >= 0 and self._selection not in ids:
                ids = [self._selection]
        ids = [
            i
            for i in ids
            if 0 <= i < len(blocks)
            and not (blocks[i].locked or blocks[i].skipped)
            and blocks[i].kind == "paragraph"
            and blocks[i].role in profile.rules
        ]
        idx = self._selection if self._selection in ids else ids[0] if ids else -1
        role = blocks[idx].role if idx >= 0 else self.inspector.current
        rule = replace(profile.rules[role], **self.state.local.get(idx, {}))
        original = blocks[idx].original if idx >= 0 else None
        dialog = StyleStudio(self, self.cfg, profile, role, rule, len(ids), original)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.output:
                self._apply_style(ids, *dialog.output)
        finally:
            dialog.deleteLater()

    def _apply_style(self, ids, target, rule):
        if self._opening or self._closing:
            return
        if target == "one":
            if not self.result:
                return
            blocks = self.result.blocks
            ids = [
                i
                for i in ids
                if 0 <= i < len(blocks)
                and blocks[i].role in self.state.profile.rules
                and not blocks[i].locked
                and not blocks[i].skipped
            ]
            if not ids:
                self.message("选中可编辑的段落后再试。")
                return
            data = asdict(rule)
            if all(self.state.local.get(i) == data for i in ids):
                self.message("选中段落已使用这个风格。")
                return
            self.history.checkpoint(self.state)
            for i in ids:
                self.state.local[i] = data.copy()
            self.inspector.scope.set("one")
            text = f"已为选中 {len(ids)} 段应用风格，保留原类别。"
        elif target in self.state.profile.rules:
            if self.state.profile.rules[target] == rule:
                self.message("当前类别已使用这个风格。")
                return
            self.history.checkpoint(self.state)
            self.state.profile.rules[target] = replace(rule)
            self.inspector.select(target, user=True)
            self.inspector.scope.set("all")
            text = f"已应用到「{LABELS[target]}」，保留单段调整。"
        else:
            return
        self._update(True)
        self.message(text)

    def _profile_action(self, key):
        if self._opening:
            return
        profile = self.state.profile
        if key == "styles":
            self._styles()
            return
        if key == "wizard":
            self._wizard()
            return
        if key == "library":
            dialog = ProfileLibrary(self, self.cfg, profile)
            picked = dialog.exec() == QDialog.DialogCode.Accepted
            choice = dialog.pick
            dialog.deleteLater()
            if picked and choice == "":
                self._wizard()
            elif picked and choice is None:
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
            elif b.role in ("picture", "table", "equation"):
                self.inspector.show_tab("object")
                if b.role == "equation":
                    self.inspector.stack.widget(1).ensureWidgetVisible(self.inspector.equation_section, 0, 6)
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
                f"{name}    ·    {stats['paragraphs']:,} 段    ·    内容校验通过",
                indicators(stats) + "\n单击文稿或左侧条目可定位，双击条目可校对。",
            )
            return
        b = self.result.blocks[idx]
        manual = self.state.overrides.get(idx)
        self._set_status(
            ("单独调整    ·    " if b.local else "")
            + f"{LABELS[b.role]}   ·   "
            + (b.review or b.outcome or b.reason),
            "\n".join(
                x for x in [b.display[:180], b.reason, b.review, b.outcome, "、".join(b.modified)] if x
            ),
        )
        self.keep.setVisible(not b.locked or b.math_kind in ("display", "numbered", "text") and b.table < 0)
        self.keep.setText("恢复自动" if idx in self.state.kept or manual else "保留原样")
        self.classify.setVisible(not b.locked and b.kind == "paragraph" and b.role != "picture")
        self.classify.clear()
        self.classify.addItem("自动 · " + LABELS[b.auto_role], "")
        for role in (
            "body",
            *HEADINGS,
            "list",
            "title",
            "abstract_head",
            "abstract",
            "keywords",
            "figcap",
            "tabcap",
            *(("equation",) if not b.assets and b.table < 0 else ()),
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
        self._decide_blocks(ids, "keep" if keep else "")

    def _classify(self, ids, role):
        self._decide_blocks(ids, role)

    def _decide_blocks(self, ids, role):
        if not self.result or self._opening:
            return
        edited = deepcopy(self.state)
        for idx in ids:
            if not 0 <= idx < len(self.result.blocks):
                continue
            b = self.result.blocks[idx]
            if b.locked and not (
                role in ("", "keep") and b.math_kind in ("display", "numbered", "text") and b.table < 0
            ):
                continue
            if role == "keep":
                edited.kept.add(idx)
                continue
            edited.kept.discard(idx)
            edited.local.pop(idx, None)
            if role:
                edited.overrides[idx] = role
                edited.accepted.add(idx)
            else:
                edited.overrides.pop(idx, None)
                edited.accepted.discard(idx)
        if self.source.unresolved(edited):
            self.revisit(proposed=edited)
            return
        if edited == self.state:
            return
        self.history.checkpoint(self.state)
        # 控件仍持有当前模板的引用，逐段决定不应替换模板实例。
        edited.profile = self.state.profile
        self.state = edited
        if role in self.state.profile.rules:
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

    def _reviewed_pages(self):
        browser = self.nav.browser
        if not self.stage.fresh or self.stage.views[1].path != browser.review_path:
            return ()
        return tuple(sorted(n + 1 for n in browser.confirmed))

    def _report_locations(self):
        if not self.stage.fresh:
            return {}

        def page(view, idx):
            # 不将附近段落的回退位置当作已知页码。
            found = view.anchor.locations.get(idx) or view.anchor.bookmarks.get(idx)
            return found[0] + 1 if found else ""

        return {
            b.id: tuple(page(v, b.id) for v in self.stage.views)
            for b in self.result.blocks
            if b.visible_content
        }

    def _audit(self):
        if not self.result:
            return
        proof = self._proof_info()
        has_index = proof and proof[0] == "Word" and page_index(self.stage.views[1].path).is_file()
        dialog = AuditDialog(
            self, self.result, proof, self._reviewed_pages(), has_index, len(self._endings())
        )
        dialog.exec()
        action = dialog.action
        dialog.deleteLater()
        if action == "save":
            self.export_file("report")
        elif action == "review":
            self._review()
        elif action == "changes":
            self.stage.show_changes("changes")
        elif action == "compare":
            self._compare()
        elif action == "proof":
            self.manual_proof()
        elif action == "ends":
            self._short_lines()
        elif action in ("math", "gallery"):
            self._compare_objects(action)
        elif action == "pages" and self.stage.fresh:
            if self.stage.stack.currentIndex() or self.stage.layout_mode == "before":
                self.stage.change_mode("after")
            self._pages()
            browser = self.nav.browser
            browser.filter.choose("all")
            if len(browser.confirmed) < len(browser.info):
                browser.filter.choose("pending")
                if browser.active not in browser.model.lookup:
                    browser.next_unchecked()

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

    def _appearance(self):
        if self.intake or self._closing:
            return
        from .appearance import Appearance

        dialog = Appearance(self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.cfg.theme = dialog.key
                self._motion_changed(dialog.motion.isChecked())
                self.message("已保存「" + THEMES[dialog.key].name + "」外观")
            else:
                apply_theme(QApplication.instance(), self.cfg.theme)
        finally:
            dialog.deleteLater()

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
            m.addAction("重置调整并重新识别…").triggered.connect(self._reset_document)
        m.addAction("练习全文识别与图形判定", self.open_practice)
        m.addAction("练习跨章编号与手打引用", self.open_number_lab)
        m.addAction("打开内置研究样稿").triggered.connect(lambda: self.open_path(ASSETS / "demo.docx", True))
        m.addAction("回到全文识别…     Ctrl+R", self.revisit)
        m.addAction("重排编号与引用…     Ctrl+6", self._numbers)
        m.addAction("聚焦校对…     Ctrl+7", self._compare)
        m.addAction("工作台外观…     Ctrl+Shift+T", self._appearance)
        if self.cfg.recent_enabled and self.cfg.recent:
            m.addSeparator()
            m.addAction("最近打开").setEnabled(False)
            for item in self.cfg.recent:
                path = Path(item)
                a = m.addAction(
                    path.name.replace("&", "&&") + "    ·    " + path.parent.name.replace("&", "&&")
                )
                a.setToolTip(item)
                a.triggered.connect(lambda _, p=path: self.open_path(p))
            m.addAction("清空最近记录").triggered.connect(self._clear_recent)
        m.addSeparator()
        refresh = m.addAction("强制重新分页    Ctrl+F5")
        refresh.triggered.connect(lambda: self.manual_proof(True))
        refresh.setEnabled(bool(self.result and not self._opening))
        clear = m.addAction("清除本次会话的历史分页", self._clear_proofs)
        clear.setEnabled(bool(self.proof_store.records))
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
        m.addAction("检查更新与自动更新…    Ctrl+U").triggered.connect(self._check_update)
        m.addAction("自定义风格…     Ctrl+J").triggered.connect(lambda: self._styles())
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
        # 重置分类也必须重新经过判定，取消时保留原有工作台。
        self.revisit(reset=True)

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
        if kind != "before" and self.result.stats.get("numbering_invalid"):
            self.message("请先按 Ctrl+6 核对编号，或还原原稿编号。")
            return
        # Enter/Tab commits editable combos and spin boxes before comparing the state.
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QComboBox, QAbstractSpinBox)):
            focus.clearFocus()
        if self.result_key != self.state.key() or self._processing:
            self.message("正在生成最新副本，请在排版完成后导出。")
            return
        check_on_finish = (
            kind == "word"
            and self.result.stats.get("page_refs")
            and not self.result.proof_block
            and (self.stage.busy or self.proof_timer.isActive())
        )
        if kind == "word" and self._checking_pages == (id(self.source), self.result_key) and self.stage.fresh:
            self._pdf_request = (self.source, self.result_key, dest, kind)
            self.message("正在核对目录和引用页码，完成后自动导出 Word。")
            return
        if (kind == "pdf" or check_on_finish) and not self.stage.fresh:
            if self.result.proof_block:
                self.message(self.result.proof_block)
            else:
                self._pdf_request = (self.source, self.result_key, dest, kind)
                self.message(
                    "正在核对引用页码，分页后将继续导出 Word。"
                    if check_on_finish
                    else "正在生成最新分页，完成后将继续导出 PDF。"
                )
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
        locations = self._report_locations() if kind == "report" else {}
        confirmed = self._reviewed_pages() if kind == "report" else ()
        data = (
            self.stage.views[1].path
            if kind == "pdf"
            else source.snapshot
            if kind == "before"
            else result.path
            if kind == "word"
            else None
        )
        page_count = result.stats.get("page_refs", 0) if kind == "word" else 0
        page_proof = self.stage.views[1].path if page_count and proof and proof[0] == "Word" else None
        checked = updated = 0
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
        self._pdf_request = None
        if data:
            self._active_files.add(data)
        if page_proof:
            self._active_files.add(page_proof)
        self._exporting = True
        self._buttons()
        self._set_status("正在核对原稿并导出…")
        compared = frozenset(self.compared) if kind == "report" else ()

        def work(progress):
            if not source.demo:
                try:
                    if digest(source.original) != source.fingerprint:
                        raise DocumentError(
                            "打开后原稿已被其他程序修改。为避免导出过期内容，请从打开菜单重新读取原稿。"
                        )
                except FileNotFoundError:
                    raise DocumentError("找不到原稿，无法确认当前版本。请恢复文件路径后再导出。") from None
            nonlocal checked, updated
            payload = (
                report_html(source, state, result, proof, locations, confirmed, compared)
                if kind == "report"
                else data
            )
            if page_proof:
                with tempfile.TemporaryDirectory(dir=source.folder) as workdir:
                    payload, updated, checked = synced_copy(
                        data, page_proof, Path(workdir) / "pages.docx", result.reference_ids
                    )
                    atomic_output(payload, dest, source.original, overwrite=not explicit)
            else:
                atomic_output(payload, dest, source.original, overwrite=not explicit)
            return dest

        def end(path=None, error=""):
            self._exporting = False
            self._active_files.discard(data)
            self._active_files.discard(page_proof)
            if self._closing:
                return
            self._buttons()
            self._update_selection()
            if error:
                QMessageBox.warning(self, "无法导出", error)
            else:
                self._latest_export = path
                if page_count and checked < page_count:
                    self.message(f"已导出 · {page_count - checked} 处页码保留原值，请在 Word 核对", True)
                elif checked:
                    self.message(f"已导出 · 核对 {checked} 处页码，更新 {updated} 处", True)
                else:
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
    from .visual import desktop_app

    app = desktop_app(argv)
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
    code = app.exec()
    if window.updates:
        window.updates.after_exit()
    return code
