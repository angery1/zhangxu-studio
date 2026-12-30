"""人工复核、交付清单与快捷键。"""

from __future__ import annotations
from datetime import datetime
from html import escape

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QPlainTextEdit, QTextBrowser, QGridLayout, QFrame, QScrollArea, QWidget

from .themes import skin, theme_css
from . import NAME, VERSION
from .visual import button, label, box, Combo, setname, glyph, line, A, ElidedLabel, SP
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
        return {"auto": "自动", "000000": "黑色"}.get(v, "#" + str(v))
    if name == "cn":
        return {"simsun": "宋体", "simhei": "黑体", "kaiti": "楷体", "fangsong": "仿宋"}.get(
            str(v).lower(), str(v)
        )
    if name in ("size", "tracking"):
        return f"{v:g} 磅"
    if name == "align":
        return ALIGNS.get(v, v)
    if isinstance(v, bool):
        return "是" if v else "否"
    return str(v)


def indicators(s):
    extra = (
        f"（含 {s['image_math']} 个图片公式），{s.get('symbols', 0)} 个图片符号"
        if s.get("image_math") or s.get("symbols")
        else ""
    )
    return (
        f"{s['headings']} 个标题，最深 {s['max_level']} 级。"
        f"{s['formulas']} 个公式{extra}，{s['figures']} 个图形（含 {s['charts']} 个图表），"
        f"{s['tables']} 张表，{s['fields']} 个原有域，{s['bookmarks']} 处书签。"
    )


def report_html(source, state, result, proof=None, locations=None, confirmed=(), compared=()):
    """独立离线清单。所有来自文档的字符串只进入转义后的文本节点。"""
    s = result.stats
    locations = locations or {}
    confirmed = set(confirmed)
    compared = set(compared)
    pages = (
        f"{proof[0]} 分页，原稿 {proof[1]} 页，排版后 {proof[2]} 页。" if proof else "尚无可用的完整分页。"
    )
    memo = " ".join(result.notices) if result.notices else "正文、公式、图形、域代码与书签已通过保护校验。"
    cols = ("文档位置", "段落类别", "原稿摘录", "识别依据", "原稿格式", "排版后格式", "改动与核对事项")
    rows = []
    counts = {}
    for b in result.blocks:
        if not b.visible_content or not (
            b.modified
            or b.review
            or b.skipped
            or b.locked
            or b.id in state.overrides
            or b.assets
            or b.id in state.accepted
        ):
            continue
        label = LABELS[b.role]
        counts[label] = counts.get(label, 0) + 1
        todo = "  ".join(
            filter(None, ("单独调整" if b.local else "", b.outcome, b.review, "、".join(b.modified)))
        )
        if not todo and b.locked:
            todo = "受保护，保留原样"
        loc = f"#{b.id + 1}" + (f" · 表内第 {b.row + 1} 行" if b.table >= 0 else "")
        original, page = locations.get(b.id, ("", ""))
        if original or page:
            loc += f"\n第 {original or '—'} → {page or '—'} 页"
        if page in confirmed:
            loc += "\n已确认该页"
        if b.id in compared:
            loc += "\n已核对此项"
        if b.number_note:
            if b.number_note not in todo:
                todo = b.number_note + "  " + todo
            todo += "  改后摘录  " + b.after_display[:135]
        flags = " ".join(
            x
            for x, on in (
                ("change", b.modified),
                ("warn", b.review),
                ("keep", b.skipped),
                ("local", b.local),
                ("lock", b.locked),
                ("confirmed", page in confirmed),
                ("checked", b.id in compared),
                ("number", bool(b.number_changes)),
                ("typed", "手打引用" in b.number_changes),
                ("wordref", "交叉引用" in b.number_changes),
            )
            if on
        )
        basis = " / ".join(
            [b.reason] + [f"{a.fmt} · {a.label}" + ("（手动）" if a.manual else "") for a in b.assets]
        )
        entry = (loc, label, b.display[:100], basis, summary(b.original), summary(compute_target(b)), todo)
        rows.append(
            f'<tr class="{flags}" data-page="{page}">'
            + "".join("<td>" + escape(str(v)) + "</td>" for v in entry)
            + "</tr>"
        )
    categories = "".join(
        f'<option value="{escape(key)}">{escape(key)}（{cnt}）</option>' for key, cnt in counts.items()
    )
    page_opts = ""
    if proof and locations:
        page_opts = (
            '<select id="page" aria-label="按排版后的页码筛选"><option value="">全部页码</option>'
            + "".join(f'<option value="{i}">第 {i} 页</option>' for i in range(1, proof[2] + 1))
            + "</select>"
        )
    flow = "，".join(
        f"{name} {s[key]} {unit}"
        for key, name, unit in (
            ("pictures_fitted", "等比缩小图形", "处"),
            ("tables_fitted", "收窄表格", "张"),
            ("tables_kept", "短表尽量同页", "张"),
            ("toc_fitted", "调整目录", "项"),
            ("page_refs", "可核对的内部页码", "处"),
        )
        if s.get(key)
    )
    if flow:
        flow += "。"
    reviewed = f"已在当前会话确认 {len(confirmed)} / {proof[2]} 页。" if proof and locations else ""
    return (
        """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>排版清单 · 章序 Studio</title><style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1650px;background:#f5f5f7;color:#1d1d20;font:15px/1.65 "MiSans","Microsoft YaHei",sans-serif;padding:36px 3vw}
h1{font-size:26px;line-height:1.4;margin:10px 0 20px;overflow-wrap:anywhere}header{color:#0762cc;font-weight:650}
section{padding:16px 22px;border:1px solid #e7e8ec;border-radius:14px;background:white}
p{margin:4px 0}small,output{color:#545962}table{background:white;border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:12px 10px;vertical-align:top;text-align:left;min-width:80px;overflow-wrap:anywhere;border-bottom:1px solid #e5e7ea}
td:first-child{white-space:pre-line;color:#555c66;min-width:119px;font-variant-numeric:tabular-nums}
th{position:sticky;top:0;background:#e8edf4;color:#333841}tbody tr:hover{background:#eff6ff}tr.warn{background:#fff5e4}code{overflow-wrap:anywhere}
nav[hidden]{display:none}nav{display:flex;align-items:center;flex-wrap:wrap;gap:10px;padding:18px 0}
input,select,button{border:1px solid #e0e2e7;background:white;border-radius:9px;padding:7px 12px;font:inherit;font-size:14px;color:#222}
input{flex:1;min-width:180px}button,select{cursor:pointer}button{color:#0762cc}output{font-size:14px}
input:focus-visible,button:focus-visible,select:focus-visible{outline:2px solid #148aff}footer{padding-top:18px}
@media(max-width:850px){main{overflow:auto}table{min-width:980px}}
@media print{body{padding:0;background:white}nav{display:none}th{position:static}main{overflow:visible}table{min-width:0;font-size:10px}td,th{padding:5px}tr,section{break-inside:avoid}@page{size:A4 landscape;margin:12mm}}
</style></head><body>"""
        + f"<header>章序 Studio　/　排版清单</header><h1>{escape(source.title)}</h1><section>"
        f"<p><b>{escape(state.profile.name)}</b>　·　{datetime.now():%Y-%m-%d %H:%M}　·　{escape(pages)}{reviewed}</p>"
        f"<p>{indicators(s)}</p><p>调整 {s['changed']} 项，新增 {s['added']} 处题注，改变 {s['margins']} 个分节的页边距。"
        f"待核对 {s['review']} 项。逐项校对已看 {len(compared)} 项。{flow}</p><p>{escape(memo)}</p>"
        f"<small>原稿 SHA-256　<code>{escape(source.fingerprint)}</code><br>已核对正文之外的 {s['parts']} 个文件部件。"
        "位置编号含空段和单元格。页码按原稿 → 排版稿列出，表示预览中的物理页，仅供定位。原稿摘录可能包含旧页码。</small></section>"
        '<nav hidden id="bar"><input id="q" type="search" autocomplete="off" placeholder="搜索摘录、位置或修改项" aria-label="搜索清单">'
        '<select id="cat" aria-label="按类别筛选"><option value="">全部类别</option>'
        + categories
        + "</select>"
        '<select id="flag" aria-label="按状态筛选"><option value="">全部状态</option><option value="change">已调整</option><option value="local">单独调整</option>'
        '<option value="warn">待核对</option><option value="keep">已保留</option><option value="lock">受保护</option><option value="confirmed">所在页已确认</option>'
        '<option value="checked">本项已核对</option><option value="number">重编号与引用</option>'
        '<option value="typed">手打引用</option><option value="wordref">Word 交叉引用</option></select>'
        + page_opts
        + '<button id="reset">重置</button><output id="total" aria-live="polite"></output></nav>'
        "<main><table><thead><tr>"
        + "".join(f"<th>{c}</th>" for c in cols)
        + "</tr></thead><tbody>"
        + "".join(rows)
        + f"</tbody></table></main><footer><small>章序 Studio {VERSION}　·　本机生成，含原稿摘录，请妥善保管。</small></footer>"
        + """<script>
const get=id=>document.getElementById(id), rows=Array.from(document.querySelectorAll("tbody tr"))
const q=get("q"),cat=get("cat"),flag=get("flag"),page=get("page")
function filter(){
  const v=q.value.trim().toLowerCase()
  let n=0
  for(const tr of rows){
    const show=(!cat.value||tr.cells[1].textContent===cat.value)&&(!flag.value||tr.classList.contains(flag.value))&&
      (!page||!page.value||tr.dataset.page===page.value)&&(!v||tr.textContent.toLowerCase().includes(v))
    tr.hidden=!show
    if(show)n++
  }
  get("total").textContent=n+" / "+rows.length+" 项"
}
get("bar").hidden=false
get("bar").addEventListener("input",filter)
get("reset").onclick=()=>{for(const el of [q,cat,flag,page])if(el)el.value="";filter();q.focus()}
filter()
</script></body></html>"""
    ).encode("utf8")


class AuditDialog(QDialog):
    """结构校验和人工检查进度分开显示，手动确认仅对当前分页有效。"""

    def __init__(self, parent, result, proof, confirmed, has_index, ends):
        super().__init__(parent)
        from PyQt6.QtWidgets import QProgressBar
        from .visual import GREEN, ALIGN

        self.action = None
        self.setWindowTitle("检查结果")
        self.setMinimumWidth(470)
        self.resize(548, min(570, max(425, parent.height() - 60)))
        s = result.stats
        root = box(self, True, 20, 12)
        head = box(gap=8)
        head.addWidget(glyph("shield", GREEN, 23))
        head.addWidget(label("文档结构校验通过", "title"))
        head.addStretch()
        head.addWidget(
            label(
                f"排版 {result.elapsed:.2f} 秒", "dimPill", "仅统计识别、排版和文档校验，不含等待分页的时间。"
            )
        )
        root.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = setname(QWidget(), "panel")
        self.scroll.setWidget(panel)
        root.addWidget(self.scroll, 1)
        body = box(panel, True, (0, 0, 6, 0), 12)

        def note(layout, text, kind="caption"):
            item = label(text, kind)
            item.setWordWrap(True)
            item.setSizePolicy(SP.Ignored, SP.Preferred)
            layout.addWidget(item)

        def section(title, symbol):
            header = box(gap=6)
            header.addWidget(glyph(symbol, A, 16))
            header.addWidget(label(title, "bold"))
            header.addStretch()
            body.addLayout(header)
            return header

        def action(target, caption, kind="link"):
            btn = button(caption, kind=kind)
            btn.clicked.connect(lambda: self._finish(target))
            return btn

        metrics = setname(QFrame(), "well")
        grid = box(metrics, margin=(6, 10, 6, 10), gap=1)
        for key, title in (
            ("headings", "标题"),
            ("formulas", "公式"),
            ("figures", "图形"),
            ("tables", "表格"),
            ("fields", "原有域"),
        ):
            if grid.count():
                grid.addWidget(line(True))
            col = box(vertical=True, gap=1)
            number = label(f"{s[key]:,}", "count")
            name = label(title, "small")
            for w in (number, name):
                w.setAlignment(ALIGN.AlignCenter)
                col.addWidget(w)
            grid.addLayout(col, 1)
        body.addWidget(metrics)
        if s["formulas"] or s["figures"] or s["tables"]:
            quick = box(gap=9)
            if s["formulas"]:
                quick.addWidget(action("math", "公式对照    Ctrl+4", "flat"))
            if any(b.role in ("picture", "table") for b in result.blocks):
                quick.addWidget(action("gallery", "图表对照    Ctrl+5", "flat"))
            if quick.count():
                body.addLayout(quick)
        note(
            body,
            f"已核对原有文字、公式、图形、域代码、{s['bookmarks']} 处书签和正文之外的 {s['parts']} 个文件部件。图形含 {s['charts']} 个原生图表。",
        )
        body.addWidget(line())
        edits = section("版式调整", "changes")
        edits.addWidget(action("changes", f"查看 {s['changed']:,} 项"))
        if s["changed"]:
            edits.addWidget(action("compare", "逐项校对"))
        items = []
        for key, desc in (
            ("renumbered", "重排 {} 个编号"),
            ("manual_refs", "同步 {} 处手打引用"),
            ("seq_preserved", "保护 {} 个独立序号"),
            ("word_refs", "同步 {} 处交叉引用"),
            ("numbers_kept", "按确认保留 {} 处编号或引用"),
            ("margins", "调整 {} 个分节的边距"),
            ("pictures_fitted", "等比缩小 {} 个图形"),
            ("tables_fitted", "收窄 {} 张表"),
            ("tables_kept", "为 {} 张短表设置同页"),
            ("table_notes_kept", "关联 {} 处表后说明"),
            ("toc_fitted", "整理 {} 条目录"),
            ("added", "新增 {} 处题注"),
        ):
            if s.get(key):
                items.append(desc.format(s[key]))
        if items:
            note(body, "，".join(items) + "。")
        body.addWidget(line())
        pages = section("人工检查", "eye")
        if proof:
            pages.addWidget(action("pages", "继续逐页确认" if len(confirmed) < proof[2] else "查看页面"))
            row = box(gap=7)
            row.addWidget(
                label(f"{proof[0]} 分页    原稿 {proof[1]} 页   →   排版后 {proof[2]} 页", "captionDark")
            )
            row.addStretch()
            row.addWidget(
                label(
                    f"已确认 {len(confirmed)} / {proof[2]} 页",
                    "success" if len(confirmed) == proof[2] else "caption",
                )
            )
            body.addLayout(row)
            progress = QProgressBar()
            progress.setRange(0, proof[2])
            progress.setValue(len(confirmed))
            progress.setFixedHeight(5)
            progress.setTextVisible(False)
            progress.setAccessibleName("人工逐页确认进度")
            body.addWidget(progress)
        else:
            if not result.proof_block:
                pages.addWidget(action("proof", "生成分页"))
            note(body, "当前版式还没有可用的分页。请在定稿前检查公式、图表和分节。", "amber")
        if ends:
            body.addWidget(action("ends", f"检查 {ends} 个可能存在段尾孤字的段落"))
        if s["review"]:
            body.addWidget(action("review", f"核对 {s['review']} 条识别提示"))
        if count := s.get("page_refs"):
            note(
                body,
                f"检测到 {count} 处内部引用页码。"
                + (
                    "导出时仅同步本次 Word 分页能确认的数字。"
                    if has_index
                    else "本次未取得可同步的页码，请在 Word 中核对。"
                ),
                "caption" if has_index else "amber",
            )
        for info in result.notices:
            note(body, info, "caption" if info.startswith("已保留已有域") else "amber")
        if result.proof_block:
            note(body, result.proof_block, "amber")
        body.addStretch()
        root.addWidget(line())
        bar = box(gap=8)
        bar.addWidget(action("save", "导出排版清单", "flat"))
        bar.addStretch()
        done = button("完成", kind="primary")
        done.clicked.connect(self.accept)
        bar.addWidget(done)
        root.addLayout(bar)

    def _finish(self, target):
        self.action = target
        self.accept()


class BlockDialog(QDialog):
    def __init__(self, parent, b, state):
        super().__init__(parent)
        self.setWindowTitle("段落核对")
        self.resize(570, min(668, max(438, parent.height() - 68)))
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
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = setname(QWidget(), "panel")
        scroll.setWidget(inner)
        fields = box(inner, True, (0, 0, 6, 0), 10)
        lay.addWidget(scroll, 1)
        reason = label("  ·  ".join(v for v in (b.reason, b.style and "原样式 " + b.style) if v), "caption")
        reason.setWordWrap(True)
        fields.addWidget(reason)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(b.display)
        text.setMaximumHeight(78 if b.heading else 100)
        text.setMinimumHeight(60)
        fields.addWidget(text)
        if b.review or b.outcome:
            l = label(b.review or b.outcome, "amber" if b.review else "caption")
            l.setWordWrap(True)
            fields.addWidget(l)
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
            ("tracking", "字距"),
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
            grid.addWidget(ElidedLabel(v1, "caption"), row, 1)
            grid.addWidget(ElidedLabel(v2, "accent" if v1 != v2 else "caption"), row, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        if b.kind == "paragraph" and (not b.locked or b.modified) and b.role != "picture":
            fields.addWidget(table)
        else:
            table.deleteLater()
        l = label("、".join(b.modified) if b.modified else "当前未修改此项。", "caption")
        l.setWordWrap(True)
        fields.addWidget(l)
        fields.addStretch()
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
            foot.addWidget(
                label(
                    "仅按已确认的编号方案更新引用。"
                    if b.number_changes
                    else "保留域和链接，仅调整版式。"
                    if b.modified
                    else "此处含保护对象，已保留。",
                    "success",
                )
            )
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
                    "点「打开文档」右侧的箭头，进入「示例与练习」。用「识别练习」核对 6 处疑点，用「编号练习」试改跨章引用。要直接试排，打开「研究论文示例」，按 Ctrl + T 选择「工程报告」。",
                ),
                (
                    "打开文档和工具与设置分别在哪里用",
                    "左上角「打开文档」旁的箭头可找最近文档、练习和原稿操作。右上角「工具与设置」（小窗口显示「工具」）可核对识别结果、重排编号、逐项校对、刷新分页和调整偏好。操作教程、使用手册和软件更新在「帮助与更新」里。",
                ),
                (
                    "换成自己的文稿",
                    "将已保存的 DOCX 拖进窗口，或按 Ctrl + O。文稿在本机处理。旧版 .doc 需先用本机 Office 转换副本。",
                ),
                (
                    "先核对内容，再排版",
                    "打开自己的文件后会先进行全文识别。选择「待判定」查看建议和原稿上下文，用 Enter 确认，Ctrl + K 保留原样。没有待判定项后，按 Ctrl + Enter 套用所选方案。要更正判定，按 Ctrl + R 返回。内置示例可以直接体验排版。",
                ),
                (
                    "要重新读取、重新识别还是只更正一个判断",
                    "在 Word 里改过文件并已保存，选「打开文档」旁的「重新读取原稿」。要从头判断并舍弃当前调整，选「重新识别并重置调整」，取消会返回原工作台。只需更正个别判断时按 Ctrl + R，保留已有选择。",
                ),
                (
                    "只改一处",
                    "点击左侧大纲或页面上的文字，选右侧「仅此段」。输入新字号，按回车。选择「同类段落」可修改同一类文字。正在输入时按 Esc 恢复原值，退出编辑后按 Esc 取消选择。",
                ),
                (
                    "如何选择字号、行距和单位",
                    "点数值右边的箭头，或按 Alt + ↓ 展开常用值。字号可直接输入「小四」「12」或「10.5 磅」。行距先选倍数、固定值或最小值，再选数值。按 ↑ ↓ 微调，Enter 确认，Esc 取消本次输入。确认后按 Ctrl + Z 撤销排版。",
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
                    "保存和复用单个段落的风格",
                    "在排版页选中一个段落，按 Ctrl + J。可读取原段格式，或直接改字体、行距和缩进。命名后保存到本机。按 Ctrl 或 Shift 多选后，可只应用给所选段落，也可把它作为同类段落的统一格式。Ctrl + Z 撤销应用。风格可单独导入、导出。",
                ),
                (
                    "检查更新和自动安装",
                    "在「工具与设置」的「帮助与更新」里选择「软件更新」，或按 Ctrl + U 查看当前版本和更新说明。默认手动检查。选自动提醒或自动下载后，启动时每天最多自动检查一次。安装在正常退出后进行。完整解压并保留文件夹名「章序 Studio」，请将个人文稿存放在程序目录之外。更新不会上传文档。",
                ),
                (
                    "七步创建模板",
                    "按 Ctrl + N。选择起点，设置页面保护、正文、标题、图表与公式、摘要与文献，最后预览并命名。选中标题级别后，可把格式复制到下一级。按 Ctrl + P 放大合成示例。保存后可在方案库的「我的」里找到。",
                ),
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
                    "没有设置标题样式时",
                    "根据「一、」「第一章」「1.1」「1.1.1」等章号和上下级关系判断层级，保留原有文字和编号。到「标题与大纲」核对层级，遗漏的行可在「全部内容」中搜索并指定为一至九级标题。",
                ),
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
                    "快速翻页与返回",
                    "按 Ctrl + G 输入页码，回车跳转。单击 Word 生成的目录或内部引用，按 Alt + ← 返回、Alt + → 前进。只跟随当前 PDF 内的有效跳转。",
                ),
                (
                    "逐页确认和横向页",
                    "按 Ctrl + 3 查看缩略图，选「仅横向页」检查宽表。切换到「排版后」或「对照」，按 Ctrl + Enter 确认当前排版页并继续。选「未确认」补看漏页。确认只对本次分页有效，刷新或更换版式后重新检查。",
                ),
                (
                    "F7 检查段尾孤字",
                    "待排版稿定位完毕后按 F7。仅列出能唯一定位、末行只剩一个汉字和标点的普通正文。可以单独勾选，先收紧 0.2 磅试排，检查换行和后续页码。已有手动字距、手动换行或公式的段落会跳过。按 Ctrl + Z 撤销。",
                ),
                (
                    "逐段查看公式和图表",
                    "按 Ctrl + 4 对照已定位的带编号公式，按 Ctrl + 5 查看图题上方和表格开头的节选。可分别筛选改动状态和类别。双击回到对应页面。未定位的公式、复杂图文、浮动图及跨页表格请核对整页。",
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
                    "怎样减少重复等待",
                    "F5 显示当前结果或补齐分页。完整文稿一致时可复用本次打开软件以来的结果。要重新调用本机分页引擎，请按 Ctrl + F5。修改字体安装或打印设置后建议强制刷新。在「工具与设置」的「分页预览」下可清除本次打开软件以来的历史预览，当前页面仍然可看。",
                ),
                (
                    "大文件与动画",
                    "按 Ctrl + 逗号或选「工具与设置」里的「偏好设置」。关闭「自动生成分页预览」并保存，集中改完再按 F5。也可开启「减少动态效果」，减少切换和改动高亮的动画。",
                ),
            ),
        ),
        (
            "公式和图表",
            "formula",
            (
                (
                    "字母和公式是图片时",
                    "识别页中点击缩略图放大。按 Ctrl + P 单独查看原稿分页。字母选「行内符号」，算式选「图片公式」。同段多张图片可以逐个核对。图文同段时，若有图形选「原样」或「插图」，会保留整段原有布局。软件结合尺寸、位置、替代文字、题注与编号推断用途，不做 OCR，也不将图片转换为可编辑公式。",
                ),
                (
                    "环绕型与 PDF",
                    "从「浮动与环绕」核对锚点和环绕方式。SVG 可使用文档中的备用图。独立 PDF 图片仅看第一页，嵌入的 PDF 对象仅看原有预览。看不清的对象可以按 Ctrl + K 保留原样。",
                ),
                (
                    "图1、图1-1、表2-1 和续表",
                    "在「图表公式」或新建模板里分别设置图题和表题。例子「表2-1 各站测距误差」使用标签后无空格、题名前半角一格。默认保留已有数字，重编号请按 Ctrl + 6。带书签或域时保留连接符。「表2-1中的数据」是正文。Ctrl + 5 对照结果。",
                ),
                (
                    "公式与编号",
                    "在「图表公式」里找到「独立公式」。字号可选「小四 · 12 磅」等，最小行距可选「18 磅」等。它是下限，遇到较高的分式或矩阵，Word 会自动加高这一行。两项都能选「保留原稿」。简单右侧编号可随版心靠右。行内公式跟随正文，旧式 EQ 域、MathType、公式布局表和复杂编号会受保护。疑似纯文本算式请在识别页确认。按 Ctrl + 4 查看分式、矩阵和上下标，若有裁切请增大最小行距并核对整页。",
                ),
                (
                    "表格跨页",
                    "「短表尽量同页」适用于行数少且估计高度不到半页的规则表格。开启「短表带上首段说明」后，只在表后第一段明确引用本表或属于表注时尝试同页。长表可打开「跨页重复首行表头」和「尽量避免跨页断行」。三线表会保留顶线、表头下线和底线，合并单元格等复杂表会跳过部分操作。",
                ),
                (
                    "宽图、宽表和横向分节",
                    "在「图表公式」打开「宽图和宽表适应版心」，按各节有效宽度收窄普通宽表、等比缩小独立内嵌图和图表。不会放大小图。分栏、浮动、旋转、裁剪及公式布局表需要人工检查。可在「全文」选中表格本身并保留原样。",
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
                    "同步内部引用页码",
                    "「工程报告」会调整普通自动目录的右侧制表位和行距。「导出时同步引用页码」仅适用于本机 Word 最新分页能确认的内部十进制 PAGEREF。锁定域、罗马页码和没有可靠结果的页码保留原值。页眉页脚、标题文字和特殊题注编号请在 Word 复核。",
                ),
                (
                    "查阅排版清单",
                    "导出菜单中的 HTML 清单可离线搜索，按类别、状态或排版后页码筛选。确认进度按导出时的排版稿统计。摘录来自原稿，可能带有排版前的页码。",
                ),
                (
                    "文稿和样稿的区别",
                    "打开文稿时创建临时工作副本，正常退出后清理。「提取样式」在内存读取 DOCX，方案不记录样稿名称、路径、正文或插图。",
                ),
                (
                    "在本机留下什么",
                    "在「工具与设置」的「偏好设置」中管理最近文档。关闭记录或清空记录会移除最近路径和已记住的排版调整，点击保存才生效。关闭「记住每份文档的调整」会清空保存的调整，保留最近路径。原文件和当前工作台不受影响。导出的 HTML 清单含文稿摘录，请妥善保管。",
                ),
            ),
        ),
        (
            "编号与校对",
            "numbers",
            (
                (
                    "第二章的表1改成表2-1",
                    "确认全文识别后按 Ctrl + 6。选「按章」，勾选需要的图题、表题或公式。默认从一级标题读取原章号，如「第二章」「二、」「2」。单章报告可在「首章号」选择或输入 2。章内的图、表、公式分别从 1 开始，支持 2-1、2.1 或全文连续。只重排已有编号，题名不变。",
                ),
                (
                    "同名、手打引用与续表",
                    "Word REF 按书签定位，手打「见表1」「如图1所示」「式（1）」按类型和原编号匹配。续表沿用主表编号。两章都有表1、缺少对应题注、裸括号或省略标签时，请看原句，选实际目标后点「采用该目标」，也可以保留原文。按 F6 前往下一处。未处理完疑点无法应用。",
                ),
                (
                    "按章核对重复引用",
                    "展开引用目标，可按章节、题名和新旧编号查找。两处以上的手打引用在各自章节内只有一个同号候选时，可点「按章核对」。初始不选中任何项。请读原句和题注，勾选正确的建议，再点「采用」。筛选不会取消先前的勾选。含跨章提示的段落请逐条判断。",
                ),
                (
                    "保留原稿和撤销",
                    "默认不改号。应用后 Ctrl + Z 撤销整次操作，再开 Ctrl + 6 可还原原稿编号。调整标题类别或保护范围会触发重新核对。受保护的域、图片内部数字、修订、文本框、脚注、页眉页脚、目录和特殊编号请在 Word 复核。导出副本后可在 Word 更新域并核对，手打引用仍为普通文字。",
                ),
                (
                    "局部、整页和文字",
                    "按 Ctrl + 7 打开「逐项校对改动」（原「聚焦校对」），按「仅引用」「编号与引用」「公式」「图表与题注」等筛选。局部按对应段落显示原稿与排版稿的实际分页节选，整页可检查移页。无法可靠定位时只比较文字。Alt + ↑ / ↓ 切换，Ctrl + Enter 核对并继续。定位到文稿用 Ctrl + L。改动核对与整页确认分别统计，改动核对只保留到下一次排版。",
                ),
                (
                    "切换工作台外观",
                    "按 Ctrl + Shift + T，用数字 1 到 6 预览配色，Esc 取消。保存后下次启动沿用。工作台外观不更改文字颜色、排版方案、预览和导出。",
                ),
            ),
        ),
        (
            "快捷键",
            "tune",
            (
                (
                    "文稿",
                    "Ctrl + O  打开　　 Ctrl + S  导出 Word 副本\nCtrl + T  方案库　　 Ctrl + Shift + S  保存为新方案\nCtrl + N  新建模板　　 Ctrl + R  返回全文识别\nCtrl + J  自定义风格　　 Ctrl + U  检查更新\nCtrl + 逗号  偏好设置",
                ),
                (
                    "编辑",
                    "Ctrl + Z  撤销　　 Ctrl + Y  重做　　 Esc  取消选择\nCtrl + F  搜索全文　　 Alt + ↑ / ↓  切换本次改动",
                ),
                (
                    "核对",
                    "F6  下一项　　 Shift + F6  上一项　　 F5  查看或生成分页\nCtrl + F5  强制重新分页　　 Ctrl + P  识别页查看原稿\nPgUp / PgDn  翻页　　 Ctrl + 0  适合整页",
                ),
                (
                    "页面",
                    "Ctrl + G  跳页　　 Ctrl + 3  页面缩略图\nCtrl + 4  公式对照　　 Ctrl + 5  图表对照\nCtrl + 6  重排编号　　 Ctrl + 7  逐项校对\nCtrl + Shift + T  工作台外观\nCtrl + Enter  确认并继续　　 F7  段尾孤字\nAlt + ← / →  引用跳转历史",
                ),
                (
                    "界面",
                    "Ctrl + 1 / 2  切换两侧面板　　 F11  专注预览\nShift + F1  操作教程　　 F1  使用手册",
                ),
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
        skin(
            self.list,
            "QListWidget{background:#F7F8FA;padding:10px 6px;} QListWidget::item{padding-left:8px;border-radius:7px;margin:2px;} QListWidget::item:selected{background:#DFECFF;color:#0666CF;font-weight:600;} QListWidget::item:hover{background:#ECEEF2;}",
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
        skin(self.content, "QTextBrowser{background:white;padding:12px 15px;}")
        body.addWidget(self.content, 1)
        main.addLayout(body, 1)
        main.addWidget(line())
        row = box(margin=(18, 10, 18, 10), gap=7)
        row.addWidget(label("文稿在本机处理", "caption"))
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
                    rows.append(
                        "<h3>" + escape(key) + "</h3><p>" + escape(body).replace("\n", "<br/>") + "</p>"
                    )
            if rows:
                results.append("<h2>" + title + "</h2>" + "".join(rows))
        doc = "<style>h2{font-size:20px;color:#1D1D20;margin:3px 0 16px;} h3{font-size:15px;color:#252729;margin:15px 0 5px;}p{font-size:14px;color:#4B5058;line-height:150%;margin:0 0 10px;}</style>"
        self.content.setHtml(
            theme_css(doc)
            + ("".join(results) or "<h3>没有找到相关说明</h3><p>请换一个词，或选择左侧目录。</p>")
        )
        self.content.verticalScrollBar().setValue(0)


def help_dialog(parent):
    d = GuideDialog(parent)
    repeat = d.exec() == QDialog.DialogCode.Accepted
    d.deleteLater()
    if repeat:
        parent.tour.start()
