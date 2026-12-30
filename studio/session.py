"""工作副本、用户偏好、可撤销的排版状态和后台任务。"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field, fields, replace
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from zipfile import ZipFile

from PyQt6 import sip
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal, QProcess

from .docxio import snapshot, atomic_output, digest, DocumentError
from .formatter import format_document
from .presets import Profile, Rule, preset, read_templates, from_data, DEFAULT, BUILTINS
from .proof import arguments, make_job
from .visual import ASSETS, ROOT


def style_data(name, role, rule):
    """单项风格沿用现有段落属性校验，不包含样本文字、来源或路径。"""
    return {"style_schema": 1, "name": name, "role": role, "rule": asdict(rule)}


def read_style(data):
    if not isinstance(data, dict) or data.get("style_schema") != 1:
        raise ValueError("请使用章序导出的单项风格文件。")
    key = data.get("role")
    if not isinstance(key, str) or key not in preset().rules or not isinstance(data.get("rule"), dict):
        raise ValueError("风格类别或格式不完整。")
    p = from_data({"schema": 5, "name": data.get("name"), "rules": {key: data["rule"]}})
    return p.name, key, p.rules[key]


class Settings:
    """只记录路径、窗口选择和用户保存的方案，原稿内容不写入偏好。"""

    def __init__(self, folder=None):
        self.folder = Path(
            folder
            or os.environ.get("ZHANGXU_HOME")
            or Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "ZhangXuStudio"
        )
        self.path = self.folder / "preferences.json"
        self.warnings = []
        self.builtins = {name: preset(name) for name in BUILTINS}
        self.custom = {}
        self.styles = {}
        self.update_mode = "manual"
        self.update_checked = 0
        self.recent = []
        self.drafts = {}
        self.remember = True
        self.auto = True
        self.recent_enabled = True
        self.last = DEFAULT
        self.sizes = []
        self.maximized = True
        self.show_intro = True
        self.reduce_motion = False
        self.theme = "porcelain"
        self._load_legacy()
        if self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf8"))
                if not isinstance(d, dict):
                    raise ValueError("设置格式有误")
                self.recent = [p for p in d.get("recent", []) if isinstance(p, str)][:10]
                self.auto = bool(d.get("auto", True))
                self.remember = bool(d.get("remember", True))
                self.recent_enabled = bool(d.get("recent_enabled", True))
                self.maximized = bool(d.get("maximized", True))
                self.sizes = d.get("sizes", [])
                self.show_intro = bool(d.get("show_intro", True))
                self.reduce_motion = bool(d.get("reduce_motion", False))
                from .themes import valid_theme

                self.theme = valid_theme(d.get("theme"))
                if d.get("update_mode") in ("notify", "install"):
                    self.update_mode = d["update_mode"]
                if isinstance(d.get("update_checked"), int) and 0 < d["update_checked"] <= time.time():
                    self.update_checked = d["update_checked"]
                for data in d.get("styles", []):
                    try:
                        name, role, rule = read_style(data)
                        self.styles[name] = role, rule
                    except (ValueError, TypeError, KeyError, AttributeError):
                        self.warnings.append("一项自定义风格未能读取，请检查备份。")
                        self.damaged = True
                for data in d.get("custom", []):
                    p = from_data(data)
                    if p.name not in self.builtins:
                        self.custom[p.name] = p
                if self.remember and self.recent_enabled:
                    for k, recipe in list(d.get("drafts", {}).items())[-10:]:
                        if len(k) == 64 and isinstance(recipe, dict):
                            self.drafts[k] = recipe
                if d.get("last") in self.profiles:
                    self.last = d["last"]
            except Exception:
                self.warnings.append("本地偏好有误，已恢复可读取的设置。")
                self.damaged = True

    def _load_legacy(self):
        seen = set()
        sources = [ASSETS / "legacy.json", ROOT.parent / "templates.json"]
        if getattr(sys, "frozen", False):
            exe = Path(sys.executable).parent
            sources.append(exe / "templates.json")
            if exe.parent.name.lower() == "dist" and (exe.parent.parent / "main_v4.py").is_file():
                sources.append(exe.parent.parent / "templates.json")
        for path in sources:
            if not path.is_file() or path.resolve() in seen:
                continue
            seen.add(path.resolve())
            try:
                for profile in read_templates(path):
                    name = "旧版 · " + profile.name
                    profile.name = name[:56]
                    self.builtins[profile.name] = profile
            except Exception:
                self.warnings.append(f"旧版模板 {path.name} 未完全载入。")

    @property
    def profiles(self):
        return self.builtins | self.custom

    def unique(self, name):
        name = name.strip()[:50] or "我的方案"
        if name not in self.profiles:
            return name
        i = 2
        while f"{name} ({i})" in self.profiles:
            i += 1
        return f"{name} ({i})"

    def add_recent(self, path):
        if self.recent_enabled:
            self.recent = [str(path)] + [f for f in self.recent if Path(f) != path][:9]

    def remember_document(self, source, state):
        if not source or source.demo or not self.recent_enabled or not self.remember:
            return
        self.drafts.pop(source.fingerprint, None)
        self.drafts[source.fingerprint] = state.recipe()
        while len(self.drafts) > 10:
            self.drafts.pop(next(iter(self.drafts)))

    def recall(self, source):
        if source.demo or not self.remember or not self.recent_enabled:
            return None
        recipe = self.drafts.get(source.fingerprint)
        if not recipe:
            return None
        try:
            state = State.restore(recipe)
            if state.profile.name in self.profiles:
                return state
        except (KeyError, TypeError, ValueError, AttributeError):
            self.drafts.pop(source.fingerprint, None)
        return None

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        if getattr(self, "damaged", False) and self.path.exists():
            atomic_output(self.path, self.folder / f"preferences-{time.time_ns()}.bak")
            self.damaged = False
        data = {
            "recent": self.recent if self.recent_enabled else [],
            "auto": self.auto,
            "remember": self.remember,
            "drafts": self.drafts if self.recent_enabled and self.remember else {},
            "recent_enabled": self.recent_enabled,
            "last": self.last,
            "maximized": self.maximized,
            "show_intro": self.show_intro,
            "reduce_motion": self.reduce_motion,
            "theme": self.theme,
            "sizes": self.sizes,
            "custom": [v.data() for v in self.custom.values()],
            "styles": [style_data(name, *definition) for name, definition in self.styles.items()],
            "update_mode": self.update_mode,
            "update_checked": self.update_checked,
        }
        atomic_output(
            json.dumps(data, ensure_ascii=False, indent=2).encode("utf8"), self.path, overwrite=True
        )


@dataclass
class State:
    profile: Profile = field(default_factory=preset)
    overrides: dict = field(default_factory=dict)
    kept: set = field(default_factory=set)
    local: dict = field(default_factory=dict)
    media: dict = field(default_factory=dict)
    accepted: set = field(default_factory=set)
    numbering: dict = field(default_factory=dict)

    def recipe(self):
        return {
            "profile": self.profile.data(),
            "overrides": self.overrides.copy(),
            "kept": sorted(self.kept),
            "local": deepcopy(self.local),
            "media": self.media.copy(),
            "accepted": sorted(self.accepted),
            "numbering": deepcopy(self.numbering),
        }

    @classmethod
    def restore(cls, raw):
        profile = from_data(raw["profile"])

        def idx(k):
            n = int(k)
            if n < 0 or n > 2_000_000:
                raise ValueError("段落位置有误")
            return n

        overrides = {
            idx(k): v for k, v in raw["overrides"].items() if v in profile.rules or v in ("list", "equation")
        }
        kept = {idx(k) for k in raw["kept"]}
        local = {}
        allowed = {f.name for f in fields(Rule)}
        for k, updates in raw["local"].items():
            if not isinstance(updates, dict) or not set(updates).issubset(allowed):
                raise ValueError("单段格式记录有误")
            # 使用与模板导入相同的类型、单位和范围校验。
            data = {"name": "局部", "schema": 5, "rules": {"body": updates}}
            check = from_data(data).rules["body"]
            local[idx(k)] = {key: getattr(check, key) for key in updates}
        from .media import CHOICES

        media = {}
        for key, value in raw.get("media", {}).items():
            i, _, j = str(key).partition(":")
            if value in CHOICES or value == "aside":
                media[f"{idx(i)}:{idx(j)}"] = value
        state = cls(profile, overrides, kept, local, media, {idx(i) for i in raw.get("accepted", [])})
        if raw.get("numbering"):
            from .renumber import settings

            cfg = raw["numbering"]
            if not isinstance(cfg, dict) or not cfg.get("stamp"):
                raise ValueError("缺少编号表标识")
            state.numbering = settings(**cfg)
        return state

    def key(self):
        # JSON 的 12 和 12.0 表示同一个 Word 字号。统一后，读取旧方案不会使预览缓存失效。
        def canonical(v):
            if isinstance(v, dict):
                return {k: canonical(x) for k, x in v.items()}
            if isinstance(v, float) and v.is_integer():
                return int(v)
            return v

        obj = [
            canonical(self.profile.data()),
            self.overrides,
            sorted(self.kept),
            canonical(self.local),
            self.media,
            sorted(self.accepted),
        ]
        if self.numbering:
            obj.append(self.numbering)
        return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf8")).hexdigest()


class History:
    def __init__(self):
        self.undo = deque(maxlen=50)
        self.redo = deque(maxlen=50)
        self.last_change = None
        self.last_time = 0

    def checkpoint(self, state, group=None):
        now = time.monotonic()
        if group is None or self.last_change != group or now - self.last_time > 0.65:
            self.undo.append(deepcopy(state))
        self.last_time, self.last_change = now, group
        self.redo.clear()

    def step(self, state, backwards=True):
        source, target = (self.undo, self.redo) if backwards else (self.redo, self.undo)
        self.last_change = None
        if not source:
            return state
        target.append(deepcopy(state))
        return source.pop()


@dataclass
class Source:
    original: Path
    snapshot: Path
    folder: Path
    fingerprint: str
    demo: bool = False
    converted: bool = False
    restored: bool = False
    before_pdf: Path | None = None
    proofs: dict = field(default_factory=dict)
    before_engine: str = ""
    before_key: str = ""
    early_pages: int = 0
    original_error: str = ""
    plan: object = None
    parts: object = None
    questions: dict = field(default_factory=dict)
    reusable: bool = True

    def unresolved(self, state):
        from .media import holds_text

        for code, (idx, table, inline_keys) in self.questions.items():
            if idx in state.kept or table in state.kept or state.overrides.get(table) == "equation":
                continue
            if ":" in code:
                if code not in state.media:
                    return True
            elif (
                idx not in state.accepted
                and idx not in state.overrides
                and not holds_text(inline_keys, state.media)
            ):
                return True
        return False

    revision: int = 0

    @property
    def number_lab(self):
        return self.demo and self.original == ASSETS / "renumber.docx"

    @property
    def exercise(self):
        return self.number_lab or (self.demo and self.original == ASSETS / "exercise.docx")

    @property
    def title(self):
        if self.number_lab:
            return "跨章编号与手打引用.docx"
        if self.exercise:
            return "混合图形与无样式标题.docx"
        return "低轨星座协同观测方法研究.docx" if self.demo else self.original.name

    def next_path(self):
        self.revision += 1
        return self.folder / f"typeset-{self.revision}.docx"

    def export_default(self, ext):
        if self.demo:
            directory = Path.home() / "Documents"
            if not directory.exists():
                directory = Path.home()
            stem = Path(self.title).stem
        else:
            directory = self.original.parent
            stem = self.original.stem
        suffix = "排版清单" if ext in (".html", ".json") else "排版稿"
        name = directory / f"{stem}_{suffix}{ext}"
        number = 2
        while name.exists():
            name = directory / f"{stem}_{suffix} ({number}){ext}"
            number += 1
        return name


def create_source(path, folder, demo=False):
    path = Path(path).absolute()
    work = Path(tempfile.mkdtemp(prefix="doc-", dir=folder))
    snap = work / ("original" + path.suffix.lower())
    hash_ = snapshot(path, snap)
    return Source(path, snap, work, hash_, demo, before_key=hash_)


def exercise_pdf(source, output_digest=None):
    if not source.exercise:
        return
    try:
        sample = "renumber" if source.number_lab else "exercise"
        values = json.loads((ASSETS / (sample + ".json")).read_text(encoding="utf8"))
        if source.fingerprint != values[sample + ".docx"]:
            return
        if output_digest is None:
            key = sample + "-before.pdf"
        elif output_digest == values["output"]:
            key = sample + "-after.pdf"
        elif source.number_lab and output_digest == values.get("layout"):
            key = sample + "-layout.pdf"
        else:
            return
        pdf = ASSETS / key
        if digest(pdf) == values[key]:
            return pdf
    except (ValueError, TypeError, KeyError, OSError):
        return


def calculate(source, target, state, progress, *, previous=None):
    if source.unresolved(state):
        raise ValueError("仍有未判定的内容，请完成全文识别。")
    # 仅重开当前文稿时传入已核验的成品。仍要求通过确认页、快照和完整方案校验。
    # 新工作区只拿副本，避免文件清理、导出、撤销与上次工作区互相影响。
    if previous is not None and source.reusable and not source.demo and not source.converted:
        before, recipe, result = previous
        if (
            before
            and before == source.before_key
            and recipe == state.key()
            and result.proof_key
            and not result.proof_block
            and result.path.is_file()
        ):
            start = time.perf_counter()
            if digest(source.snapshot) != before:
                raise DocumentError("工作副本已改变，请重新打开原稿。")
            try:
                previous_valid = digest(result.path) == result.proof_key
            except OSError:
                # 上一份临时成品已被清理或被独占时，仍可直接按当前原稿计算。
                previous_valid = False
            if previous_valid:
                if snapshot(result.path, target) != result.proof_key or digest(target) != result.proof_key:
                    raise DocumentError("上次排版副本校验失败，请重新打开原稿。")
                if progress:
                    progress(100, "排版副本已校验")
                return replace(result, path=target, elapsed=time.perf_counter() - start), None
    if source.parts is None and 4 * 1024**2 <= source.snapshot.stat().st_size <= 192 * 1024**2:
        from .docxio import VerifiedParts

        source.parts = VerifiedParts(source.folder / "verified-parts.zip", source.before_key)
    result = format_document(
        source.snapshot,
        target,
        state.profile,
        state.overrides,
        state.kept,
        progress,
        local=state.local,
        media_choices=state.media,
        accepted=state.accepted,
        cache=source.plan,
        parts=source.parts,
        numbering=state.numbering,
        allow_stale_preview=True,
    )
    if not result.proof_key:
        result.proof_key = digest(target)
    # 示例 PDF 只在原稿、实际输出 XML 与随包样稿完全匹配时启用。
    cached = None
    if source.exercise:
        before, after = exercise_pdf(source), exercise_pdf(source, result.proof_key)
        if before and after:
            cached = (before, after, "Word")
    elif source.demo and (ASSETS / "demo.json").exists():
        try:
            meta = json.loads((ASSETS / "demo.json").read_text(encoding="utf8"))
            original = ASSETS / "original.pdf"
            if meta["source"] == source.fingerprint and original.is_file():
                with ZipFile(target) as z:
                    actual = sha256(z.read("word/document.xml")).hexdigest()
                if target.read_bytes() == source.snapshot.read_bytes():
                    cached = (original, original, "Word")
                else:
                    for stem in ("typeset", "engineering", "headings", "engineering-math"):
                        pdf = ASSETS / (stem + ".pdf")
                        if meta["views"].get(stem) == actual and pdf.is_file():
                            cached = (original, pdf, "Word")
                            break
        except (OSError, ValueError, KeyError):
            pass
    return result, cached


class Task(QThread):
    result = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress = pyqtSignal(int, str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:

            def progress(p, msg):
                if self.isInterruptionRequested():
                    raise InterruptedError("操作已取消。")
                self.progress.emit(p, msg)

            out = self.fn(progress)
            self.result.emit(out)
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)
        finally:
            self.fn = None


class ProofPool(QObject):
    """仅接受同一文档的连续分页请求，空闲 8 秒后 Word 自行退出。"""

    drained = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.hosts = {}
        self.idle = None
        self.closing = False

    def start(self, request, allow_reuse=True):
        if not request.conversion:
            (request.root / "reuse").touch()
        if self.idle:
            old, root, since = self.idle
            if (
                allow_reuse
                and not request.conversion
                and root.parent == request.root.parent
                and time.monotonic() - since < 6.8
                and old.state() == QProcess.ProcessState.Running
            ):
                try:
                    atomic_output(json.dumps(request.root.name).encode(), root / "next.json")
                    request.proc = old
                    request.reused = True
                    self.hosts[old] = request
                    self.idle = None
                    return
                except OSError:
                    pass
            self.close_idle()
        proc = QProcess(self)
        self.hosts[proc] = request
        request.proc = proc
        request.reused = False
        proc.setWorkingDirectory(str(request.root))
        proc.finished.connect(lambda code, _, p=proc: self._ended(p, code))
        proc.errorOccurred.connect(lambda kind, p=proc: self._error(p, kind))
        args = arguments(request.root)
        proc.start(args[0], args[1:])

    def available(self, request):
        if self.closing:
            return
        self.close_idle()
        self.idle = (request.proc, request.root, time.monotonic())
        self.hosts[request.proc] = None
        request.deliver(0)

    def _error(self, proc, kind):
        if kind == QProcess.ProcessError.FailedToStart:
            self._ended(proc, 1)

    def _ended(self, proc, code):
        if sip.isdeleted(self) or proc not in self.hosts:
            return
        if self.idle and self.idle[0] is proc:
            self.idle = None
        request = self.hosts.pop(proc)
        if sip.isdeleted(proc):
            return
        proc.deleteLater()
        if request and not request.done:
            request.read_events(exiting=True)
            if not request.line_no and request.reused and not request.cancelled and not self.closing:
                # If the Office process closed while a request was being handed off, try a fresh instance once.
                self.start(request, False)
                return
            request.deliver(code)
        if not self.hosts:
            self.drained.emit()

    def close_idle(self):
        if self.idle:
            proc, root, _ = self.idle
            self.idle = None
            try:
                (root / "stop").touch()
            except OSError:
                pass
            self._schedule_stop(proc)

    def _schedule_stop(self, proc, *, exporting=False):
        # QProcess 退出时一起销毁看门计时器，不让每次切换文稿留下一个长寿命闭包。
        # Word 正在同步生成 PDF 时无法在方法中途响应 stop，给它正常关闭文档的时间。
        if proc not in self.hosts or sip.isdeleted(proc):
            return
        if getattr(proc, "_stop_deadline", None) is not None:
            return
        timer = proc._stop_deadline = QTimer(proc)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._stop_if_running(proc))
        timer.start(90000 if exporting else 20000)

    def _stop_if_running(self, proc):
        if (
            proc in self.hosts
            and not sip.isdeleted(proc)
            and proc.state() != QProcess.ProcessState.NotRunning
        ):
            proc.kill()

    def shutdown(self):
        self.closing = True
        self.close_idle()
        for request in list(self.hosts.values()):
            if request:
                request.cancel()


class ProofProcess(QObject):
    """单个有时限的分页批次，取消时先通知 Office 正常释放文档。"""

    phase = pyqtSignal(str)
    counted = pyqtSignal(int, int)
    published = pyqtSignal(int, str)
    finished = pyqtSignal(object, str, str)

    def __init__(self, parent, folder, sources, conversion=False):
        super().__init__(parent)
        self.pool = parent.proof_pool
        self.conversion = conversion
        self.root = make_job(folder, sources, conversion)
        self.outputs = [self.root / (p.stem + (".docx" if conversion else ".pdf")) for p in sources]
        self.engine = ""
        self.error = ""
        self.cancelled = False
        self.word_running = False
        self.complete = set()
        self.line_no = 0
        self.done = False
        self.reused = False
        self.proc = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.read_events)
        self.timer.setInterval(88)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._timeout)
        self.deadline.setInterval(180_000 if conversion else 240_000)

    def start(self):
        self.timer.start()
        self.deadline.start()
        self.pool.start(self)

    def read_events(self, exiting=False):
        path = self.root / "events.jsonl"
        if not path.exists():
            return
        try:
            lines = path.read_text(encoding="utf8").splitlines()
            for s in lines[self.line_no :]:
                event = json.loads(s)
                self.line_no += 1
                if "owned_pid" in event:
                    self.word_running = True
                if "phase" in event:
                    self.phase.emit(event["phase"])
                if "error" in event:
                    self.error = event["error"]
                if "page_count" in event:
                    self.counted.emit(event["index"], event["page_count"])
                if "published" in event:
                    self.published.emit(event["published"], event["engine"])
                if "complete" in event:
                    self.complete.add(event["complete"])
                    self.engine = event["engine"]
                if event.get("ready") and not self.cancelled and not self.error and not exiting:
                    self.pool.available(self)
                    return
        except (OSError, UnicodeError, ValueError):
            pass

    def _timeout(self):
        if not self.done:
            self.error = "分页超时，已停止等待。请查看 Word 是否有待处理的对话框。"
            self.cancel(False)

    def deliver(self, code):
        if self.done:
            return
        self.done = True
        self.timer.stop()
        self.deadline.stop()
        if self.cancelled:
            self.error = "已取消"
        elif not self.error and (
            code != 0 or len(self.complete) != len(self.outputs) or not all(f.is_file() for f in self.outputs)
        ):
            self.error = "Word 未生成完整预览，可继续使用逐段对照。"
        self.finished.emit(self.outputs, self.engine, self.error)

    def cancel(self, mark=True):
        if self.done:
            return
        self.cancelled = mark
        try:
            (self.root / "stop").touch()
        except OSError:
            pass
        self.deadline.stop()
        self.pool._schedule_stop(self.proc, exporting=self.word_running)
