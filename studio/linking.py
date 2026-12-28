"""两版 PDF 的滚动映射，不依赖相同的分页、页高、字体或总页数。"""

from __future__ import annotations

from collections import Counter
from math import floor


def _page_projection(view, other, i):
    if i <= 0:
        return 0
    if i >= view.num_pages - 1:
        return other.num_pages - 1
    return i * (other.num_pages - 1) / (view.num_pages - 1)


def _pairs(view, other, page):
    """优先使用正文长段和标题。表格可能重复表头，短标签可能出现在页眉。"""
    for idx, box in view.anchor.pages.get(page, {}).items():
        match = other.anchor.locations.get(idx)
        if not match:
            continue
        b = view.anchor.blocks[idx]
        row = idx in getattr(view.anchor, "row_leads", ())
        if not row and (b.table >= 0 or (not b.heading and len(b.text) < 6)):
            continue
        if getattr(b, "role", None) == "toc":
            continue
        target, tbox = match
        if not 0 <= target < other.num_pages:
            continue
        quality = 2 if b.heading or len(b.text) >= 16 else 1
        yield target, box.top() / view.heights[page], tbox.top() / other.heights[target], quality


def _whole_page(view, other, page):
    """以共同段落数最多的一页为对照页。首末页仍可完整到达。"""
    if page <= 0:
        return 0
    if page >= view.num_pages - 1:
        return other.num_pages - 1
    votes = Counter()
    for target, fraction, _, weight in _pairs(view, other, page):
        votes[target] += weight * (1.1 - abs(fraction - 0.44))
    predicted = _page_projection(view, other, page)
    if not votes:
        return round(predicted)
    return max(votes, key=lambda t: (votes[t], -abs(predicted - t)))


def _continuous(view, other, page, fraction):
    """放大时，用视口靠上位置的相邻锚点插值。排除页眉、目录或重复文本造成的乱序匹配。"""
    offset = min(0.28, 0.22 * view.viewport().height() / max(1, view.heights[page] * view.scale))
    probe = page + fraction + offset
    pairs = []
    for i in range(max(page - 1, 0), min(view.num_pages, page + 3)):
        for j, f, g, _ in _pairs(view, other, i):
            pairs.append((i + f, j + g))
    if not pairs:
        return None
    pairs.sort()
    offsets = sorted(t - s for s, t in pairs)
    median = offsets[len(offsets) // 2]
    pairs = [p for p in pairs if abs((p[1] - p[0]) - median) <= 1.35]
    above = max((p for p in pairs if p[0] <= probe), default=None)
    below = min((p for p in pairs if p[0] > probe), default=None)
    if above and below and above[1] <= below[1] and below[0] - above[0] > 0.003:
        ratio = (probe - above[0]) / (below[0] - above[0])
        match = above[1] + ratio * (below[1] - above[1])
    else:
        s, t = min(pairs, key=lambda p: abs(p[0] - probe))
        match = t + probe - s
    j = min(other.num_pages - 1, max(0, int(match)))
    shift = min(0.28, 0.22 * other.viewport().height() / max(1, other.heights[j] * other.scale))
    return max(0.0, match - shift)


def linked_position(view, other, page, fraction):
    if not view.num_pages or not other.num_pages or (page == 0 and not fraction):
        return 0, 0.0
    if view.mode == "fit":
        first = _whole_page(view, other, page)
        second = _whole_page(view, other, page + 1)
        pos = first + fraction * max(0, second - first)
    else:
        pos = _continuous(view, other, page, fraction)
        if pos is None:
            pos = (page + fraction) * other.num_pages / view.num_pages
        if (
            view.verticalScrollBar().maximum() > 0
            and view.verticalScrollBar().value() == view.verticalScrollBar().maximum()
        ):
            pos = other.num_pages
    page = max(0, min(other.num_pages - 1, floor(pos)))
    return page, min(1.0, max(0.0, pos - page))
