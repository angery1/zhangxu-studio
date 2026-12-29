"""按段落、公式编号和表格整行定位 PDF 文本。"""

from collections import defaultdict
import re
import unicodedata

from PyQt6.QtCore import QModelIndex, QRectF
from PyQt6.QtPdf import QPdfBookmarkModel

from .media import inline_marker


_SEPARATORS = re.compile(r"[\W_]+")
_EQ = re.compile(r"[（(]\s*([A-Za-z]?\s*\d+(?:[.\-–－]\d+)*[a-zA-Z]?)\s*[)）]\s*$")


def clean_text(s):
    return _SEPARATORS.sub("", unicodedata.normalize("NFKC", s).lower())


def indexed_text(text):
    """Qt PDF 偏移以 UTF-16 单元计，数学字母和部分生僻字占两个单元。"""
    normalized, indexes = [], []
    pos = 0
    for c in text:
        code = ord(c)
        if 0x4E00 <= code <= 0x9FFF or code < 128 and c.isalnum():
            normalized.append(c if code > 127 else c.lower())
            indexes.append(pos)
        elif code >= 128:
            for char in unicodedata.normalize("NFKC", c).lower():
                if char.isalnum():
                    normalized.append(char)
                    indexes.append(pos)
        pos += 1 + (code > 0xFFFF)
    indexes.append(pos)
    return "".join(normalized), indexes


class AnchorMap:
    def __init__(self, blocks, doc=None, *, formatted=False):
        self.formatted = formatted
        self.blocks = blocks
        self.locations = {}
        self.pages = {}
        self.short_lines = {}
        self.prefixes = defaultdict(dict)
        self.fallbacks = {}
        self.numbers = defaultdict(list)
        self.equations = defaultdict(list)
        self.equation_lines = set()
        self.table_samples = {}
        self.row_start = set()
        self.rows = defaultdict(list)
        self.row_leads = set()
        self.seen_headers = {}
        self.tail_table = -1
        self.last_cell = {}
        self.bookmarks = {}
        self.auxiliary = defaultdict(list)
        cell_rows = defaultdict(list)
        headings = defaultdict(list)

        def visible_text(b):
            if not formatted:
                return b.text
            text = b.number_text
            if text and getattr(b, "assets", ()):
                text = text.replace(inline_marker(b), "")
            return b.caption_text or text or b.text

        for b in blocks:
            raw = visible_text(b)
            if b.heading:
                headings[clean_text(b.after_display if formatted else b.display)].append(b.id)
            if b.table >= 0:
                cell_rows[b.table, b.row].append(b)
                continue
            if b.kind == "paragraph" and b.role == "equation":
                if key := self._eq_key(b.number_text if formatted and b.number_text else b.excerpt or b.text):
                    self.equations[key].append((b.id,))
            if (
                b.role == "toc"
                and b.kind == "paragraph"
                and clean_text(b.text) in {"目录", "contents", "tableofcontents"}
            ):
                key = clean_text(b.text)
                self.prefixes[key[:2]].setdefault((key, True), []).append(b.id)
                continue
            if b.role == "toc" and b.kind == "paragraph" and "\t" in b.text:
                self.auxiliary[clean_text(b.text.split("\t")[0])].append(b.id)
            if b.heading and b.list_label and not b.text:
                self.numbers[self._number_key(b.list_label)].append(b.id)
                continue
            if b.kind != "paragraph" or not b.text or b.role in ("blank", "equation", "toc"):
                continue
            text = clean_text(raw)
            if len(text) < 2 and not b.heading:
                continue
            if b.formula:
                chunks = re.findall(r"[\u3400-\u9fff]{4,}", raw)
                if chunks:
                    text = max(chunks, key=len)
            if len(text) < 2:
                continue
            if b.fields and not b.heading and b.role not in ("figcap", "tabcap"):
                # 页码可能变动，避免把动态数值作为必要前缀。
                chunks = re.findall(r"[\u3400-\u9fff]{7,}", raw)
                if chunks:
                    text = max(chunks, key=len)
            sample = text[:72]
            self.prefixes[text[:2]].setdefault((sample, b.heading), []).append(b.id)
        for (table, row), cells in cell_rows.items():
            if blocks[table].role == "equation":
                key = next((key for c in cells if (key := self._eq_key(visible_text(c)))), None)
                if key:
                    ids = tuple(c.id for c in cells if c.role == "equation" or c.text)
                    self.equations[key].append((*ids, table))
                continue
            visible = [c for c in cells if c.text.strip()]
            key = self._row_key("".join(visible_text(c) for c in visible))
            if len(key) >= 3 and len(visible) >= 2:
                self.row_start.add(key[:3])
                self.rows[key].append((table, row, tuple(b.id for b in visible)))
                self.last_cell[table] = visible[-1].id
            for c in cells:
                self.fallbacks[c.id] = table
        # 索引只分成收集和消费两阶段。逆序后从末端弹出，匹配顺序不变。
        # 单次出现的段落不再各自占用一整块双端队列。
        for items in (
            headings,
            self.numbers,
            self.equations,
            self.rows,
            self.auxiliary,
            *self.prefixes.values(),
        ):
            for queue in items.values():
                if len(queue) > 1:
                    queue.reverse()
        if doc is not None and headings:
            self._outlines(doc, headings)
        for b in blocks:
            if b.role == "picture":
                self.fallbacks[b.id] = (
                    b.id + 1 if b.id + 1 < len(blocks) and blocks[b.id + 1].role == "figcap" else b.id - 1
                )
            elif b.kind == "table":
                self.fallbacks[b.id] = b.id - 1 if b.id and blocks[b.id - 1].role == "tabcap" else b.id + 1
            elif b.role == "equation" and b.table < 0:
                self.fallbacks[b.id] = b.id - 1

    @staticmethod
    def _row_key(text):
        return "".join(unicodedata.normalize("NFKC", text).replace("−", "-").casefold().split())

    @staticmethod
    def _eq_key(text):
        m = _EQ.search(text)
        return "".join(m[1].split()) if m else None

    def _outlines(self, doc, headings):
        """Word 的 PDF 书签可以直接定位同名标题，保留无书签时的全文匹配。"""
        model = QPdfBookmarkModel(None)
        model.setDocument(doc)

        def visit(parent, level):
            if level > 12:
                return
            for i in range(model.rowCount(parent)):
                index = model.index(i, 0, parent)
                name = clean_text(index.data(model.Role.Title.value) or "")
                num = index.data(model.Role.Page.value)
                location = index.data(model.Role.Location.value)
                if (
                    headings.get(name)
                    and location is not None
                    and isinstance(num, int)
                    and 0 <= num < doc.pageCount()
                ):
                    idx = headings[name].pop()
                    w = doc.pagePointSize(num).width()
                    if 0 <= location.x() < w:
                        rect = QRectF(
                            location.x(), location.y(), max(5, min(w - location.x() - 16, len(name) * 12)), 16
                        )
                        self.bookmarks[idx] = (num, rect)
                visit(index, level + 1)

        visit(QModelIndex(), 0)
        model.setDocument(None)

    def _match_row(self, doc, page, hits, offset, line):
        if not self.rows:
            return False
        key = self._row_key(line)
        queue = self.rows.get(key)
        if not queue:
            return bool(key and key in self.seen_headers and self.tail_table == self.seen_headers[key])
        table, row, ids = queue[-1]
        # 重复的跨页表头应留给同一张表。下一张表在正文中的表题出现后才切换。
        if (
            row == 0
            and self.tail_table != table
            and self.tail_table == self.seen_headers.get(key)
            and self.last_cell.get(self.tail_table) not in self.locations
        ):
            return True
        length = len(line.rstrip().encode("utf-16-le")) // 2
        selection = doc.getSelectionAtIndex(page, offset, length)
        rect = selection.boundingRectangle()
        if rect.isEmpty():
            return True
        queue.pop()
        if row == 0:
            self.seen_headers[key] = table
            self.table_samples[table] = (page, 0, rect)
        elif 1 <= row <= 3 and table in self.table_samples:
            first, last, area = self.table_samples[table]
            if (
                first == page
                and last + 1 == row
                and 0 < rect.top() - area.top() < 192
                and rect.top() >= area.bottom() - 2
            ):
                self.table_samples[table] = (page, row, area.united(rect))
        self.tail_table = table
        rects = [box.boundingRect() for box in selection.bounds() if not box.boundingRect().isEmpty()]
        # PDFium 返回每一段连续绘制的文本边界。只在列数、位置都吻合时定位单元格。
        if len(rects) != len(ids) or any(x.right() > y.left() + 1 for x, y in zip(rects, rects[1:])):
            rects = [rect] * len(ids)
        for idx, box in zip(ids, rects):
            self.locations[idx] = (page, box)
            # 跨字体和多行单元格只能确定整行，避免把整行点击归到第一格。
            if box is not rect:
                hits[idx] = box
        if rects[0] is rect:
            hits.setdefault(table, rect)
        if row > 0:
            self.row_leads.add(ids[0])
        if table not in self.locations:
            self.locations[table] = (page, rect)
        return True

    def _math_origin(self, queue, lines, pos, leading):
        """Word 的公式可能拆成很多 PDF 文本行，左排稿要按内容校验，避免吸附到正文引用。"""
        block = self.blocks[queue[-1][0]]
        if not block.formula and block.math_kind != "text":
            return ""
        source = clean_text(_EQ.sub("", block.text))
        if not source or not lines:
            return ""
        raw = leading
        for i in range(pos - 2, max(-1, pos - 17), -1):
            part = lines[i]
            if len(raw) > 512 or re.search(r"[\u3400-\u9fff]{2}|[。？！；]", part):
                break
            raw = part + raw
        if not re.search(r"[=∫√∏∑±≈≠≜≤≥∝≡→\U0001D400-\U0001D7FF]", raw):
            return ""
        # 数学上下限的 PDF 绘制顺序可能和 XML 顺序不同，匹配首个多字符片段。
        prefix = source[: min(6, len(source))]
        if len(prefix) < 2:
            return ""
        for pos in range(len(raw) - 1, -1, -1):
            if pos == 0 or raw[pos - 1] == "\n":
                candidate = raw[pos:]
                if clean_text(candidate).startswith(prefix):
                    return candidate
        return ""

    def _match_eq(self, doc, page, hits, offset, line, lines=None, pos=0):
        if not self.equations:
            return False
        m = _EQ.search(line)
        if not m:
            return False
        queue = self.equations.get("".join(m[1].split()))
        if not queue:
            return False
        # 以行尾编号的实际位置为准，排除正文中对该式的引用。
        start = offset + len(line[: m.start()].encode("utf-16-le")) // 2
        box = doc.getSelectionAtIndex(page, start, len(m[0].strip())).boundingRectangle()
        width = doc.pagePointSize(page).width()
        prefix = line[: m.start()]
        if box.isEmpty() or re.search(r"[\u3400-\u9fff]{3}|(?:[式图表]|eq(?:uation)?\.?)\s*$", prefix, re.I):
            return False
        left = width * 0.23
        if box.left() < width * 0.6:
            origin = self._math_origin(queue, lines, pos, prefix)
            if not origin:
                return False
            units = len(origin.encode("utf-16-le")) // 2
            shape = doc.getSelectionAtIndex(page, start - units, units).boundingRectangle()
            if shape.isEmpty() or shape.height() > 160 or shape.left() >= box.right():
                return False
            left = shape.left()
        ids = queue.pop()
        r = QRectF(left, box.top() - 6, box.right() - left, box.height() + 12)
        hits[ids[0]] = r
        self.equation_lines.add(ids[0])
        for idx in ids:
            self.locations[idx] = (page, r)
        return True

    @staticmethod
    def _number_key(text):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).rstrip(".、")

    def _joined_row(self, lines, pos):
        # PDF 有时会将一个表头或多行单元格拆成数行文字。只合并能完全匹配
        # 源文档一整行单元格的内容，且不能跨页。保留换行符以便 Qt 找回原坐标。
        if not self.rows:
            return pos
        key = self._row_key(lines[pos])
        if not key or key in self.rows or len(key) >= 3 and key[:3] not in self.row_start:
            return pos
        for stop in range(pos + 1, min(pos + 9, len(lines))):
            key += self._row_key(lines[stop])
            if len(key) > 1600 or len(key) >= 3 and key[:3] not in self.row_start:
                break
            if self.rows.get(key) or key in self.seen_headers:
                return stop
        return pos

    def _raw_page(self, doc, page, hits):
        # 在去标点前提取单独占行的自动编号。省略带引导点和页码的目录行，避免正文误定位到目录。
        raw = doc.getAllText(page).text()
        if not (self.rows or self.equations or self.numbers) and not re.search(r"[.·…．]{2,}", raw):
            return raw
        offset = 0
        filtered = []
        lines = raw.splitlines(keepends=True)
        pos = 0
        while pos < len(lines):
            stop = self._joined_row(lines, pos)
            line = "".join(lines[pos : stop + 1])
            pos = stop + 1
            units = len(line.encode("utf-16-le")) // 2
            if re.search(r"(?:[.·…．_]\s*){3,}\s*(?:[0-9]+|[ivxlcdm]+)\s*$", line, re.I):
                if self.auxiliary:
                    label = clean_text(re.split(r"(?:[.·…．_]\s*){3,}", line, 1)[0])
                    if self.auxiliary.get(label):
                        idx = self.auxiliary[label].pop()
                        rect = doc.getSelectionAtIndex(
                            page, offset, len(line.rstrip().encode("utf-16-le")) // 2
                        ).boundingRectangle()
                        if not rect.isEmpty():
                            self.locations[idx] = (page, rect)
                            hits[idx] = rect
                filtered.append(" " * units)
            elif self._match_row(doc, page, hits, offset, line):
                filtered.append(" " * units)
            elif self._match_eq(doc, page, hits, offset, line, lines, pos):
                filtered.append(" " * units)
            else:
                filtered.append(line)
                queue = self.numbers and self.numbers.get(self._number_key(line))
                if queue:
                    length = len(line.rstrip().encode("utf-16-le")) // 2
                    rect = doc.getSelectionAtIndex(page, offset, length).boundingRectangle()
                    if not rect.isEmpty():
                        idx = queue.pop()
                        hits[idx] = rect
                        self.locations[idx] = (page, rect)
            offset += units
        return "".join(filtered)

    def index(self, doc, page):
        if page in self.pages:
            return
        hits = {}
        raw = self._raw_page(doc, page, hits)
        text, positions = indexed_text(raw)
        busy = set()
        area = getattr(doc, "textArea", None)
        sent = self.prefixes
        for i in range(len(text) - 1):
            key = text[i : i + 2]
            if key not in sent:
                continue
            choices = sent[key]
            for (sample, heading), queue in choices.items():
                if not queue:
                    continue
                block_id = queue[-1]
                if block_id in self.bookmarks and self.bookmarks[block_id][0] != page:
                    continue
                short = sample[:12]
                if not text.startswith(short, i):
                    continue
                if len(sample) <= 4 and any(j in busy for j in range(i, i + len(sample))):
                    continue
                if heading and len(sample) <= 8 and not text.startswith(sample, i):
                    continue
                length = len(short)
                while length < len(sample) and i + length < len(text) and text[i + length] == sample[length]:
                    length += 1
                lo, hi = positions[i], positions[i + length - 1] + 1
                rect = (
                    area(page, lo, hi - lo)
                    if area
                    else doc.getSelectionAtIndex(page, lo, hi - lo).boundingRectangle()
                )
                if rect.isEmpty() or rect.height() > doc.pagePointSize(page).height() * 0.6:
                    continue
                queue.pop()
                if not queue:
                    del choices[sample, heading]
                    if not choices:
                        del sent[key]
                self.locations[block_id] = (page, rect)
                hits[block_id] = rect
                busy.update(range(i, i + length))
                break
        for idx, (num, rect) in self.bookmarks.items():
            if page == num and idx not in self.locations:
                self.locations[idx] = (num, rect)
                hits[idx] = rect
        self.pages[page] = hits
        self._review_last_lines(page, raw, hits)

    def _review_last_lines(self, page, raw, hits):
        """只提示能和这一页唯一普通正文段落结尾匹配的单字末行。"""
        lines = raw.splitlines()
        endings = {}
        for pos in range(1, len(lines)):
            if not re.fullmatch(r"\s*[\u3400-\u9fff][。！？][’”]?\s*", lines[pos]):
                continue
            phrase = clean_text(lines[pos - 1] + lines[pos])
            if len(phrase) >= 12:
                endings.setdefault(phrase[-12:], [])
        if not endings:
            return
        for idx in hits:
            b = self.blocks[idx]
            if (
                b.role != "body"
                or b.table >= 0
                or b.locked
                or b.skipped
                or b.numbered
                or b.fixed_tracking
                or b.formula
                or b.figures
                or not 28 <= len(b.text) <= 1000
                or any(c in b.text for c in "\t\r\n")
                or not b.target
                or b.target.get("size", 0) < 9
                or not re.search(r"[\u3400-\u9fff][。！？][’”]?\s*$", b.text)
            ):
                continue
            key = clean_text(b.number_text if self.formatted and b.number_text else b.text)[-12:]
            if key in endings:
                endings[key].append(idx)
        for ids in endings.values():
            if len(ids) == 1:
                self.short_lines[ids[0]] = page

    def finish(self):
        """全部页面处理完后，定位与节选只需要结果，不再需要匹配队列。"""
        for pending in (
            self.prefixes,
            self.numbers,
            self.equations,
            self.rows,
            self.row_start,
            self.last_cell,
            self.seen_headers,
            self.auxiliary,
        ):
            pending.clear()

    def locate(self, idx):
        if idx in self.locations:
            return self.locations[idx]
        if idx in self.bookmarks:
            return self.bookmarks[idx]
        if idx in self.fallbacks:
            other = self.fallbacks[idx]
            return self.locations.get(other) or self.locations.get(self.fallbacks.get(other))
        return None

    def nearest(self, idx):
        for distance in range(1, 18):
            for i in (idx - distance, idx + distance):
                if i in self.locations:
                    return self.locations[i]
        return None
