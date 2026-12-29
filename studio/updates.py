"""按需创建的更新面板。网络和文件校验都在后台进行。"""

from __future__ import annotations

from datetime import datetime
import time

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialog, QProgressBar, QPlainTextEdit, QMessageBox

from .themes import skin
from . import VERSION
from . import installer, releases
from .visual import box, button, label, line, glyph, Combo, A, GREEN, ORANGE

DAY = 24 * 60 * 60
DESCRIPTIONS = {
    "manual": "只有点击检查更新时才会联网。文稿识别和排版可离线使用。",
    "notify": "每天最多自动查询一次。发现新版本时提醒，不会自动下载。",
    "install": "每天最多自动检查一次。新版下载并校验后，等你正常退出再安装，不会主动关闭文稿。",
}


class Updates(QObject):
    changed = pyqtSignal()

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.cfg = host.cfg
        self.app = installer.installed()
        self.task = None
        self.release = None
        self.ticket = None
        self.restart = False
        self.phase = "idle"
        self.details = ""
        self.percent = 0
        self.cancelled = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.automatic)

    def _schedule(self):
        self.timer.stop()
        if self.cfg.update_mode != "manual" and not self.host._closing and not self.ticket:
            seconds = max(1, min(DAY, self.cfg.update_checked + DAY - time.time()))
            self.timer.start(int(seconds * 1000) + 1000)

    def automatic(self):
        if self.host._closing or self.cfg.update_mode == "manual":
            return
        if self.cfg.update_checked and 0 <= time.time() - self.cfg.update_checked < DAY:
            self._schedule()
        else:
            self.check(auto=True)

    def _set(self, phase, detail=""):
        self.phase, self.details = phase, detail
        self.host._update_indicator(phase)
        self.changed.emit()

    def check(self, auto=False):
        if self.task or self.ticket or self.host._closing:
            return
        self.timer.stop()
        self.release = None
        self._set("checking", "正在连接 GitHub 正式发布页…")

        def found(release):
            self.task = None
            if self.host._closing:
                return
            self.release = release
            self.cfg.update_checked = int(time.time())
            self.host._save_settings()
            self._schedule()
            if not release.archive:
                self._set(
                    "latest",
                    "正在使用最新正式版。"
                    if release.number == VERSION
                    else f"最新公开版本为 {release.number}，不用降级。",
                )
                return
            self._set("available", f"Windows x64  ·  {release.archive.size / 1048576:.1f} MB")
            if self.cfg.update_mode == "install" and self.app:
                self.start(auto=True)
            elif auto:
                self.host.message(f"章序 {release.number} 已发布，点击上方「更新」查看。")

        def failed(msg):
            self.task = None
            if not self.host._closing:
                self._set("failed", msg)
                if self.cfg.update_mode != "manual":
                    self.timer.start(DAY * 1000)

        self.task = self.host._task(lambda _: releases.latest(), found, failed, False)

    def start(self, auto=False):
        if (
            self.task
            or self.ticket
            or not self.release
            or not self.release.archive
            or not self.app
            or self.host._closing
        ):
            return
        self.cancelled = False
        self.percent = 0
        self._set("loading", "准备下载…")
        release = self.release

        def ready(ticket):
            self.task = None
            self.ticket = ticket
            if self.cancelled:
                self.cancel()
                return
            self.timer.stop()
            self._set("ready", "安装包已通过 SHA-256 和文件清单核验。正常退出后安装。")
            if auto and not self.host._closing:
                self.host.message("新版已准备好。退出章序后安装，当前文稿不会关闭。")

        def failed(msg):
            self.task = None
            if self.cancelled:
                self._set("available", "下载已取消。")
            else:
                self._set("failed", msg)
                if auto and not self.host._closing:
                    self.host.message("自动更新未完成。可在「检查更新」中查看原因。")

        self.task = self.host._task(
            lambda progress: installer.prepare(self.app, release, progress), ready, failed, False
        )
        self.task.progress.connect(self.progress)

    def progress(self, pct, msg):
        if self.phase == "loading" and not self.cancelled:
            self.percent = pct
            self._set("loading", msg)

    def cancel(self):
        if self.task and self.phase == "loading":
            self.cancelled = True
            self.task.requestInterruption()
            self._set("loading", "正在取消下载…")
        elif self.ticket:
            ticket = self.ticket
            self.ticket = None
            self.restart = False
            self._set("clearing", "正在移除本次下载…")

            def done(msg):
                self.task = None
                self._set("available", str(msg or "本次安装已取消。"))
                self._schedule()

            self.task = self.host._task(lambda _: installer.discard(self.app, ticket), done, done, False)

    def set_mode(self, mode):
        if mode not in releases.MODES or mode == self.cfg.update_mode:
            return
        old = self.cfg.update_mode
        self.cfg.update_mode = mode
        self.host._save_settings()
        if old == "install" and mode != "install" and (self.phase == "loading" or self.ticket):
            self.cancel()
        self._schedule()
        if mode == "install" and self.phase == "available":
            self.start(auto=True)
        self.changed.emit()

    def open(self):
        dialog = UpdatePanel(self.host, self)
        try:
            if not self.task and not self.ticket and self.phase not in ("available", "failed"):
                self.check()
            if dialog.exec() == QDialog.DialogCode.Accepted and self.ticket:
                self.restart = True
                self.host.close()
        finally:
            self.changed.disconnect(dialog.refresh)
            dialog.deleteLater()

    def after_exit(self):
        if self.ticket:
            try:
                installer.launch(self.app, self.ticket, self.restart)
            except Exception:
                try:
                    installer.discard(self.app, self.ticket)
                except Exception:
                    pass
                QMessageBox.warning(None, "更新未启动", "当前版本未替换。下次打开后可再次检查更新。")


class UpdatePanel(QDialog):
    def __init__(self, parent, updates):
        super().__init__(parent)
        self.updates = updates
        self.setWindowTitle("检查更新 · 章序 Studio")
        self.setFixedWidth(478)
        main = box(self, True, (24, 22, 24, 18), gap=14)
        title = box(gap=12)
        title.addWidget(glyph("logo", A, 42))
        names = box(vertical=True, gap=4)
        names.addWidget(label("章序 Studio", "title"))
        names.addWidget(label("当前版本  " + VERSION + "    ·    Windows x64", "caption"))
        title.addLayout(names)
        title.addStretch()
        self.page = button("发布页", "export", "打开项目的 GitHub 正式发布页", "link", 14, A)
        self.page.clicked.connect(self.release_page)
        title.addWidget(self.page)
        main.addLayout(title)
        main.addWidget(line())
        status = box(vertical=True, gap=6)
        self.status = label("", "title")
        self.details = label("", "caption")
        self.details.setWordWrap(True)
        status.addWidget(self.status)
        status.addWidget(self.details)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        skin(
            self.bar,
            "QProgressBar{border:none;background:#E7EAF0;border-radius:3px} QProgressBar::chunk{background:#1877ED;border-radius:3px}",
        )
        status.addWidget(self.bar)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("新版本发布说明")
        self.notes.setFixedHeight(112)
        skin(self.notes, "border:none;background:#F5F6F9;border-radius:9px;padding:7px;font-size:13px;")
        status.addWidget(self.notes)
        main.addLayout(status)
        main.addWidget(line())
        auto = box(gap=15)
        auto.addWidget(label("更新方式", "bold"))
        self.mode = Combo(releases.MODES)
        self.mode.setAccessibleName("软件更新方式")
        self.mode.choose(updates.cfg.update_mode)
        self.mode.activated.connect(lambda _: updates.set_mode(self.mode.currentData()))
        auto.addWidget(self.mode, 1)
        main.addLayout(auto)
        self.note = label("", "caption")
        self.note.setWordWrap(True)
        main.addWidget(self.note)
        privacy = label("只向 GitHub 请求发布信息和更新文件，不上传文稿、路径或风格。", "small")
        privacy.setWordWrap(True)
        main.addWidget(privacy)
        foot = box(gap=8)
        self.cancel = button("取消下载", kind="ghost")
        self.cancel.clicked.connect(updates.cancel)
        foot.addWidget(self.cancel)
        foot.addStretch()
        self.close_btn = button("关闭", kind="flat")
        self.close_btn.clicked.connect(self.reject)
        foot.addWidget(self.close_btn)
        self.action = button("检查更新", kind="primary")
        self.action.clicked.connect(self.act)
        foot.addWidget(self.action)
        main.addLayout(foot)
        updates.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        u = self.updates
        state = u.phase
        newer = u.release and u.release.archive
        number = u.release.number if newer else ""
        title, button_text = {
            "idle": ("检查正式版本", "检查更新"),
            "checking": ("正在检查更新", "检查中…"),
            "latest": ("已是最新版本", "重新检查"),
            "available": ("发现新版  " + number, "下载更新" if u.app else "前往下载"),
            "loading": ("正在准备  " + number, "下载中…"),
            "ready": ("新版已就绪  " + number, "退出并重启"),
            "failed": ("本次更新未完成", "重新检查"),
            "clearing": ("正在取消", "请稍候"),
        }[state]
        self.status.setText(title)
        skin(
            self.status,
            "color:" + (ORANGE if state == "failed" else GREEN if state in ("ready", "latest") else A),
        )
        details = u.details
        if state == "latest":
            stamp = datetime.fromtimestamp(u.cfg.update_checked).strftime("%m-%d %H:%M")
            details += f"  上次检查 {stamp}"
        self.details.setText(details)
        self.notes.setVisible(bool(newer and u.release.notes) and state in ("available", "ready"))
        if self.notes.isVisible() or not self.notes.isHidden():
            self.notes.setPlainText(u.release.notes)
        self.note.setText(
            DESCRIPTIONS[u.cfg.update_mode] + ("" if u.app else " 当前运行位置仅支持手动下载安装。")
        )
        self.action.setText(button_text)
        self.action.setEnabled(state not in ("checking", "loading", "clearing"))
        self.cancel.setText("取消本次安装" if state == "ready" else "取消下载")
        self.cancel.setVisible(state in ("loading", "ready"))
        self.cancel.setEnabled(state == "ready" or not u.cancelled)
        self.close_btn.setText(
            "退出时安装" if state == "ready" else "后台下载" if state == "loading" else "关闭"
        )
        self.bar.setVisible(state in ("checking", "loading"))
        self.bar.setRange(0, 0 if state == "checking" else 100)
        self.bar.setValue(u.percent)
        self.layout().activate()
        self.adjustSize()

    def release_page(self):
        u = self.updates
        QDesktopServices.openUrl(QUrl(u.release.page if u.release else releases.BASE + "/latest"))

    def act(self):
        u = self.updates
        if u.phase == "ready":
            if u.host._opening or u.host._exporting or u.host.intake:
                QMessageBox.information(self, "请先完成当前操作", "完成全文核对或导出后，可退出并安装。")
                return
            if (
                QMessageBox.question(
                    self,
                    "退出并安装",
                    "请先导出需要保留的副本。现在关闭章序并在安装后重新打开？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                == QMessageBox.StandardButton.Yes
            ):
                self.accept()
        elif u.phase == "available":
            if u.app:
                u.start()
            else:
                self.release_page()
        else:
            u.check()
