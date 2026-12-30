"""本地安装自检。使用内置稿，隔离设置，不读取最近文件或用户原稿。"""

from __future__ import annotations

from pathlib import Path
import json
import tempfile
import time
import traceback

from PyQt6.QtCore import QTimer, Qt, QEvent
from PyQt6.QtWidgets import QMessageBox

from . import VERSION
from .app import Studio
from .analysis import sample_document
from .sampling import SampleDialog
from .library import ProfileLibrary
from .presets import ENGINEERING
from .visual import ASSETS
from .visual import init_ui, desktop_app
from .session import Settings
from .docxio import digest


def _check_controls(window, wizard):
    from .menus import file_menu, tools_menu
    from .preferences import Preferences

    original = window.state.key()
    for make, required in (
        (file_menu, {"open", "recent", "samples"}),
        (tools_menu, {"recognize", "numbers", "compare", "pagination", "preferences", "help"}),
    ):
        menu = make(window)
        try:
            rows = {a.objectName(): a for a in menu.actions() if not a.isSeparator()}
            if not required <= rows.keys() or not all(a.statusTip() for a in rows.values()):
                raise ValueError("菜单项或操作说明缺失")
            menu.resize(menu.sizeHint())
            if menu.grab().isNull():
                raise ValueError("菜单无法绘制")
        finally:
            menu.deleteLater()
    options = Preferences(window)
    previous = window.cfg.auto
    options.auto.click()
    if options.values()["auto"] == previous:
        raise ValueError("偏好开关无响应")
    options.reject()
    options.deleteLater()
    wizard.goto(4)
    wizard.pick("math")
    for name, value in (("equation_size", 10.5), ("equation_minimum", 18)):
        field = wizard.editor.opts[name]
        model = field.view().model()
        index = model.index(field.findData(value), 0)
        if not index.isValid():
            raise ValueError("公式预设缺失")
        field._picked(index)
        if getattr(wizard.draft.settings, name) != value:
            raise ValueError("向导未使用所选公式预设")
    if window.cfg.auto != previous or window.state.key() != original:
        raise ValueError("预览设置影响了工作台")


def _check_cold_page(view):
    """在自检副本里压缩、还原真实渲染页，确保便携版也带齐了加速库。"""
    from PyQt6.QtCore import QSize
    from .pagecache import PageImages, _codec

    if _codec() is None:
        return False
    cache = PageImages(view)
    try:
        image = view.doc.render(0, QSize(640, 906))
        # 负页码只供这个隔离缓存使用，不改变工作台的可见页或翻页记录。
        key = (-3, 640, 906)
        for number in (-3, -2, -1):
            cache.store((number, 640, 906), image)
        cache._compact_one()
        if cache[key].sizeInBytes() >= image.sizeInBytes() or cache.image(key) != image:
            raise ValueError("离屏页未能无损还原")
        return True
    finally:
        cache.clear()
        cache.timer.deleteLater()


def run(folder):
    root = Path(folder).resolve()
    root.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="studio-check-", dir=root))
    app = desktop_app()
    app.setQuitOnLastWindowClosed(False)
    init_ui(app)
    config = Settings(out / "config")
    config.auto = False
    config.reduce_motion = True
    window = Studio(settings=config)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    area = app.primaryScreen().availableGeometry()
    window.resize(max(1080, min(1536, area.width())), max(640, min(880, area.height() - 32)))
    begin = time.perf_counter()
    log = {"version": VERSION, "ok": False}
    step = 0

    def finish(error=None):
        timer.stop()
        if error:
            log["error"] = str(error)
        else:
            log["ok"] = True
        window.close()
        log["temporary_files_cleared"] = not window.workspace.exists()
        if not log["temporary_files_cleared"]:
            log["ok"] = False
            log.setdefault("error", "临时文件未释放")
        (out / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf8")
        app.exit(0 if log["ok"] else 1)

    def tick():
        nonlocal step
        try:
            if time.perf_counter() - begin > 45:
                finish("自检超时，请检查安装目录。")
                return
            if step == 0 and window.stage.fresh and window.result and not window.tasks:
                if not all(v.num_pages > 0 for v in window.stage.views):
                    raise ValueError("PDF 预览不可用")
                log["stats"] = window.result.stats
                log["pages"] = [v.num_pages for v in window.stage.views]
                log["sample_ready_ms"] = round((time.perf_counter() - begin) * 1000)
                step = 1
            elif step == 1:
                if any(v.index_timer.isActive() for v in window.stage.views):
                    return
                if not window.grab().save(str(out / "workspace.png")):
                    raise ValueError("界面截图未能写入")
                if any(
                    not v.cache or any(img.isNull() for img in v.cache.values()) for v in window.stage.views
                ):
                    raise ValueError("分页渲染为空")
                window.help.click()
                window.tour.go(1)
                step = 20
            elif step == 20:
                if not window.tour.isVisible() or not window.grab().save(str(out / "tutorial.png")):
                    raise ValueError("无法显示操作教程")
                window.tour.stop()
                lib = ProfileLibrary(window, window.cfg, window.state.profile)
                lib.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                lib.show()
                lib.names.setCurrentRow(1)
                app.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                note = lib.behaviour
                if note.height() < note.heightForWidth(note.width()):
                    raise ValueError("方案库的多行说明被裁切")
                lib.grab().save(str(out / "library.png"))
                lib.apply.click()
                selected = lib.pick
                lib.deleteLater()
                if selected != ENGINEERING:
                    raise ValueError("方案库默认顺序有误")
                window._scheme(selected)
                step = 21
            elif step == 21 and window.result_key == window.state.key() and not window.tasks:
                if (
                    not window.stage.fresh
                    or not window.stage.revision.ids
                    or window.stage.views[1].path.name != "engineering.pdf"
                ):
                    raise ValueError("工程报告分页或本次改动列表有误")
                if any(v.index_timer.isActive() for v in window.stage.views):
                    return
                log["report_pages"] = window.stage.views[1].num_pages
                log["report_changes"] = len(window.stage.revision.ids)
                window.stage.marks.click()
                window.stage.recent_next.click()
                step = 22
            elif step == 22:
                if window._selection not in window.stage.revision.ids:
                    raise ValueError("改动导航未定位到实际内容")
                window.grab().save(str(out / "revision.png"))
                window.stage.marks.click()
                window._choose(-1)
                window._pages()
                window.stage.go(0)
                browser = window.nav.browser
                browser.check.click()
                if 0 not in browser.confirmed or window.stage.views[1].current_page() != 1:
                    raise ValueError("确认页面后未正确定位下一页")
                browser.filter.choose("pending")
                if len(browser.model.items) != window.stage.views[1].num_pages - 1:
                    raise ValueError("待确认页数异常")
                browser.filter.choose("all")
                window.nav.segment.buttons["outline"].click()
                window.undo.click()
                step = 23
            elif (
                step == 23
                and window.stage.fresh
                and window.result_key == window.state.key()
                and not window.tasks
            ):
                if any(v.index_timer.isActive() for v in window.stage.views):
                    return
                if window.nav.browser.confirmed:
                    raise ValueError("换版后未重置页面确认")
                window.stage.recent_bar.hide()
                window.nav.view.setCurrentIndex(window.nav.model.index(window.nav.model.lookup[28]))
                if any(v.position()[0] != 1 for v in window.stage.views):
                    raise ValueError("大纲跳转失败")
                step = 10
            elif step == 10:
                window.grab().save(str(out / "outline.png"))
                window.inspector.tabs.buttons["object"].click()
                window.inspector.opts["three_line"].click()
                step = 2
            elif step == 2 and window.result_key == window.state.key() and not window.tasks:
                if "三线表" not in window.result.blocks[31].modified:
                    raise ValueError("表格设置未生效")
                window.undo.click()
                step = 3
            elif (
                step == 3
                and window.stage.fresh
                and window.result_key == window.state.key()
                and not window.tasks
            ):
                window.stage.recent_bar.hide()
                window.stage.show_changes("changes")
                step = 11
            elif step == 11:
                window.grab().save(str(out / "comparison.png"))
                ref = sample_document(ASSETS / "demo.docx")
                dlg = SampleDialog(window, ref, window.state.profile, ref.profile.name)
                dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dlg.show()
                dlg.grab().save(str(out / "sampling.png"))
                dlg._filter("headings")
                picked = dlg.selected_profile()
                dlg.close()
                dlg.deleteLater()
                if picked.rules["body"].enabled or not picked.rules["h6"].enabled:
                    raise ValueError("样稿类别选择异常")
                window.export_file("word", out / "sample.docx")
                step = 4
            elif step == 4 and not window._exporting and not window.tasks:
                if digest(out / "sample.docx") != digest(window.result.path):
                    raise ValueError("导出文稿校验失败")
                log["sha256"] = digest(out / "sample.docx")
                log["tested"] = [
                    "示例文稿",
                    "双栏 PDF",
                    "操作教程",
                    "方案库",
                    "工程报告与改动跳转",
                    "六级标题跳转",
                    "页面确认、待确认筛选和换版复位",
                    "三线表",
                    "撤销",
                    "逐段对照",
                    "样稿取样",
                    "导出副本",
                ]
                from .styles import StyleStudio
                from .updates import UpdatePanel

                profile = window.state.profile
                dialog = StyleStudio(
                    window, config, profile, "body", profile.rules["body"], 1, {"cn": "宋体", "size": 12}
                )
                dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dialog.show()
                dialog.name_edit.setText("正文 · 试验说明")
                if not dialog.save_only() or "正文 · 试验说明" not in Settings(out / "config").styles:
                    raise ValueError("无法保存和还原段落风格")
                dialog.grab().save(str(out / "styles.png"))
                dialog.close()
                dialog.deleteLater()
                log["tested"].append("本机风格保存与重载")
                updates = window._updater()
                panel = UpdatePanel(window, updates)
                panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                panel.show()
                if panel.mode.currentData() != "manual" or updates.task:
                    raise ValueError("更新面板默认应为手动检查")
                panel.grab().save(str(out / "updates.png"))
                panel.close()
                panel.deleteLater()
                log["tested"].append("更新面板与默认离线设置")
                from .coordinates import TextCoordinates

                original = window.stage.views[0]
                batch = TextCoordinates(original.doc, original.path)
                try:
                    if batch.doc is None or not batch.getAllText(0).text() or batch.number != 0:
                        raise ValueError("文字页加速库未能读取示例页面")
                    expected = original.doc.getSelectionAtIndex(0, 0, 8).boundingRectangle()
                    if batch.getSelectionAtIndex(0, 0, 8).boundingRectangle() != expected:
                        raise ValueError("批量定位与页面文字坐标不符")
                finally:
                    batch.close()
                log["tested"].append("文字页批量定位")
                log["lossless_cache"] = _check_cold_page(original)
                if log["lossless_cache"]:
                    log["tested"].append("离屏页无损还原")
                window.open_practice()
                step = 31
            elif step == 31 and window.intake and not window.tasks:
                page = window.intake
                if (
                    not page.source.exercise
                    or not page.source.before_pdf
                    or page.book.counts["levels"] != 9
                    or len(page.book.pending) != 6
                    or page.continue_btn.isEnabled()
                    or not page.preview.isVisible()
                    or list(page.source.folder.glob("typeset-*.docx"))
                ):
                    raise ValueError("练习稿进入识别页的状态异常")
                log["mixed_pending"] = len(page.book.pending)
                window.grab().save(str(out / "recognition.png"))
                page.apply.click()
                page.undo.click()
                if len(page.book.pending) != 6:
                    raise ValueError("未撤销图形用途判定")
                page.redo.click()
                for _ in range(5):
                    page.apply.click()
                if page.book.pending or not page.continue_btn.isEnabled():
                    raise ValueError("识别练习不能完成")
                page.filter("body")
                page.search.setText("GHz")
                if (
                    page.focus_code != "3"
                    or "GHz" not in page.reason.text()
                    or page.book.blocks[1].role != "h2"
                    or page.book.blocks[3].role != "body"
                ):
                    raise ValueError("同号小节与数值的判定有误")
                log["tested"].append("区分 1.1 章节号和 1.1 GHz 测量值")
                page.search.clear()
                page.filter("all")
                from .wizard import TemplateWizard

                dlg = TemplateWizard(window, page.book.state.profile, window.cfg)
                dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dlg.show()
                dlg.goto(3)
                dlg.pick("h5")
                dlg.copy.click()
                if dlg.active != "h6" or dlg.draft.rules["h5"] != dlg.draft.rules["h6"]:
                    raise ValueError("模板向导复制标题失败")
                app.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                dlg.grab().save(str(out / "wizard.png"))
                _check_controls(window, dlg)
                log["tested"].extend(["文件与工具菜单", "取消偏好设置", "公式字号与最小行距预设"])
                dlg.goto(6)
                dlg.name.setText("模板检查")
                dlg.next.click()
                if not dlg.profile or dlg.profile.name != "模板检查":
                    raise ValueError("新模板未能生成")
                dlg.deleteLater()
                log["tested"].extend(["公式、符号与环绕对象判定", "识别页撤销与重做", "新建模板"])
                page.continue_btn.click()
                step = 32
            elif step == 32 and not window._opening and not window.tasks:
                if (
                    not window.source.exercise
                    or not window.stage.fresh
                    or window._proof_info() != ("Word", 2, 2)
                ):
                    raise ValueError("练习稿未能匹配随包的 Word 对照")
                s = window.result.stats
                log["exercise"] = {
                    k: s[k] for k in ("headings", "max_level", "image_math", "symbols", "floating", "review")
                }
                if (
                    s["headings"],
                    s["max_level"],
                    s["image_math"],
                    s["symbols"],
                    s["floating"],
                    s["review"],
                ) != (
                    9,
                    6,
                    3,
                    2,
                    1,
                    0,
                ):
                    raise ValueError("练习稿图形或标题统计异常")
                log["tested"].append("练习稿真实排版")
                window.open_number_lab()
                step = 33
            elif step == 33 and window.intake and not window.tasks:
                if (
                    not window.intake.source.number_lab
                    or window.intake.book.pending
                    or not window.intake.source.before_pdf
                ):
                    raise ValueError("跨章编号练习稿无法打开")
                window.intake.continue_btn.click()
                step = 34
            elif step == 34 and not window._opening and not window.tasks:
                if not window.source.number_lab or window._proof_info() != ("Word", 3, 3):
                    raise ValueError("练习稿分页校验失败")
                from .renumber import preview_catalog
                from .number_dialog import NumberDialog

                dlg = NumberDialog(window, preview_catalog(window.source, window.result))
                dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dlg.resize(1100, 720)
                dlg.show()
                app.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                if dlg.submit.isEnabled() or len(dlg.plan.pending) != 1:
                    raise ValueError("同号表题未要求确认")
                dlg.grab().save(str(out / "renumber.png"))
                from .reference_review import ReferenceReview
                from .target_picker import TargetMenu

                preview = ReferenceReview(dlg, dlg.plan)
                target = dlg.current().suggestion
                if not target or preview.adopt.isEnabled() or preview.model.checked:
                    raise ValueError("章节建议应由用户主动勾选")
                preview.mark_all.click()
                preview.reject()
                preview.deleteLater()
                if dlg.answers or dlg.submit.isEnabled():
                    raise ValueError("取消章节建议后不应留下选择")
                menu = dlg.pick.popup = TargetMenu(dlg.pick)
                menu.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dlg.pick.showPopup()
                menu.search.setText("各站测距")
                if menu.results.rowCount() != 1:
                    raise ValueError("查找题名未能定位对应表格")
                menu.take(menu.view.currentIndex())
                if dlg.pick.currentData() != target or dlg.answers or dlg.submit.isEnabled():
                    raise ValueError("预选目标时不应直接应用")
                log["tested"].extend(["章节核对默认未选和取消", "按题名查找并预选"])
                dlg.shortcuts[1].click()
                dlg.resolve.click()
                if not dlg.submit.isEnabled():
                    raise ValueError("手工指定书签目标失败")
                dlg.submit.click()
                window._apply_numbering(dlg.output)
                dlg.deleteLater()
                step = 35
            elif (
                step == 35
                and not window._processing
                and not window.calc_timer.isActive()
                and window.result_key == window.state.key()
                and not window.tasks
                and all(not v.index_timer.isActive() for v in window.stage.views)
            ):
                s = window.result.stats
                log["numbers"] = {k: s[k] for k in ("renumbered", "word_refs", "manual_refs")}
                if (
                    list(log["numbers"].values()) != [9, 2, 5]
                    or not window.stage.fresh
                    or window.stage.views[1].path.name != "renumber-after.pdf"
                ):
                    raise ValueError("原稿与重编号稿不匹配")
                from shutil import copyfile

                copyfile(window.result.path, out / "numbered.docx")
                log["numbered_sha256"] = digest(out / "numbered.docx")
                log["tested"].extend(["跨章同号消歧", "手打引用与书签引用同步"])
                from .compare import CompareDialog

                idx = next(b.id for b in window.result.blocks if b.number_changes == ("交叉引用",))
                dlg = CompareDialog(window, window.compared, idx)
                dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dlg.show()
                app.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                dlg.show_diff()
                if not all(len(h.paper.slice.rect or ()) == 2 for h in dlg.halves):
                    raise ValueError("引用未准确定位到 PDF")
                dlg.grab().save(str(out / "focus.png"))
                dlg.close()
                dlg.deleteLater()
                log["tested"].append("逐项校对与多处编号定位")
                from .appearance import Appearance
                from .themes import THEMES, current

                dialog = Appearance(window)
                dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                dialog.show()
                for k in THEMES:
                    dialog.cards[k].click()
                    if current() != THEMES[k] or not window.stage.fresh:
                        raise ValueError("主题切换干扰分页")
                dialog.reject()
                dialog.deleteLater()
                if current() != THEMES[window.cfg.theme]:
                    raise ValueError("外观取消失败")
                log["tested"].append("六套工作台外观与撤销")
                finish()
        except Exception:
            finish(traceback.format_exc())

    def error_dialog(_parent, _title, error, *_):
        QTimer.singleShot(0, lambda: finish(error))
        return QMessageBox.StandardButton.Close

    QMessageBox.warning = error_dialog
    timer = QTimer(app)
    timer.timeout.connect(tick)
    timer.start(180)
    window.show()
    return app.exec()


def office_check(folder):
    """手动运行的 Office 集成检查，使用内置稿的临时复本，不读取最近文件。"""
    import shutil
    from zipfile import ZipFile
    from .docxio import MAIN, xml
    from .formatter import fingerprint

    root = Path(folder).resolve()
    root.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="office-check-", dir=root))
    original = out / "星座研究 复测.docx"
    shutil.copyfile(ASSETS / "demo.docx", original)
    start_hash = digest(original)
    app = desktop_app()
    app.setQuitOnLastWindowClosed(False)
    init_ui(app)
    cfg = Settings(out / "prefs")
    cfg.auto = True
    cfg.recent_enabled = False
    cfg.remember = False
    window = Studio(original, settings=cfg)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.resize(1460, 780)
    begin = time.monotonic()
    log = {"version": VERSION, "ok": False}
    phase = 0
    started = begin
    pdf = out / "变更后.pdf"
    word = out / "变更后.docx"
    report = out / "排版清单.html"

    def stop(err=""):
        nonlocal phase
        if phase >= 6:
            return
        if err:
            log["error"] = str(err)
        phase = 6
        window.close()

    def tick():
        nonlocal phase, started
        try:
            now = time.monotonic()
            if phase == 6:
                if window.tasks or window.proof_pool.hosts or window._convert or window._active_proof:
                    return
                if window.workspace.exists():
                    window.close()
                log["temporary_files_cleared"] = not window.workspace.exists()
                log["original_unchanged"] = start_hash == digest(original)
                log["ok"] = bool(
                    log["temporary_files_cleared"] and log["original_unchanged"] and not log.get("error")
                )
                log["elapsed_s"] = round(now - begin, 2)
                (out / "result.json").write_text(
                    json.dumps(log, ensure_ascii=False, indent=2), encoding="utf8"
                )
                timer.stop()
                app.exit(0 if log["ok"] else 1)
                return
            if phase == 0 and window.intake and not window.intake.busy:
                intake = window.intake
                if list(intake.source.folder.glob("typeset-*.docx")):
                    raise ValueError("确认前已有排版稿")
                log["recognition_s"] = round(now - begin, 2)
                log["pending"] = len(intake.book.pending)
                window.grab().save(str(out / "全文识别.png"))
                for _ in range(len(intake.book.pending)):
                    if intake.continue_btn.isEnabled():
                        raise ValueError("存在待判定内容时放行了排版")
                    intake.keep.click()
                if intake.book.pending:
                    raise ValueError("未完成全文判定")
                intake.continue_btn.click()
                return
            if now - begin > 300:
                stop("分页检查超时")
                return
            if (
                window.result
                and not window._processing
                and not window._opening
                and not window.stage.fresh
                and not window._active_proof
                and not window.calc_timer.isActive()
                and not window.proof_timer.isActive()
                and phase in (0, 2)
            ):
                stop(window.stage.doc_state.toolTip() or "分页未完成")
                return
            if phase == 0 and window.stage.fresh:
                if window.source.demo or not window.stage.views[0].path.is_relative_to(window.workspace):
                    raise ValueError("未使用独立的原稿副本")
                log["pages_before_edit"] = window._proof_info()
                log["first_proof_s"] = round(now - begin, 2)
                window.grab().save(str(out / "实时分页.png"))
                window._edit("body", "line", 1.88)
                started = now
                phase = 1
            elif phase == 1 and window.result_key == window.state.key() and not window._processing:
                if window.stage.fresh or not window.stage.stale:
                    raise ValueError("未标识上一次预览")
                window.export_file("pdf", pdf)
                phase = 2
            elif phase == 2 and pdf.exists() and window.stage.fresh and not window._exporting:
                log["pages_after_edit"] = window._proof_info()
                log["refresh_s"] = round(now - started, 2)
                if digest(pdf) != digest(window.stage.views[1].path):
                    raise ValueError("PDF 和所见预览不一致")
                if window.result.blocks[6].target.get("line") != 1.88:
                    raise ValueError("变更未生效")
                window.export_file("word", word)
                phase = 3
            elif phase == 3 and word.exists() and not window._exporting:
                if digest(word) != digest(window.result.path):
                    raise ValueError("DOCX 和所见预览版本不一致")
                with ZipFile(word) as dst, ZipFile(original) as src:
                    if fingerprint(xml(src.read(MAIN))) != fingerprint(xml(dst.read(MAIN))):
                        raise ValueError("受保护内容校验失败")
                    if any(src.read(n) != dst.read(n) for n in src.namelist() if n != MAIN):
                        raise ValueError("非正文部件发生变化")
                log["protected_content_identical"] = True
                window.export_file("report", report)
                phase = 4
            elif phase == 4 and report.exists() and not window._exporting:
                if "1.88" not in report.read_text(encoding="utf8"):
                    raise ValueError("排版清单未体现新行距")
                window.undo.click()
                phase = 5
            elif (
                phase == 5
                and window.stage.fresh
                and not window._processing
                and window.result_key == window.state.key()
            ):
                if window._proof_info() != log["pages_before_edit"]:
                    raise ValueError("撤销后分页未恢复")
                log["restored"] = True
                log["cache_hits"] = window.proof_store.hits
                window.manual_proof()
                if window._active_proof or not log["cache_hits"]:
                    raise ValueError("相同版式未复用已核验的分页")
                stop()
        except Exception:
            stop(traceback.format_exc())

    def error_dialog(_parent, _title, error, *_):
        QTimer.singleShot(0, lambda: stop(error))
        return QMessageBox.StandardButton.Close

    QMessageBox.warning = error_dialog
    timer = QTimer(app)
    timer.timeout.connect(tick)
    timer.start(125)
    window.show()
    return app.exec()
