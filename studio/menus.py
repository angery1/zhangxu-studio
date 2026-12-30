"""有说明的工作台菜单。沿用 QMenu 的按键、焦点、子菜单和屏幕定位行为。"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QRect, QRectF, QPoint
from PyQt6.QtGui import QColor, QFontMetrics, QPainter
from PyQt6.QtWidgets import QMenu

from .themes import current, skin
from .visual import A, SUB, MUTE, ASSETS, pixmap, ui_font

_ALIGN = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class ActionMenu(QMenu):
    """两行显示操作和作用范围，快捷键保持右对齐，不重复绑定全局按键。"""

    def __init__(self, owner, name, *, compact=False):
        super().__init__(name, owner)
        self.setAccessibleName(name)
        self.setObjectName("actionMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(330 if compact else 342)
        self._rows = {}
        self.compact = compact
        height = owner.screen().availableGeometry().height()
        self._one_line = height < (490 if compact else 410)
        if self._one_line:
            self.setToolTipsVisible(True)
            pad = 5
        elif height < 560:
            pad = 10 if compact else 12
        else:
            pad = 12 if compact else 16
        skin(
            self,
            "QMenu#actionMenu {padding:7px;border:1px solid transparent;}"
            "QMenu#actionMenu::item {padding:" + str(pad) + "px 6px;margin:0;}"
            "QMenu#actionMenu::separator {height:1px;margin:5px 9px;}",
        )

    def item(self, key, name, title, detail, target, shortcut="", *, enabled=True, tip=""):
        sub = isinstance(target, QMenu)
        if sub:
            action = self.addMenu(target)
        else:
            action = self.addAction(title)
            action.triggered.connect(lambda checked=False: target())
        action.setObjectName(key)
        # 文件路径可以含 & 和制表符。Qt 的助记符不应改写实际文件名。
        title = title.replace("\t", " ").replace("\n", " ")
        # 超长文件名不能撑宽原生菜单的点击区域或将子菜单推到屏幕外。
        caption = QFontMetrics(ui_font(13)).elidedText(title, Qt.TextElideMode.ElideMiddle, self.width() - 78)
        action.setText(caption.replace("&", "&&") + ("\t" + shortcut if shortcut else ""))
        action.setEnabled(bool(enabled))
        action.setStatusTip(detail)
        action.setToolTip(tip or detail)
        self._rows[action] = name, title, detail, shortcut
        return action

    def paintEvent(self, event):
        theme = current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(theme.line))
        p.setBrush(QColor(theme.paper))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        title_font, hint_font = ui_font(13, 500), ui_font(12)
        for a in self.actions():
            r = self.actionGeometry(a)
            if not r.intersects(event.rect()) or not a.isVisible():
                continue
            r = r.intersected(self.rect().adjusted(7, 0, -7, 0))
            if a.isSeparator():
                p.setPen(QColor(theme.line))
                p.drawLine(18, r.center().y(), self.width() - 18, r.center().y())
                continue
            image, text, detail, shortcut = self._rows[a]
            active = self.activeAction() == a and a.isEnabled()
            if active:
                p.setBrush(QColor(theme.tint))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(r.adjusted(0, 1, 0, -1)), 8, 8)
            y = r.center().y()
            x = r.left() + 39
            right = r.right() - 11
            muted = theme.muted if a.isEnabled() else theme.quiet
            p.drawPixmap(
                r.left() + 10, y - 8, pixmap(image, A if active else SUB if a.isEnabled() else MUTE, 17)
            )
            p.setFont(hint_font)
            p.setPen(QColor(muted))
            limit = right
            if a.isChecked():
                p.drawPixmap(right - 15, y - 8, pixmap("check", A, 16))
                limit -= 21
            if a.menu():
                p.drawPixmap(right - 13, y - 7, pixmap("right", A if active else SUB, 15))
                limit -= 20
            top = y - (10 if self._one_line else 18)
            if shortcut:
                p.drawText(
                    QRect(x, top, right - x, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    shortcut,
                )
                limit -= QFontMetrics(hint_font).horizontalAdvance(shortcut) + 12

            def draw(line, width, top, elide):
                content = p.fontMetrics().elidedText(line, elide, width)
                p.drawText(QRect(x, top, width, 20), _ALIGN, content)

            if not self._one_line:
                draw(
                    detail,
                    right - x - (21 if a.menu() or a.isChecked() else 0),
                    y,
                    Qt.TextElideMode.ElideMiddle if self.compact else Qt.TextElideMode.ElideRight,
                )
            p.setFont(title_font)
            p.setPen(QColor((theme.accent if active else theme.ink) if a.isEnabled() else theme.quiet))
            draw(text, limit - x, top, Qt.TextElideMode.ElideMiddle)
        p.end()

    def show_at(self, button, *, right=False, point=None):
        offset = button.width() - self.width() if right else 0
        try:
            self.exec(button.mapToGlobal(point if point is not None else QPoint(offset, button.height() + 5)))
        finally:
            self.deleteLater()


def file_menu(w):
    menu = ActionMenu(w, "打开文档")
    menu.item(
        "open",
        "folder",
        "打开 Word 文稿…",
        "也可以把 Word 文件拖进工作台。",
        w.open_file,
        "Ctrl+O",
        enabled=not w._exporting,
    )
    enabled = w.cfg.recent_enabled
    paths = list(w.cfg.recent[:10]) if enabled else []
    recent = ActionMenu(menu, "最近打开", compact=True)
    recent.setToolTipsVisible(True)
    for i, item in enumerate(paths):
        path = Path(item)
        recent.item(
            f"recent-{i}",
            "word",
            path.name,
            str(path.parent),
            lambda p=path: w.open_path(p),
            tip=str(path),
            enabled=not w._exporting,
        )
    if paths:
        recent.addSeparator()
    recent.item("manage", "tune", "管理最近记录…", "查看记忆选项，或清空本机记录。", w._preferences)
    detail = (
        f"继续处理最近的 {len(paths)} 份文稿。"
        if paths
        else ("还没有记录。内置示例不会出现在这里。" if enabled else "记录已关闭。可在这里重新开启。")
    )
    menu.item("recent", "history", "最近打开", detail, recent)
    samples = ActionMenu(menu, "示例与练习")
    samples.item(
        "demo",
        "book",
        "研究论文示例",
        "查看三页原稿与排版后的对照。",
        lambda: w.open_path(ASSETS / "demo.docx", True),
    )
    samples.item("practice", "image", "识别练习", "分清图片字母、图片公式和插图。", w.open_practice)
    samples.item(
        "number-lab", "numbers", "编号练习", "两章都有「表1」，试着选对引用目标。", w.open_number_lab
    )
    menu.item(
        "samples", "read", "示例与练习", "用内置文稿练习识别、编号和校对。", samples, enabled=not w._exporting
    )
    if w.source and not w.source.demo:
        menu.addSeparator()
        menu.item(
            "reload",
            "refresh",
            "重新读取原稿",
            "在 Word 里改过原稿时，读取刚保存的版本。",
            lambda: w.open_path(w.source.original),
            enabled=not w._exporting,
        )
        menu.item(
            "reset",
            "undo",
            "重新识别并重置调整…",
            "从头识别这份文稿，确认后清除手动调整。",
            w._reset_document,
            enabled=w.analyze_button.isEnabled(),
        )
    return menu


def tools_menu(w):
    menu = ActionMenu(w, "工具与设置")
    menu.item(
        "recognize",
        "spark",
        "核对识别结果…",
        "保留已有选择，返回检查标题和图片用途。",
        w.revisit,
        "Ctrl+R",
        enabled=w.analyze_button.isEnabled(),
    )
    menu.item(
        "numbers",
        "numbers",
        "重排图表和公式编号…",
        "先预览新旧编号，再核对正文中的引用。",
        w._numbers,
        "Ctrl+6",
        enabled=w.numbers_btn.isEnabled(),
    )
    compare = w.compare_btn.isEnabled()
    menu.item(
        "compare",
        "compare",
        "逐项校对改动…",
        "对照每一处改动，标记已经检查的项目。" if compare else "有可校对的排版改动时可用。",
        w._compare,
        "Ctrl+7",
        enabled=compare,
    )
    proof = ActionMenu(menu, "分页预览")
    ready = bool(w.result and not w._opening)
    proof.item(
        "proof",
        "eye",
        "查看最新分页",
        "已有最新预览时直接显示，避免重复等待。",
        w.manual_proof,
        "F5",
        enabled=ready,
    )
    proof.item(
        "refresh",
        "refresh",
        "重新生成分页",
        "忽略已有预览。更换字体或打印机后使用。",
        lambda: w.manual_proof(True),
        "Ctrl+F5",
        enabled=ready,
    )
    cache = len(w.proof_store.records)
    proof.item(
        "clear-cache",
        "history",
        "清除历史预览",
        f"清理本次会话的 {cache} 份缓存，保留当前对照。" if cache else "本次会话还没有历史预览。",
        w._clear_proofs,
        enabled=cache,
    )
    menu.item("pagination", "file", "分页预览", "查看、重新生成或清理历史预览。", proof)
    menu.addSeparator()
    menu.item(
        "styles",
        "library",
        "自定义风格…",
        "收藏一个段落的格式，换文稿也能用。",
        w._styles,
        "Ctrl+J",
        enabled=ready,
    )
    menu.item(
        "theme", "palette", "工作台外观…", "更换界面配色，文稿颜色保持不变。", w._appearance, "Ctrl+Shift+T"
    )
    menu.item("preferences", "tune", "偏好设置…", "设置自动分页、最近记录和动画。", w._preferences, "Ctrl+,")
    help_menu = ActionMenu(menu, "帮助与更新")
    help_menu.item("tour", "spark", "操作教程", "跟随工作台上的提示练习常用操作。", w.tour.start, "Shift+F1")
    help_menu.item("manual", "read", "使用手册与快捷键", "按关键词查找操作步骤和快捷键。", w._manual, "F1")
    help_menu.addSeparator()
    help_menu.item(
        "updates", "download", "软件更新…", "检查新版本或设置自动更新。", w._check_update, "Ctrl+U"
    )
    menu.item("help", "help", "帮助与更新", "操作教程、使用手册和软件更新。", help_menu)
    return menu


def link_menu(stage, parent=None):
    menu = ActionMenu(parent or stage, "对照滚动方式")
    current_mode = stage.content_sync if stage.sync.isChecked() else None
    for key, value, icon, title, detail in (
        ("content", True, "link", "按内容联动", "尽量对齐同一段文字，适合排版后页码变化时。"),
        ("page", False, "file", "按页码联动", "两边一起翻到同一页，方便核对整页布局。"),
        ("independent", None, "unlink", "独立滚动", "只滚动当前一侧，另一侧留在原处。"),
    ):
        action = menu.item(key, icon, title, detail, lambda v=value: stage._set_link(v))
        action.setCheckable(True)
        action.setChecked(value == current_mode)
    return menu


def export_menu(w):
    menu = ActionMenu(w, "导出副本")
    for k, image, title, detail in (
        ("word", "word", "排版后的 Word…", "另存为可编辑的 DOCX，保留原稿。"),
        ("pdf", "file", "排版后的 PDF…", "按最新分页导出，适合阅读和打印。"),
        ("report", "changes", "排版清单…", "导出改动和原文摘录，分享前请检查内容。"),
        ("before", "copy", "原稿副本…", "保存未排版的 Word 副本，方便对照。"),
    ):
        if k == "before":
            menu.addSeparator()
        menu.item(k, image, title, detail, lambda key=k: w.export_file(key), "Ctrl+S" if k == "word" else "")
    return menu


def profile_menu(panel):
    menu = ActionMenu(panel, "管理排版方案")
    custom = panel.schemes.currentData() in panel.custom_names
    for k, image, title, detail, shortcut in (
        ("wizard", "new", "新建排版模板…", "跟随向导逐步设置整份文稿的格式。", "Ctrl+N"),
        ("library", "library", "浏览方案库…", "比较内置模板与已保存的方案。", "Ctrl+T"),
        ("save", "save", "另存为新方案…", "保存当前整套规则，不含单独改过的段落。", "Ctrl+Shift+S"),
        ("learn", "spark", "从 Word 提取样式…", "选择一份样稿，只提取可识别的排版属性。", ""),
        ("import", "tray", "导入排版方案…", "从 JSON 读取方案，也支持旧版 v4 模板。", ""),
        ("export", "export", "导出当前方案…", "把规则保存为 JSON，方便在其他电脑使用。", ""),
        ("reset", "undo", "还原当前方案", "恢复已保存的设置，保留单段调整。", ""),
        (
            "delete",
            "close",
            "删除自定义方案…",
            "删除所选方案，已导出的文件不变。" if custom else "内置方案不能删除。",
            "",
        ),
    ):
        if k in ("learn", "reset"):
            menu.addSeparator()
        menu.item(
            k,
            image,
            title,
            detail,
            lambda key=k: panel.action.emit(key),
            shortcut,
            enabled=k != "delete" or custom,
        )
    return menu
