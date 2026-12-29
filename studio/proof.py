"""独立进程中的 Word 分页。仅接收 Studio 自建工作目录里的快照。
Office 自动化不在 UI 线程运行。失败时仍可阅读段落对照、导出 DOCX。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def _emit(root, **event):
    with (root / "events.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def _valid_pdf(file):
    if not file.is_file() or file.stat().st_size < 100:
        return False
    with file.open("rb") as s:
        return s.read(5) == b"%PDF-"


def _word_available():
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application\\CLSID") as clsid:
            ident = winreg.QueryValue(clsid, None)
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "CLSID\\" + ident + "\\LocalServer32") as server:
            return "WINWORD.EXE" in str(winreg.QueryValue(server, None)).upper()
    except OSError:
        return False


def _office_path():
    return next(
        (
            str(p)
            for p in [
                shutil.which("soffice"),
                Path(os.environ.get("PROGRAMFILES", "")) / "LibreOffice/program/soffice.exe",
                Path(os.environ.get("PROGRAMFILES(X86)", "")) / "LibreOffice/program/soffice.exe",
            ]
            if p and Path(p).is_file()
        ),
        "",
    )


def _libreoffice(exe, root, pairs, conversion):
    for index, (source, target) in enumerate(pairs):
        if (root / "stop").exists():
            return
        _emit(
            root,
            phase="正在用 LibreOffice 转换副本" if conversion else f"LibreOffice 分页  {index + 1}/{len(pairs)}",
        )
        outdir = root / f"lo{index}"
        outdir.mkdir()
        subprocess.run(
            [
                exe,
                "-env:UserInstallation=" + (root / "lo-user").as_uri(),
                "--headless",
                "--nologo",
                "--norestore",
                "--convert-to",
                "docx" if conversion else "pdf",
                "--outdir",
                str(outdir),
                str(source),
            ],
            capture_output=True,
            check=True,
            timeout=100,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        result = outdir / (source.stem + target.suffix)
        if not result.exists() or not conversion and not _valid_pdf(result):
            raise RuntimeError("LibreOffice 未生成有效页面。")
        result.replace(target)
        _emit(root, complete=index, engine="LibreOffice")


def _word(root, pairs, conversion):
    import pythoncom
    import win32com.client
    import win32process

    pythoncom.CoInitialize()
    app = doc = None
    initial_pids = set(win32process.EnumProcesses())
    try:
        _emit(root, phase="正在启动 Word 分页")
        app = win32com.client.DispatchEx("Word.Application")
        if app.Documents.Count != 0 or app.Visible:
            app = None
            raise RuntimeError("未能获得独立的 Word 实例，未接触已打开的文档。")
        app.Visible = False
        app.DisplayAlerts = 0
        app.ScreenUpdating = False
        app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable，不改动全局信任中心
        while True:
            missing = pythoncom.Missing
            for index, (source, target) in enumerate(pairs):
                if (root / "stop").exists():
                    return
                _emit(
                    root,
                    phase="正在转换旧版 Word 文件"
                    if conversion
                    else (
                        "正在分页 · 原稿 1 / 2"
                        if index == 0 and len(pairs) == 2
                        else "正在分页 · 排版稿 2 / 2"
                        if len(pairs) == 2
                        else "正在准备原稿分页"
                        if (root / "original").exists()
                        else "正在生成排版稿分页"
                    ),
                )
                doc = app.Documents.Open(
                    str(source),
                    False,
                    True,
                    False,
                    "ZhangXu-no-password",
                    missing,
                    False,
                    missing,
                    missing,
                    missing,
                    missing,
                    False,
                    False,
                    missing,
                    True,
                )
                try:
                    try:
                        pid = win32process.GetWindowThreadProcessId(doc.Windows(1).Hwnd)[1]
                        if pid not in initial_pids:
                            _emit(root, owned_pid=pid)
                    except Exception:
                        pass
                    if (root / "stop").exists():
                        return
                    if conversion:
                        # FileFormat 12 = wdFormatXMLDocument. AddToRecentFiles = False.
                        doc.SaveAs2(str(target), 12, False, missing, False)
                        if not target.is_file():
                            raise RuntimeError("Word 未能完成转换。")
                    else:
                        # 先显示 Word 实际统计的页数。不能据此标记 PDF 就绪或放行导出。
                        if (root / "count").exists():
                            try:
                                pages = doc.ComputeStatistics(2)
                                if isinstance(pages, int) and pages > 0:
                                    _emit(root, index=index, page_count=pages)
                            except Exception:
                                pass
                        if (root / "stop").exists():
                            return
                        # 仅导出固定版面。不执行宏，不更新域，不回写原文件。
                        doc.ExportAsFixedFormat(
                            str(target), 17, False, 0, 0, 1, 1, 0, False, False, 1, False, True, False
                        )
                        if not _valid_pdf(target):
                            raise RuntimeError("Word 导出的页面无效。")
                        if (root / "stop").exists():
                            return
                        _emit(root, published=index, engine="Word")
                        if index == len(pairs) - 1 and (root / "check_pages").exists():
                            _emit(root, phase="正在核对目录和交叉引用页码")
                            try:
                                from .references import collect_pages

                                collect_pages(doc, source, target, root / "stop")
                            except Exception:
                                # 页码索引是附加信息。未取得时保留原缓存，不影响已生成的 PDF。
                                _emit(root, page_index=False)
                    _emit(root, complete=index, engine="Word")
                finally:
                    doc.Close(0)
                    doc = None
            if conversion or not (root / "reuse").exists():
                break
            # Publish immediately after close, not after add-in shutdown. A burst of
            # edits shares this private instance for at most 8 s between results.
            _emit(root, ready=True)
            limit = time.monotonic() + 8
            next_path = root / "next.json"
            while time.monotonic() < limit and not (root / "stop").exists():
                if next_path.exists():
                    candidate = (root.parent / json.loads(next_path.read_text(encoding="utf8"))).resolve()
                    if candidate.parent != root.parent or not candidate.name.startswith("proof-"):
                        raise ValueError("分页请求的路径越界。")
                    root = candidate
                    try:
                        pairs, conversion = _inputs(root)
                        if conversion or app.Visible or app.Documents.Count:
                            raise RuntimeError("Word 正在被其他操作使用，已停止复用。")
                    except Exception as exc:
                        _emit(root, error=str(exc)[:220])
                        return
                    break
                time.sleep(0.068)
            else:
                break
    finally:
        if app is not None:
            try:
                if doc is not None:
                    doc.Close(0)
                if not app.Visible and app.Documents.Count == 0:
                    app.Quit(0)
            except Exception:
                pass
        app = doc = None
        pythoncom.CoUninitialize()


def _inputs(root):
    job = json.loads((root / "job.json").read_text(encoding="utf8"))
    conversion = job.get("mode") == "convert"
    pairs = []
    for name in job["names"]:
        source = (root.parent / name).resolve()
        if (
            source.parent != root.parent
            or not source.is_file()
            or source.suffix.lower() != (".doc" if conversion else ".docx")
        ):
            raise ValueError("工作副本无效。")
        pairs.append((source, root / (source.stem + (".docx" if conversion else ".pdf"))))
    if not pairs or len(pairs) > 2:
        raise ValueError("分页请求的文件数有误。")
    return pairs, conversion


def run_job(directory):
    """manifest 和结果都放在单次任务工作区，不依赖打包 GUI 进程的标准流。"""
    root = Path(directory).resolve()
    try:
        pairs, conversion = _inputs(root)
        if _word_available():
            _word(root, pairs, conversion)
        elif exe := _office_path():
            _libreoffice(exe, root, pairs, conversion)
        else:
            raise RuntimeError("未找到 Microsoft Word 或 LibreOffice。")
        _emit(root, done=True)
        return 0
    except Exception as exc:
        detail = str(exc)
        if getattr(exc, "excepinfo", None) and exc.excepinfo[2]:
            detail = str(exc.excepinfo[2])
        for _ in range(100):
            if not (root / "next.json").exists():
                break
            try:
                new_root = (root.parent / json.loads((root / "next.json").read_text(encoding="utf8"))).resolve()
                if new_root.parent != root.parent or new_root == root:
                    break
                root = new_root
            except (OSError, ValueError):
                break
        _emit(root, error=detail[:440] or "后台分页失败。")
        return 2


def make_job(folder: Path, files, conversion=False):
    import tempfile

    root = Path(tempfile.mkdtemp(prefix="proof-", dir=folder))
    (root / "job.json").write_text(
        json.dumps({"mode": "convert" if conversion else "pdf", "names": [p.name for p in files]}), encoding="utf8"
    )
    return root


def arguments(root):
    return (
        [sys.executable]
        if getattr(sys, "frozen", False)
        else [sys.executable, str(Path(__file__).resolve().parents[1] / "main.py")]
    ) + ["--proof-worker", str(root)]


if __name__ == "__main__":
    raise SystemExit(run_job(sys.argv[1]))
