"""可跨文稿使用的单项风格。只保存公开的版式属性，不保存样本文字或段落位置。"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QWidget,
)

from .themes import skin
from .docxio import atomic_output
from .inspector import Inspector
from .presets import LABELS, describe, preset
from .session import read_style, style_data
from .visual import box, button, label, line, glyph, Combo, A, SP, setname


def original_rule(base, values):
    """只用当前段落中明确给出的属性覆盖样式。"""
    rule = replace(base, enabled=True)
    for key in (
        "cn",
        "en",
        "size",
        "color",
        "align",
        "before",
        "before_unit",
        "after",
        "after_unit",
        "indent",
        "tracking",
        "next",
        "keep_lines",
        "break_before",
        "line",
        "line_mode",
        "italic",
        "bold",
    ):
        val = values.get(key)
        if val is None:
            continue
        if key in ("bold", "italic"):
            val = "on" if val else "off"
        if key in ("cn", "en") and val.startswith(("+", "@")):
            continue
        try:
            _, _, rule = read_style(style_data("格式", "body", replace(rule, **{key: val})))
        except ValueError:
            continue
    return rule


def unique_name(name, names):
    name = name.strip()[:50] or "我的风格"
    if name not in names:
        return name
    i = 2
    while f"{name} {i}" in names:
        i += 1
    return f"{name} {i}"


class StyleStudio(QDialog):
    def __init__(self, parent, cfg, profile, role, rule, selected, original=None):
        super().__init__(parent)
        self.setWindowTitle("自定义风格 · 章序 Studio")
        self.setMinimumSize(686, 500)
        screen = self.screen().availableGeometry()
        self.resize(min(832, screen.width() - 40), min(756, screen.height() - 70))
        self.cfg, self.profile = cfg, profile
        self.original = original
        self.role = role
        self.current = ""
        self.initial = replace(rule, enabled=True)
        self.output = None
        main = box(self, True)
        bar = box(margin=(22, 16, 22, 14), gap=10)
        bar.addWidget(glyph("library", A, 24))
        bar.addWidget(label("自定义风格", "title"))
        bar.addStretch()
        bar.addWidget(label("单独保存一种格式，换文稿也能用", "caption"))
        main.addLayout(bar)
        main.addWidget(line())
        row = box()
        main.addLayout(row, 1)
        left = setname(QWidget(), "styleRail")
        skin(left, "#styleRail{background:#F5F6F8;}")
        left.setFixedWidth(250)
        side = box(left, True, (15, 16, 15, 16), gap=10)
        side.addWidget(label("我的风格", "bold"))
        self.list = QListWidget()
        self.list.setAccessibleName("已保存的风格")
        self.list.setWordWrap(False)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        skin(
            self.list,
            """
            QListWidget {border:0;background:transparent;outline:none;font-size:13px;}
            QListWidget::item {border-radius:9px;padding:0 10px;color:#454E5E}
            QListWidget::item:hover {background:#ECEEF1}
            QListWidget::item:selected {color:#095EB7;background:#DFECFF}
        """,
        )
        side.addWidget(self.list, 1)
        self.new = button(" 从当前格式新建", "new", "使用工作台正在编辑的版式", "flat", 15, A)
        self.new.clicked.connect(self.fresh)
        side.addWidget(self.new)
        self.sample = button(" 读取原稿段落格式", "tray", "只取选中段落的明确格式，不保存文字", "flat", 15, A)
        self.sample.clicked.connect(self.capture)
        self.sample.setVisible(original is not None)
        side.addWidget(self.sample)
        io = box(gap=6)
        for name, fn in (("导入", self.read), ("导出", self.write)):
            action = button(name, kind="flat")
            action.clicked.connect(fn)
            io.addWidget(action, 1)
        side.addLayout(io)
        tip = label("风格仅包含字形和段落格式。编号、题注间隔与页面设置随整套模板保存。", "small")
        tip.setWordWrap(True)
        side.addWidget(tip)
        row.addWidget(left)
        right = box(vertical=True)
        row.addLayout(right, 1)
        fields = box(vertical=True, margin=(18, 14, 18, 10), gap=9)
        name = box(gap=10)
        name.addWidget(label("风格名称", "bold"))
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(56)
        self.name_edit.setAccessibleName("风格名称")
        self.name_edit.setPlaceholderText("例如  试验条件说明")
        name.addWidget(self.name_edit, 1)
        self.copy = button("复制", kind="flat")
        self.copy.clicked.connect(self.duplicate)
        self.delete = button("删除", kind="flat")
        self.delete.clicked.connect(self.remove)
        name.addWidget(self.copy)
        name.addWidget(self.delete)
        fields.addLayout(name)
        apply = box(gap=10)
        apply.addWidget(label("应用范围", "bold"))
        self.scope = Combo()
        self.scope.setAccessibleName("风格应用范围")
        if selected:
            self.scope.addItem(f"仅选中 {selected} 段 · 保留各段用途", "one")
        for key in profile.rules:
            self.scope.addItem("全文 · " + LABELS[key], key)
        self.scope.choose("one" if selected else role)
        apply.addWidget(self.scope, 1)
        fields.addLayout(apply)
        right.addLayout(fields)
        right.addWidget(line())
        self.editor = Inspector(wizard=True)
        self.editor.roles.hide()
        self.editor.role_title.setText("字形与段落")
        self.editor.apply.hide()
        self.editor.black_all.hide()
        self.editor.reset_rule.setText("还原到打开时的格式")
        self.editor.edit.connect(self.edit)
        self.editor.notify.connect(self.feedback)
        self.editor.action.connect(self.reset_rule)
        right.addWidget(self.editor, 1)
        self.draft = preset()
        main.addWidget(line())
        foot = box(margin=(18, 12, 18, 12), gap=8)
        self.status = label("", "caption")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(SP.Ignored, SP.Preferred)
        foot.addWidget(self.status, 1)
        cancel = button("关闭", kind="ghost")
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.save = button("只保存风格", kind="flat")
        self.save.clicked.connect(self.save_only)
        foot.addWidget(self.save)
        self.use = button("保存并应用", kind="primary")
        self.use.clicked.connect(self.apply_style)
        foot.addWidget(self.use)
        main.addLayout(foot)
        self.fresh()
        self.list.currentItemChanged.connect(self.select_style)
        self.scope.activated.connect(self.target_changed)

    def feedback(self, text):
        self.status.setText(text)
        self.status.setToolTip(text)

    def refresh(self):
        self.list.blockSignals(True)
        self.list.clear()
        for key in ["", *self.cfg.styles]:
            if key:
                role, rule = self.cfg.styles[key]
                info = f"{LABELS[role]}  ·  {rule.cn or '原字体'}  {rule.size:g} 磅"
            else:
                info = "从工作台取样"
            item = QListWidgetItem((key or "当前格式") + "  \n" + info)
            item.setSizeHint(QSize(178, 56))
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip((key + "\n" + describe(rule)) if key else "以当前段落格式为起点")
            self.list.addItem(item)
            if key == self.current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.delete.setEnabled(bool(self.current))

    def show_rule(self, key, name, role, rule):
        self.current, self.editing = key, role
        self.name_edit.setText(name)
        self.original_name = name
        self.baseline = replace(rule, enabled=True)
        self.draft.rules[role] = replace(self.baseline)
        self.editor.load(self.draft)
        self.editor.select(role, reveal=True)
        for field in self.editor.caption_fields.values():
            field.hide()
        self.refresh()
        self.feedback("应用后可用 Ctrl+Z 撤销文稿中的改动。")

    def fresh(self):
        if hasattr(self, "editing") and not self.may_leave():
            self.refresh()
            return
        self.show_rule("", unique_name("我的" + LABELS[self.role], self.cfg.styles), self.role, self.initial)

    def capture(self):
        if self.original is not None and self.may_leave():
            self.show_rule(
                "",
                unique_name("原稿" + LABELS[self.role], self.cfg.styles),
                self.role,
                original_rule(self.initial, self.original),
            )
            self.feedback("已从原稿提取明确的字形和段落设置。")

    def may_leave(self):
        if self.original_name == self.name_edit.text() and self.rule == self.baseline:
            return True
        return (
            QMessageBox.question(
                self,
                "未保存的风格",
                "放弃未保存的风格调整？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        )

    def reject(self):
        if self.may_leave():
            super().reject()

    @property
    def rule(self):
        return self.draft.rules[self.editing]

    def edit(self, scope, key, value):
        if scope == self.editing:
            setattr(self.rule, key, value)
            self.feedback(describe(self.rule))

    def reset_rule(self, action):
        if action == "reset_rule":
            self.draft.rules[self.editing] = replace(self.baseline)
            self.editor.load(self.draft)
            for field in self.editor.caption_fields.values():
                field.hide()

    def target_changed(self):
        self.feedback(
            "只改变格式，不改变标题级别与编号。"
            if self.scope.currentData() == "one"
            else "仅更新同类格式，保留已单独调整的段落设置。"
        )

    def select_style(self, item, *_):
        if not item:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            self.fresh()
        elif self.may_leave():
            self.show_rule(key, key, *self.cfg.styles[key])
        else:
            self.refresh()

    def duplicate(self):
        name = unique_name(self.name_edit.text().strip() + " 副本", self.cfg.styles)
        self.show_rule("", name, self.editing, self.rule)
        self.name_edit.selectAll()
        self.name_edit.setFocus()

    def definition(self):
        name = self.name_edit.text().strip()
        return read_style(style_data(name, self.editing, self.rule))

    def commit(self, styles):
        old, self.cfg.styles = self.cfg.styles, styles
        try:
            self.cfg.save()
        except OSError:
            self.cfg.styles = old
            self.feedback("无法写入本机风格库。请检查保存目录。")
            return False
        return True

    def save_only(self):
        try:
            key, role, rule = self.definition()
        except ValueError as exc:
            self.feedback(str(exc))
            return False
        if key != self.current and key in self.cfg.styles:
            self.feedback("这个名称已经存在，请换一个名称。")
            return False
        styles = self.cfg.styles.copy()
        if self.current and self.current != key:
            styles.pop(self.current, None)
        styles[key] = role, rule
        if not self.commit(styles):
            return False
        self.show_rule(key, key, role, rule)
        self.feedback("已保存到本机风格库。")
        return True

    def apply_style(self):
        if self.save_only():
            self.output = self.scope.currentData(), replace(self.rule)
            self.accept()

    def remove(self):
        if (
            not self.current
            or QMessageBox.question(
                self,
                "删除风格",
                f"从风格库移除「{self.current}」？已排文稿不变。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        styles = self.cfg.styles.copy()
        styles.pop(self.current)
        if self.commit(styles):
            self.show_rule("", unique_name("我的" + LABELS[self.role], styles), self.role, self.initial)

    def write(self):
        try:
            name, role, rule = self.definition()
            path, _ = QFileDialog.getSaveFileName(self, "导出单项风格", "段落风格.json", "单项风格 (*.json)")
            if not path:
                return
            if Path(path).suffix.lower() != ".json":
                raise ValueError("请导出为 JSON 风格。")
            atomic_output(
                json.dumps(style_data(name, role, rule), ensure_ascii=False, indent=2).encode(),
                Path(path),
                overwrite=True,
            )
            self.feedback("单项风格已导出。")
        except Exception as exc:
            self.feedback(str(exc))

    def read(self):
        path, _ = QFileDialog.getOpenFileName(self, "读取单项风格", "", "单项风格 (*.json)")
        if not path or not self.may_leave():
            return
        try:
            path = Path(path)
            if path.stat().st_size > 65536:
                raise ValueError("风格文件超过 64 KB。")
            name, role, rule = read_style(json.loads(path.read_text(encoding="utf-8-sig")))
            self.show_rule("", unique_name(name, self.cfg.styles), role, rule)
            self.feedback("已载入风格，点击保存后加入风格库。")
        except (OSError, ValueError, RecursionError) as exc:
            self.feedback(str(exc))
