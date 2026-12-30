"""为全新构建的文件夹版附上离线指南、实机自检样稿和运行库许可。"""

from __future__ import annotations

import argparse
import base64
from importlib.metadata import distribution
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio import NAME, VERSION
from studio.session import State, create_source, calculate
from studio.review import report_html
from studio.docxio import digest
from studio.visual import ASSETS
from scripts.exercise_guide import exercise_guide


def offline_guide(check):
    html = (ROOT / "scripts" / "guide.html").read_text(encoding="utf8")
    html = html.replace("{{logo}}", (ASSETS / "logo.svg").read_text(encoding="utf8"))
    field_shots = (
        "long-pages",
        "math",
        "gallery",
        "caption-settings",
        "formula-settings",
        "file-menu",
        "tools-menu",
        "formula-size",
        "formula-minimum",
        "symbol",
        "renumber",
        "chapter-review",
        "focus-links",
        "focus-math",
        "themes",
    )
    for stem in (
        "styles",
        "workspace",
        "recognition",
        "wizard",
        "outline",
        "comparison",
        "sampling",
        "tutorial",
        "library",
        "revision",
        *field_shots,
    ):
        folder = (ROOT / "docs") if stem in field_shots else check
        data = (folder / (stem + ".png")).read_bytes()
        if not data.startswith(b"\x89PNG") or len(data) < 5000:
            raise RuntimeError("自检截图异常，请重新运行 --self-check")
        uri = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        html = html.replace("{{" + stem + "}}", uri)
    html = html.replace("{{version}}", VERSION)
    if re.search(r"\{\{[\w-]+\}\}", html):
        raise RuntimeError("指南未完整生成")
    return html


def licenses(directory):
    directory.mkdir(exist_ok=True)
    lines = ["章序 Studio " + VERSION + "  ·  运行库版本及随包许可文本", ""]
    path = Path(sys.base_prefix) / "LICENSE.txt"
    if path.exists():
        shutil.copyfile(path, directory / "Python-LICENSE.txt")
    lines.append("CPython " + sys.version.split()[0])
    for name in ("PyQt6", "PyQt6-Qt6", "PyQt6-sip", "lxml", "pywin32", "pyinstaller", "pypdfium2", "lz4"):
        d = distribution(name)
        lines.append(name + " " + d.version)
        for f in d.files or []:
            if name == "pypdfium2" and len(f.parts) > 2 and f.parts[1] == "licenses":
                dest = directory / name / Path(*f.parts[2:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(d.locate_file(f), dest)
                continue
            if re.fullmatch(r"(?:COPYING|LICENSES?|NOTICE)(?:\.txt)?", f.name, re.I):
                filename = name + "-" + "-".join(f.parts[-2:])
                if not filename.lower().endswith(".txt"):
                    filename += ".txt"
                shutil.copyfile(d.locate_file(f), directory / filename)
    (directory / "组件清单.txt").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def prepare(app, check):
    if (
        not (app / (NAME + ".exe")).is_file()
        or not (app / "_internal" / "studio" / "resources" / "demo.docx").exists()
    ):
        raise ValueError("请选择打包后的应用文件夹。")
    info = json.loads((check / "result.json").read_text(encoding="utf8"))
    if (
        info.get("version") != VERSION
        or not info.get("ok")
        or not info.get("temporary_files_cleared")
        or not info.get("lossless_cache")
        or digest(check / "sample.docx") != info.get("sha256")
        or digest(check / "numbered.docx") != info.get("numbered_sha256")
        or info.get("numbers") != {"renumbered": 9, "word_refs": 2, "manual_refs": 5}
    ):
        raise RuntimeError("未找到匹配且通过的安装自检结果")
    if any(
        digest(a) != digest(app / "_internal" / "studio" / "resources" / a.name)
        for a in ASSETS.iterdir()
        if a.is_file()
    ):
        raise RuntimeError("随包资源与源码目录不一致")
    guide = offline_guide(check)
    exercise = exercise_guide(VERSION)
    examples = app / "示例文稿"
    examples.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        s = create_source(ASSETS / "demo.docx", Path(tmp), True)
        state = State()
        result, cached = calculate(s, s.next_path(), state, lambda *a: None)
        if not cached or digest(result.path) != digest(check / "sample.docx"):
            raise RuntimeError("排版成品与安装自检或分页缓存不一致，请重新生成随包样稿")
        for name, src in [
            ("01 原稿.docx", s.snapshot),
            ("02 排版稿.docx", check / "sample.docx"),
            ("03 原稿分页.pdf", cached[0]),
            ("04 排版后分页.pdf", cached[1]),
            ("06 工程报告分页.pdf", ASSETS / "engineering.pdf"),
            ("08 混合图形与无样式标题.docx", ASSETS / "exercise.docx"),
        ]:
            shutil.copyfile(src, examples / name)
        (examples / "05 排版清单.html").write_bytes(report_html(s, state, result, ("Word", *info["pages"])))
        from studio.presets import ENGINEERING, preset

        report, report_proof = calculate(s, s.next_path(), State(preset(ENGINEERING)), lambda *a: None)
        if not report_proof or report_proof[1].name != "engineering.pdf":
            raise RuntimeError("工程报告分页与当前排版不一致")
        shutil.copyfile(report.path, examples / "07 工程报告版.docx")
    (app / "使用指南.html").write_text(guide, encoding="utf8")
    (app / "混排识别对照.html").write_text(exercise, encoding="utf8")
    from scripts.make_layout_report import create

    create(examples / "09 题注与公式练习.docx")
    shutil.copyfile(ASSETS / "renumber.docx", examples / "10 跨章编号与手打引用.docx")
    shutil.copyfile(check / "numbered.docx", examples / "11 选择第二章后的结果.docx")
    shutil.copyfile(ROOT / "docs" / "numbering-comparison.pdf", examples / "12 三页编号对照.pdf")
    shutil.copyfile(ROOT / "docs" / "chapter-review.docx", examples / "13 按章核对练习.docx")
    shutil.copyfile(ROOT / "docs" / "chapter-result.docx", examples / "14 按章核对示例结果.docx")
    licenses(app / "第三方许可")
    from studio.installer import make_manifest

    make_manifest(app)


def archive(app, dest):
    if not dest.parent.is_dir():
        dest.parent.mkdir(parents=True)
    if dest.is_relative_to(app) or dest.suffix.lower() != ".zip":
        raise ValueError("压缩包应保存在应用文件夹之外")
    paths = sorted(p for p in app.rglob("*") if p.is_file())
    with ZipFile(dest, "x", compression=ZIP_DEFLATED, compresslevel=6) as z:
        for p in paths:
            z.write(p, p.relative_to(app.parent).as_posix())
    with ZipFile(dest) as z:
        if len(z.namelist()) != len(paths) or z.testzip():
            raise RuntimeError("压缩包校验失败")
    print(dest, len(paths), sum(p.stat().st_size for p in paths), dest.stat().st_size, digest(dest))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path, help="全新构建的 PyInstaller 文件夹")
    parser.add_argument("check", type=Path, help="对应的 studio-check-* 目录")
    parser.add_argument("--zip", type=Path, help="可选，目标 ZIP 必须尚不存在")
    args = parser.parse_args()
    prepare(args.app.resolve(), args.check.resolve())
    if args.zip:
        archive(args.app.resolve(), args.zip.resolve())
