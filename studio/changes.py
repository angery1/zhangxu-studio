"""用本次排版与上一次成功结果的差值解释修改，不混淆累计和单次改动。"""

from dataclasses import dataclass
from .presets import LABELS, ALIGNS, LINE, COLORS


def compute_target(b):
    if not b.target or not b.modified:
        return b.original
    new = b.original.copy()
    for k, v in b.target.items():
        if v is None or v == "" or v == "keep":
            continue
        if k in ("bold", "italic"):
            v = v == "on"
        if k == "indent" and (
            b.numbered or b.original.get("hanging") or b.original.get("tabs") and "\t" in b.text
        ):
            continue
        if k == "line" and b.target.get("line_mode") == "keep":
            continue
        if k in ("next", "keep_lines", "break_before") and not v:
            continue
        new[k] = v
    return new


def _value(d, key):
    v = d.get(key)
    if v is None:
        return "继承"
    if key in ("size", "tracking"):
        return f"{v:g} 磅"
    if key == "color":
        return COLORS.get(v, "#" + str(v))
    if key == "line":
        mode = d.get("line_mode", "auto")
        return f"{v:g} 倍" if mode == "auto" else f"{LINE.get(mode, '')} {v:g} 磅"
    if key in ("before", "after"):
        return f"{v:g} " + ("行" if d.get(key + "_unit") == "line" else "磅")
    if key == "indent":
        return f"{v:g} 字符"
    if key == "align":
        return ALIGNS.get(v, v)
    if key == "bold":
        return "加粗" if v else "常规"
    if key == "italic":
        return "斜体" if v else "直立"
    if isinstance(v, bool):
        return "开" if v else "关"
    return str(v)


KEYS = {
    "tracking": "字距",
    "size": "字号",
    "line": "行距",
    "cn": "中文",
    "en": "西文",
    "color": "颜色",
    "bold": "字重",
    "italic": "字形",
    "align": "对齐",
    "indent": "首行",
    "before": "段前",
    "after": "段后",
    "next": "与下段同页",
    "keep_lines": "段中不分页",
    "break_before": "段前分页",
}


def readable_delta(old, new, limit=3):
    messages = []
    for key, label in KEYS.items():
        left, right = _value(old, key), _value(new, key)
        if left != right:
            messages.append(f"{label} {left} → {right}")
            if len(messages) >= limit:
                break
    return "    ·    ".join(messages)


@dataclass(frozen=True)
class Revision:
    ids: tuple = ()
    title: str = ""
    page_change: bool = False


def compare_results(previous, current, previous_name, current_name):
    if previous is None or len(previous.blocks) != len(current.blocks):
        return Revision()
    ids = tuple(b.id for a, b in zip(previous.blocks, current.blocks) if a.layout_id != b.layout_id)
    pages = previous.page_state != current.page_state
    if previous_name != current_name:
        text = f"{previous_name}  →  {current_name}"
    elif not ids:
        text = "页边距已更新" if pages else "未改变当前文稿版式"
    else:
        a, b = previous.blocks[ids[0]], current.blocks[ids[0]]
        roles = {current.blocks[i].role for i in ids}
        role = LABELS[b.role] if len(roles) == 1 else "多类段落"
        if all(current.blocks[i].skipped for i in ids):
            text = role + "  ·  已保留原样"
        elif len(ids) == 1 and a.role != b.role:
            text = f"{LABELS[a.role]}  →  {LABELS[b.role]}"
        elif len(roles) > 1:
            text = "已更新多类段落的格式"
        else:
            different = set(a.modified) ^ set(b.modified)
            detail = readable_delta(compute_target(a), compute_target(b), 1)
            if b.kind == "table" or b.role == "picture" or not detail:
                detail = "、".join(sorted(different)) or "布局已调整"
                if different and different.issubset(a.modified):
                    detail = "取消" + detail
            text = f"{role}  ·  {detail}"
    if pages and ids:
        text += "  ·  含页边距"
    return Revision(ids, text, pages)
