"""只在本次 Studio 会话内复用已经完成的本机分页。

按整个 DOCX 的 SHA-256 查找，包括媒体、样式、关系和所有页眉页脚。
不使用文件名、修改时间、模板名或文本摘要。核对页码用的附属数据与 PDF 一起校验。
"""

from collections import OrderedDict
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from uuid import uuid4

from .docxio import digest
from .references import page_index


def _link(src, dest):
    # 独立链接使得当前阅读的文件能安全活过缓存淘汰。文件系统不支持时复制。
    try:
        os.link(src, dest)
    except OSError:
        with src.open("rb") as source, dest.open("xb") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)


def _remove(path):
    for item in (page_index(path), path):
        try:
            item.unlink(missing_ok=True)
        except OSError:
            pass


@dataclass(frozen=True)
class Record:
    path: Path
    engine: str
    pdf_stamp: str
    pages_stamp: str
    cost: int


class ProofStore:
    def __init__(self, workspace, max_files=16, max_bytes=96 * 1024 * 1024):
        self.directory = workspace / "proof-cache"
        self.records = OrderedDict()
        self.max_files = max_files
        self.max_bytes = max_bytes
        self.hits = 0

    def forget(self, key):
        old = self.records.pop(key, None)
        if old:
            _remove(old.path)

    def clear(self):
        for key in tuple(self.records):
            self.forget(key)

    def put(self, key, path, engine):
        if not key or not path or not engine:
            return
        self.forget(key)
        dest = self.directory / (uuid4().hex + ".pdf")
        try:
            cost = path.stat().st_size
            index = page_index(path)
            has_index = index.is_file()
            if has_index:
                cost += index.stat().st_size
            if not 100 <= cost <= self.max_bytes:
                return
            with path.open("rb") as f:
                if f.read(5) != b"%PDF-":
                    return
            self.directory.mkdir(exist_ok=True)
            _link(path, dest)
            if has_index:
                _link(index, page_index(dest))
            item = Record(dest, engine, digest(dest), digest(page_index(dest)) if has_index else "", cost)
        except OSError:
            _remove(dest)
            return
        self.records[key] = item
        while self.records and (
            len(self.records) > self.max_files or sum(x.cost for x in self.records.values()) > self.max_bytes
        ):
            self.forget(next(iter(self.records)))

    def get(self, key, folder, need_index=False, engine=None):
        item = self.records.get(key)
        if not item or engine and item.engine != engine:
            return
        if need_index and item.engine == "Word" and not item.pages_stamp:
            return
        dest = folder / ("reuse-" + item.path.name)
        try:
            if (
                digest(item.path) != item.pdf_stamp
                or item.pages_stamp
                and digest(page_index(item.path)) != item.pages_stamp
            ):
                self.forget(key)
                return
            if not dest.exists():
                _link(item.path, dest)
            elif digest(dest) != item.pdf_stamp:
                return
            index = page_index(dest)
            if item.pages_stamp:
                if not index.exists():
                    _link(page_index(item.path), index)
                elif digest(index) != item.pages_stamp:
                    return
            elif index.exists():
                return
        except OSError:
            self.forget(key)
            return
        self.records.move_to_end(key)
        self.hits += 1
        return dest, item.engine
