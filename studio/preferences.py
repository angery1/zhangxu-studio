"""把软件偏好与文稿设置分开。确认前只变更这个对话框的状态。"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QFrame, QScrollArea, QWidget

from .visual import Switch, setname, box, label, button, line, SP


class Preferences(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.setWindowTitle("偏好设置")
        self.setObjectName("preferences")
        cfg = studio.cfg
        self.had_paths = bool(cfg.recent)
        self.had_drafts = bool(cfg.drafts)
        self.pending_clear = False
        self._remember = cfg.remember
        self.resize(472, min(450, self.screen().availableGeometry().height() - 70))
        self.setMinimumSize(395, 350)
        outer = box(self, True)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = setname(QWidget(), "panel")
        layout = box(panel, True, (22, 18, 22, 12), gap=12)
        layout.addWidget(label("预览与界面", "title"))
        self.auto = self._option(
            layout, "自动生成分页预览", cfg.auto, "调整格式后自动刷新。长文档可关闭，改好后按 F5 查看。"
        )
        self.motion = self._option(
            layout, "减少动态效果", cfg.reduce_motion, "减少界面切换和改动高亮的动画。"
        )
        layout.addWidget(line())
        heading = box(gap=8)
        heading.addWidget(label("最近文档", "title"))
        heading.addStretch()
        self.clear = button("清空记录", tip="清空最近路径及关联的排版记录，保存后生效", kind="link")
        self.clear.setEnabled(self.had_paths or self.had_drafts)
        self.clear.clicked.connect(self._clear)
        heading.addWidget(self.clear)
        layout.addLayout(heading)
        self.recent = self._option(
            layout, "记录最近打开的文档", cfg.recent_enabled, "在本机保留最近 10 份文档的路径，方便再次打开。"
        )
        self.remember = self._option(
            layout, "记住每份文档的调整", cfg.remember, "原稿未变时，重新打开可恢复上次的分类和排版选择。"
        )
        layout.addStretch(1)
        scroll.setWidget(panel)
        outer.addWidget(scroll, 1)
        outer.addWidget(line())
        message = box(margin=(22, 0, 22, 0))
        self.hint = label("", "amber")
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(SP.Ignored, SP.Preferred)
        self.hint.setContentsMargins(0, 9, 0, 0)
        message.addWidget(self.hint)
        outer.addLayout(message)
        footer = box(margin=(20, 12, 20, 12), gap=9)
        footer.addStretch()
        self.cancel = button("取消", kind="flat")
        self.submit = button("保存设置", kind="primary")
        self.cancel.clicked.connect(self.reject)
        self.submit.clicked.connect(self.accept)
        self.submit.setDefault(True)
        footer.addWidget(self.cancel)
        footer.addWidget(self.submit)
        outer.addLayout(footer)
        self.recent.clicked.connect(self._sync)
        self.remember.clicked.connect(self._remember_changed)
        self._sync()

    @staticmethod
    def _option(layout, title, checked, detail):
        row = box(gap=14)
        copy = box(vertical=True, gap=4)
        name = button(title, kind="settingName")
        name.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        copy.addWidget(name)
        info = label(detail, "caption")
        info.setWordWrap(True)
        info.setSizePolicy(SP.Ignored, SP.Preferred)
        copy.addWidget(info)
        row.addLayout(copy, 1)
        toggle = Switch(title, checked)
        toggle.setAccessibleDescription(detail)
        toggle.label = name
        toggle.help = info
        name.clicked.connect(toggle.click)
        row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(row)
        return toggle

    def _remember_changed(self, checked):
        self._remember = checked
        self._sync()

    def _clear(self):
        self.pending_clear = not self.pending_clear
        self._sync()

    def _sync(self):
        recent = self.recent.isChecked()
        self.remember.setChecked(recent and self._remember)
        for w in (self.remember, self.remember.label):
            w.setEnabled(recent)
        self.remember.help.setText(
            self.remember.accessibleDescription() if recent else "先开启「记录最近打开的文档」即可使用。"
        )
        self.clear.setEnabled(recent and (self.had_paths or self.had_drafts))
        self.clear.setText("撤销清空" if self.pending_clear else "清空记录")
        self.clear.setAccessibleName(self.clear.text())
        remove_all = (not recent or self.pending_clear) and (self.had_paths or self.had_drafts)
        remove_drafts = not self.remember.isChecked() and self.had_drafts
        self.hint.setVisible(remove_all or remove_drafts)
        self.hint.setText(
            "保存后将清空最近路径和已记住的排版调整。原文件与当前工作台不变。"
            if remove_all
            else "保存后将清空已记住的排版调整。最近路径和原文件不变。"
        )
        self.submit.setText("保存并清空记录" if remove_all or remove_drafts else "保存设置")
        self.submit.setDefault(not (remove_all or remove_drafts))

    def values(self):
        return dict(
            auto=self.auto.isChecked(),
            reduce=self.motion.isChecked(),
            recent=self.recent.isChecked(),
            remember=self._remember,
            clear=self.pending_clear,
        )
