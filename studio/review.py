"""人工复核、交付清单与快捷键。"""

from __future__ import annotations
from datetime import datetime
from html import escape

from PyQt6.QtWidgets import QDialog, QPlainTextEdit, QTextBrowser, QGridLayout, QFrame

from . import NAME, VERSION
from .visual import button, label, box, Combo, setname, glyph, line, A, ElidedLabel
from .presets import LABELS, ALIGNS
from .stage import compute_target, line_description, summary


def visible(d, name):
    v = d.get(name)
    if name == "line":
        return line_description(d) or "继承"
    if v is None:
        return "继承"
    if name in ("before", "after"):
        return f"{v:g} " + ("行" if d.get(name + "_unit") == "line" else "磅")
    if name == "indent":
        return f"{v:g} 字符"
    if name == "color":
        return "自动" if v == "auto" else "#" + str(v)
    if name == "size":
        return f"{v:g} 磅"
    if name == "align":
        return ALIGNS.get(v, v)
    if isinstance(v, bool):
        return "是" if v else "否"
    return str(v)


def indicators(s):
    return (
        f"{s['headings']} 个标题，最深 {s['max_level']} 级。"
        f"{s['formulas']} 个公式，{s['figures']} 个图形（含 {s['charts']} 个图表），"
        f"{s['tables']} 张表，{s['fields']} 个原有域，{s['bookmarks']} 处书签。"
    )


def report_html(source, state, result, proof=None):
    s = result.stats
    memo = (
        "、".join(result.notices)
        if result.notices
        else "原件中的文字、公式、图形、固定域内容与书签已经过保护校验。"
    )
    cols = ("文档位置", "段落类别", "原稿摘录", "识别依据", "应用前", "应用后", "改动与核对事项")
    rows = []
    for b in result.blocks:
        if b.role == "blank" or not (b.modified or b.review or b.skipped or b.locked or b.id in state.overrides):
            continue
        todo = "  ".join(filter(None, ("单独调整" if b.local else "", b.outcome, b.review, "、".join(b.modified))))
        if not todo and b.locked:
            todo = "受保护，保留原样"
        loc = f"#{b.id + 1}" + (f" · 表内第 {b.row + 1} 行" if b.table >= 0 else "")
        if b.table >= 0 and b.role == "cell":
            loc = f"#{b.id + 1} · 表内第 {b.row + 1} 行"
        row = [
            loc,
            LABELS[b.role],
            b.display[:100],
            b.reason,
            summary(b.original),
            summary(compute_target(b)),
            todo,
        ]
        rows.append('<tr class="warn">' if b.review else "<tr>")
        rows += ["<td>" + escape(str(v)) + "</td>" for v in row] + ["</tr>"]
    pages = f"{proof[0]} 分页，原稿 {proof[1]} 页，排版后 {proof[2]} 页。" if proof else "未关联已核对的分页结果。"
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>排版清单 · 章序 Studio</title><style>
body{margin:0 auto;max-width:1450px;background:#f6f7fb;color:#222c42;font:15px/1.65 "MiSans","Microsoft YaHei",sans-serif;padding:36px 3vw}
h1{font-size:26px;margin:12px 0 18px}header{color:#5155c7;font-weight:bold}
section{padding:16px 22px;border:1px solid #e0e3ec;border-radius:12px;background:white}
p{margin:5px 0}small{color:#5b6580}table{margin:22px 0;background:white;border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:12px 10px;vertical-align:top;text-align:left;min-width:60px;word-break:break-word;border-bottom:1px solid #e2e6ed}
th{position:sticky;top:0;background:#e9ecf8;color:#353a6c}tr.warn{background:#fff5e4}code{overflow-wrap:anywhere}
@media print{body{padding:0;background:white}th{position:static}tr,section{break-inside:avoid}@page{size:A4 landscape;margin:12mm}}
</style><body>"""
        + f"<header>章序 Studio　/　排版清单</header><h1>{escape(source.title)}</h1><section>"
        f"<p><b>{escape(state.profile.name)}</b>　·　{datetime.now():%Y-%m-%d %H:%M}　·　{escape(pages)}</p>"
        f"<p>{indicators(s)}</p><p>调整 {s['changed']} 项，新增 {s['added']} 处题注，更新 {s['margins']} 个分节的页边距。"
        f"待人工核对 {s['review']} 项。</p><p>{escape(memo)}</p>"
        f"<small>原文件 SHA-256　<code>{source.fingerprint}</code><br>正文之外 {s['parts']} 个包条目已逐项核对。"
        "位置编号包含空段、表格及单元格。应用前为可解析的样式属性，最终外观以 Word 分页为准。</small></section>"
        "<table><thead><tr>"
        + "".join(f"<th>{x}</th>" for x in cols)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + f"</tbody></table><small>章序 Studio {VERSION}　·　本地生成，清单含文稿摘录。</small></body></html>"
    ).encode("utf8")


class BlockDialog(QDialog):
    def __init__(self, parent, b, state):
        super().__init__(parent)
        self.setWindowTitle("段落核对")
        self.resize(570, 575)
        self.setMinimumWidth(500)
        self.command = None
        self.b = b
        lay = box(self, True, 22, 12)
        hd = box(gap=9)
        hd.addWidget(glyph("lock" if b.locked else "file", A))
        hd.addWidget(label(LABELS[b.role], "title"))
        hd.addWidget(label(f"文档位置 {b.id + 1}", "dimPill"))
        hd.addStretch()
        lay.addLayout(hd)
        reason = label("  ·  ".join(v for v in (b.reason, b.style and "原样式 " + b.style) if v), "caption")
        reason.setWordWrap(True)
        lay.addWidget(reason)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(b.display)
        text.setMaximumHeight(100)
        text.setMinimumHeight(60)
        lay.addWidget(text)
        if b.review or b.outcome:
            l = label(b.review or b.outcome, "amber" if b.review else "caption")
            l.setWordWrap(True)
            lay.addWidget(l)
        table = setname(QFrame(), "well")
        grid = QGridLayout(table)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        for col, title in enumerate(("属性", "原稿", "排版后")):
            grid.addWidget(label(title, "captionDark"), 0, col)
        target = compute_target(b)
        props = [
            ("cn", "中文字体"),
            ("en", "西文字体"),
            ("size", "字号"),
            ("bold", "加粗"),
            ("align", "对齐"),
            ("italic", "斜体"),
            ("color", "颜色"),
            ("line", "行距"),
            ("before", "段前"),
            ("after", "段后"),
            ("indent", "首行缩进"),
        ]
        for row, (k, desc) in enumerate(props, 1):
            grid.addWidget(label(desc, "caption"), row, 0)
            v1, v2 = visible(b.original, k), visible(target, k)
            grid.addWidget(ElidedLabel(v1, "captionDark"), row, 1)
            grid.addWidget(ElidedLabel(v2, "accent" if v1 != v2 else "captionDark"), row, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        if b.kind == "paragraph" and not b.locked and b.role != "picture":
            lay.addWidget(table)
        l = label("、".join(b.modified) if b.modified else "当前未修改此项。", "caption")
        l.setWordWrap(True)
        lay.addWidget(l)
        lay.addStretch()
        if not b.locked and b.kind == "paragraph" and b.role != "picture":
            row = box(gap=10)
            row.addWidget(label("指定为"))
            self.choices = Combo({k: LABELS[k] for k in state.profile.rules})
            self.choices.choose(b.hint or b.role if (b.hint or b.role) in state.profile.rules else "body")
            row.addWidget(self.choices, 1)
            confirm = button("应用类别", kind="flat")
            confirm.clicked.connect(lambda: self._command(("role", self.choices.currentData())))
            row.addWidget(confirm)
            lay.addLayout(row)
        lay.addWidget(line())
        foot = box(gap=9)
        if not b.locked:
            keep = button("恢复自动" if b.skipped else "保留原样", kind="flat")
            keep.clicked.connect(lambda: self._command(("keep", not b.skipped)))
            foot.addWidget(keep)
            if b.id in state.overrides and not b.skipped:
                reset = button("恢复识别", kind="flat")
                reset.clicked.connect(lambda: self._command(("keep", False)))
                foot.addWidget(reset)
        else:
            foot.addWidget(label("此处含保护对象，已保留。", "success"))
        foot.addStretch()
        done = button("关闭", kind="primary")
        done.clicked.connect(self.reject)
        foot.addWidget(done)
        lay.addLayout(foot)

    def _command(self, value):
        self.command = value
        self.accept()


class GuideDialog(QDialog):
    """可检索的本地操作手册。只显示内置说明，不读取当前文稿。"""

    TOPICS = (
        (
            "开始排版",
            "folder",
            (
                (
                    "用示例练习一次",
                    "按 Ctrl + T，在方案库选择「工程报告」。查看标题、正文和题注的参数，点「应用方案」。下面的改动栏会说明本次影响的范围。按 Ctrl + Z 回到科研论文版。",
                ),
                (
                    "换成自己的文稿",
                    "将已保存的 DOCX 拖进窗口，或按 Ctrl + O。文稿在本机处理。旧版 .doc 需先用本机 Office 转换副本。",
                ),
                (
                    "只改一处",
                    "点击左侧大纲或页面上的文字，选右侧「仅此段」。输入新字号，按回车。选择「同类段落」可修改同一类文字。按 Esc 取消选择。",
                ),
                (
                    "只处理指定样式",
                    "选择「按需排版」，所有样式初始关闭。在右侧选择一类并打开开关。若只想规范章节，使用「仅规范标题」。",
                ),
            ),
        ),
        (
            "方案与取样",
            "library",
            (
                (
                    "打印用黑字",
                    "工程报告对正文、标题、表格文字、题注和普通列表使用黑字。其他方案可点「统一黑字」。受保护内容、图表和超链接可能保留原色。",
                ),
                (
                    "从样稿提取格式",
                    "先打开要排版的文稿，再点击「提取样式」选择已排好的 DOCX。可勾选类别、页边距、统一黑字。建议给方案起一个不含文稿信息的名字。",
                ),
                (
                    "如何选择样本",
                    "按每类段落最常见的明确格式取值。未读到的属性沿用当前方案，未勾选的类别默认不改。检测到横向页换边时，页边距选项会标注。",
                ),
                (
                    "保存与复用",
                    "Ctrl + Shift + S 另存当前方案。方案包含类别和页面设置，不含逐段调整。通过方案标题旁的「···」可导入或导出 JSON，兼容旧版模板。",
                ),
            ),
        ),
        (
            "大纲与核对",
            "tree",
            (
                (
                    "定位四至九级标题",
                    "逐层展开大纲。点击即在两侧定位，双击查看识别依据。用 Ctrl + F 搜索文字，用筛选按钮按类别或状态查看。左下角图标可快速找公式和图表。",
                ),
                (
                    "改正标题级别",
                    "按 F6 跳到需核对项。用底部类别框指定标题级别，或点「保留原样」。按 Ctrl 或 Shift 多选后右击，可以批量处理。",
                ),
                (
                    "编号和大纲",
                    "修改大纲级别时已有自动编号定义保持原样。标题跳级、重新编号、特殊附录或手打序号，请在 Word 里确认显示。",
                ),
            ),
        ),
        (
            "预览与改动",
            "compare",
            (
                (
                    "两份真实分页",
                    "「对照」显示原稿和排版稿。默认按共同段落联动，右击「联动」可改为按页码。按住 Ctrl 滚轮缩放，双击切换到适合宽度，拖动平移。",
                ),
                (
                    "本次改了哪里",
                    "下方改动栏统计相邻两次成功排版之间的差异。按 Alt + ↑ / ↓ 逐处定位。点击「逐处查看」只列本次涉及的项目，卡片左右始终比较原稿与当前版。",
                ),
                (
                    "为什么写着上次分页",
                    "当前版式仍在等待分页。用「逐段」先看最新参数，按 F5 刷新真实页面。电脑未安装 Word 时尝试 LibreOffice，分页可能不同。没有可用组件时仍可导出 DOCX。",
                ),
                (
                    "大文件与动画",
                    "通过「打开文档」旁的箭头关闭自动分页，集中修改后再按 F5。也可勾选「减少动态效果」，关闭切换和高亮的过渡。",
                ),
            ),
        ),
        (
            "公式和图表",
            "formula",
            (
                (
                    "公式与编号",
                    "独立公式、MathType / OLE 和公式布局表默认保留。含行内公式的固定行距默认改为最小值。核对上下标、分式和右端编号。",
                ),
                (
                    "表格跨页",
                    "在「图表」中启用三线表、重复表头或避免断行。复杂表会跳过部分步骤。要保留整张表，在「全文」选表格本身再点「保留原样」。",
                ),
                (
                    "题注和原生图表",
                    "原生图表及嵌入工作簿保留。可选补充 SEQ 题注，仅生成编号，题名仍需填写。已有同类题注时避免混排。",
                ),
            ),
        ),
        (
            "导出与隐私",
            "shield",
            (
                (
                    "定稿前检查",
                    "按 Ctrl + S 另存 Word 副本。请在 Word 更新并检查目录、交叉引用、题注、公式、页眉页脚和分页。若有变化，从最终文稿重新导出 PDF。",
                ),
                (
                    "文稿和样稿的区别",
                    "打开文稿时创建临时工作副本，正常退出后清理。「提取样式」在内存读取 DOCX，方案不记录样稿名称、路径、正文或插图。",
                ),
                (
                    "在本机留下什么",
                    "可从打开菜单关闭或清空最近记录。偏好可保存最近路径、文件摘要、排版规则和段落序号。导出的 HTML 清单含文稿摘录，请妥善保管。",
                ),
            ),
        ),
        (
            "快捷键",
            "tune",
            (
                (
                    "文稿",
                    "Ctrl + O  打开　　 Ctrl + S  导出 Word 副本\nCtrl + T  方案库　　 Ctrl + Shift + S  保存为新方案",
                ),
                (
                    "编辑",
                    "Ctrl + Z  撤销　　 Ctrl + Y  重做　　 Esc  取消选择\nCtrl + F  搜索全文　　 Alt + ↑ / ↓  切换本次改动",
                ),
                (
                    "核对",
                    "F6  下一项　　 Shift + F6  上一项　　 F5  刷新分页\nPgUp / PgDn  翻页　　 Ctrl + 0  适合整页",
                ),
                ("界面", "Ctrl + 1 / 2  切换两侧面板　　 F11  专注预览\nShift + F1  操作教程　　 F1  使用手册"),
            ),
        ),
    )

    def __init__(self, parent):
        from PyQt6.QtWidgets import QListWidget, QListWidgetItem, QLineEdit
        from PyQt6.QtCore import QSize
        from .visual import icon

        super().__init__(parent)
        self.setWindowTitle("使用手册与快捷键")
        self.setMinimumSize(645, 437)
        self.resize(min(798, parent.width() - 36), min(624, parent.height() - 40))
        main = box(self, True)
        top = box(margin=(18, 13, 18, 13), gap=10)
        top.addWidget(glyph("logo", size=30))
        top.addWidget(label(NAME + " 使用手册", "title"))
        top.addWidget(label(VERSION, "dimPill"))
        top.addStretch()
        self.query = QLineEdit()
        self.query.setPlaceholderText("搜索教程，如“公式”")
        self.query.setAccessibleName("搜索教程")
        self.query.setFixedWidth(223)
        self.query.setClearButtonEnabled(True)
        top.addWidget(self.query)
        main.addLayout(top)
        main.addWidget(line())
        body = box()
        self.list = QListWidget()
        self.list.setAccessibleName("手册目录")
        self.list.setFixedWidth(168)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setStyleSheet(
            "QListWidget{background:#F8F9FC;padding:10px 6px;} QListWidget::item{padding-left:8px;border-radius:7px;margin:2px;} QListWidget::item:selected{background:#E8EBFC;color:#4349B5;font-weight:600;} QListWidget::item:hover{background:#EDEFF9;}"
        )
        for title, symbol, items in self.TOPICS:
            item = QListWidgetItem(icon(symbol, A, 16), title)
            item.setSizeHint(QSize(130, 41))
            self.list.addItem(item)
        body.addWidget(self.list)
        self.content = QTextBrowser()
        self.content.setFrameShape(QFrame.Shape.NoFrame)
        self.content.setAccessibleName("操作说明")
        self.content.setOpenExternalLinks(False)
        self.content.setStyleSheet("QTextBrowser{background:white;padding:12px 15px;}")
        body.addWidget(self.content, 1)
        main.addLayout(body, 1)
        main.addWidget(line())
        row = box(margin=(18, 10, 18, 10), gap=7)
        row.addWidget(label("只在本机运行", "caption"))
        row.addStretch()
        tour = button(" 重看操作教程", "read", kind="flat")
        tour.clicked.connect(self.accept)
        row.addWidget(tour)
        close = button("关闭", kind="primary")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        main.addLayout(row)
        self.query.textChanged.connect(self.refresh)
        self.list.currentRowChanged.connect(self.show_topic)
        self.list.itemClicked.connect(lambda _: self.query.clear())
        self.list.setCurrentRow(0)

    def show_topic(self, *_):
        self.query.clear()
        self.refresh()

    def refresh(self, *_):
        term = self.query.text().strip().casefold()
        results = []
        for i, (title, _, items) in enumerate(self.TOPICS):
            if not term and self.list.currentRow() != i:
                continue
            rows = []
            for key, body in items:
                if not term or term in (title + key + body).casefold():
                    rows.append("<h3>" + escape(key) + "</h3><p>" + escape(body).replace("\n", "<br/>") + "</p>")
            if rows:
                results.append("<h2>" + title + "</h2>" + "".join(rows))
        doc = "<style>h2{font-size:20px;color:#1C2335;margin:3px 0 16px;} h3{font-size:15px;color:#29334C;margin:15px 0 5px;}p{font-size:14px;color:#4C586F;line-height:150%;margin:0 0 10px;}</style>"
        self.content.setHtml(
            doc + ("".join(results) or "<h3>没有找到相关说明</h3><p>请换一个词，或选择左侧目录。</p>")
        )
        self.content.verticalScrollBar().setValue(0)


def help_dialog(parent):
    d = GuideDialog(parent)
    repeat = d.exec() == QDialog.DialogCode.Accepted
    d.deleteLater()
    if repeat:
        parent.tour.start()
