"""只读的全文判断。每个图形有独立编号，决定只作用于当前快照。"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from .analysis import analyze, Block, AnalysisCache
from .docxio import read_package, digest, DocumentError
from .media import Asset, NAMES, CHOICES, WRAP, holds_text
from .presets import HEADINGS, LABELS


@dataclass(frozen=True, slots=True)
class Entry:
    block: Block
    asset: Asset | None = None

    @property
    def code(self):
        return self.asset.key if self.asset else str(self.block.id)

    @property
    def inline_keys(self):
        if self.asset or not self.block.inline_safe:
            return ()
        return tuple(a.key for a in self.block.assets)

    @property
    def editable(self):
        if self.asset:
            return not self.asset.fixed
        if self.block.math_kind in ("display", "numbered", "text") and self.block.table < 0:
            return True
        return (
            not self.block.locked
            and self.block.kind in ("paragraph", "table")
            and self.block.role != "picture"
        )

    @property
    def question(self):
        if not self.editable:
            return ""
        if self.asset:
            return self.asset.reason if self.asset.ask else ""
        return self.block.review

    @property
    def proposed(self):
        if self.asset:
            return self.asset.kind
        b = self.block
        return b.hint or ("body" if b.role == "other" else b.role)

    @property
    def position(self):
        return str(self.block.id + 1) + (
            f"·{int(self.code.split(':')[-1]) + 1}" if self.asset and len(self.block.assets) > 1 else ""
        )

    @property
    def label(self):
        if self.asset:
            obj = self.asset
            text = f"{obj.fmt}   ·   {WRAP[obj.wrap]}"
            if self.block.text:
                prefix = self.block.text
                if obj.mixed and not obj.floating:
                    loc = obj.offset
                    prefix = (
                        ("…" if loc > 34 else "") + prefix[max(0, loc - 34) : loc] + "【此处】" + prefix[loc:]
                    )
                return text + "    " + prefix
            return text + "   ·   " + obj.size
        return self.block.display

    def allowed(self, rules):
        if not self.editable:
            return ()
        if self.asset:
            return ("picture", "aside", *CHOICES[1:]) if self.asset.side else CHOICES
        if self.block.locked:
            return ("equation", "keep")
        if self.block.kind == "table":
            return ("table", "equation", "keep")
        if self.block.table >= 0:
            return ("cell", "body", "figcap", "tabcap", "keep")
        return (
            "body",
            *HEADINGS,
            "title",
            "list",
            "figcap",
            "tabcap",
            *(("equation",) if not self.block.assets else ()),
            "abstract_head",
            "abstract",
            "keywords",
            "ref_head",
            "ref",
            "appendix",
            "keep",
        )


class ReviewBook:
    def __init__(self, blocks, stats, notices, proof_block, state):
        self.blocks, self.stats, self.notices, self.proof_block = blocks, stats, notices, proof_block
        self.state = deepcopy(state)
        self.entries = []
        for b in blocks:
            # 多图混排单列正文和各个图形。独立图片只展示一次。
            if not b.assets or b.text and any(a.mixed for a in b.assets):
                self.entries.append(Entry(b))
            self.entries.extend(Entry(b, a) for a in b.assets)
        self.entries = tuple(self.entries)
        self.by_code = {e.code: e for e in self.entries}
        self.undo = []
        self.redo = []
        self._refresh()

    def _refresh(self):
        self.pending = {e.code for e in self.entries if e.question and not self.decided(e)}
        self.counts = Counter()
        for e in self.entries:
            for cat in self.groups(e):
                self.counts[cat] += 1

    def text_held(self, e):
        return e.asset is None and e.block.inline_safe and holds_text(e.inline_keys, self.state.media)

    def decided(self, e):
        b = e.block
        s = self.state
        if b.id in s.kept or b.table in s.kept or s.overrides.get(b.table) == "equation" or self.text_held(e):
            return True
        if e.asset:
            return e.asset.key in s.media
        return b.id in s.overrides or b.id in s.accepted

    def value(self, e):
        s = self.state
        b = e.block
        if b.id in s.kept or b.table in s.kept or s.overrides.get(b.table) == "equation" or self.text_held(e):
            return "keep"
        if e.asset:
            return s.media.get(e.code, e.asset.kind)
        return s.overrides.get(b.id, b.role)

    def name(self, e):
        v = self.value(e)
        if not e.asset and e.block.kind == "table" and v == "equation":
            return "公式布局表"
        if not e.asset and e.block.locked and e.block.assets and e.block.text and e.block.role == "picture":
            return "图文混排"
        if not e.asset and v == "other" and e.block.hint:
            return "疑似" + LABELS[e.block.hint]
        return (NAMES if e.asset else LABELS).get(v, v)

    def groups(self, e):
        v = self.value(e)
        b = e.block
        yield "all"
        if e.code in self.pending:
            yield "pending"
        if self.decided(e):
            yield "done"
        if e.asset:
            yield "media"
            if e.asset.floating:
                yield "float"
            if v in ("native", "math"):
                yield "math"
            if v == "symbol":
                yield "symbol"
            if v in ("picture", "chart", "aside"):
                yield "figure"
        else:
            if v in HEADINGS:
                yield "levels"
            if (
                v in HEADINGS
                or v in ("title", "ref_head", "abstract_head", "appendix")
                or e.code in self.pending
                and b.hint in (*HEADINGS, "title")
            ):
                yield "heads"
            if b.formula or v == "equation" or b.hint == "equation" and e.code in self.pending:
                yield "math"
            if v in ("figcap", "tabcap"):
                yield "captions"
            if v in ("body", "abstract", "keywords", "ref", "list"):
                yield "body"
            if b.kind == "table" or b.table >= 0:
                yield "table"
        if not e.editable or v == "keep":
            yield "protected"

    def filtered(self, group, text):
        words = text.casefold().split()
        for e in self.entries:
            if group != "all" and group not in self.groups(e):
                continue
            if words:
                content = " ".join((e.label, self.name(e), e.block.style, e.question, e.code)).casefold()
                if not all(w in content for w in words):
                    continue
            yield e

    def similar(self, entry):
        a = entry.asset
        if not a or not a.member or a.fixed or entry.code not in self.pending:
            return []

        def key(obj):
            return (
                obj.member,
                obj.fallback,
                obj.wrap,
                obj.side,
                obj.width,
                obj.height,
                obj.mixed,
                obj.kind,
                obj.reason,
            )

        target = key(a)
        return [e for e in self.entries if e.code in self.pending and e.asset and key(e.asset) == target]

    def memory(self):
        s = self.state
        return s.overrides.copy(), s.kept.copy(), s.media.copy(), s.accepted.copy(), deepcopy(s.local)

    def restore(self, back=True):
        stack, other = (self.undo, self.redo) if back else (self.redo, self.undo)
        if not stack:
            return ""
        focus, change = stack.pop()
        other.append((focus, self.memory()))
        s = self.state
        s.overrides, s.kept, s.media, s.accepted, s.local = change
        self._refresh()
        return focus

    def decide(self, selection, choice):
        if not selection:
            return False
        s = self.state
        actions = []
        for e in selection:
            if self.by_code.get(e.code) is not e:
                return False
            v = e.proposed if choice == "accept" else choice
            if e.block.table in s.kept or s.overrides.get(e.block.table) == "equation" or self.text_held(e):
                return False
            if not e.editable or v != "reset" and v not in e.allowed(s.profile.rules):
                return False
            actions.append((e, v))
        before = self.memory()
        for e, v in actions:
            b = e.block
            i = b.id
            if e.asset:
                if v == "reset":
                    s.media.pop(e.code, None)
                else:
                    s.kept.discard(i)
                    s.media[e.code] = v
                continue
            was = s.overrides.get(i, b.role)
            s.overrides.pop(i, None)
            s.kept.discard(i)
            s.accepted.discard(i)
            if v == "reset":
                continue
            if v == "keep":
                s.kept.add(i)
            elif v != b.role:
                s.overrides[i] = v
                if was != v:
                    s.local.pop(i, None)
            s.accepted.add(i)
        if before == self.memory():
            return False
        self.undo.append((selection[0].code, before))
        self.undo = self.undo[-50:]
        self.redo.clear()
        self._refresh()
        return True

    def confirmed(self):
        self._refresh()
        if self.pending:
            raise ValueError(f"还有 {len(self.pending)} 处待判定。")
        return deepcopy(self.state)


def inspect_source(source, state, progress=None):
    if progress:
        progress(20, "读取原稿结构与图形关系")
    package = read_package(source.snapshot)
    if progress:
        progress(45, "识别标题层级、公式和图表")
    if source.before_key and digest(source.snapshot) != source.before_key:
        raise DocumentError("只读副本已变化，请重新打开原稿。")
    cache = source.plan.copy_review(source.before_key) if source.plan is not None else None
    if cache is None:
        cache = AnalysisCache(source.before_key)
    a = analyze(package, cache=cache, review=True)
    source.plan = cache
    source.reusable = package.reusable
    if progress:
        progress(90, "整理待判定内容")
    book = ReviewBook(a.blocks, a.stats, a.notices, a.proof_block, state)
    source.questions = {
        e.code: (e.block.id, e.block.table, e.inline_keys) for e in book.entries if e.question
    }
    if progress:
        progress(100, "全文识别完成")
    return book
