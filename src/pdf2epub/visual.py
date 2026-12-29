"""Reconstruct rows and keep ambiguous islands of ink together in PDF points."""

import re
from itertools import groupby
from statistics import median
from unicodedata import normalize

from .domain import Block, Rect, Source


def envelope(boxes):
    boxes = tuple(boxes)
    return Rect(min(b.left for b in boxes), min(b.top for b in boxes),
                max(b.right for b in boxes), max(b.bottom for b in boxes))


def height(box):
    return box.bottom - box.top


def title_key(text):
    return "".join(c for c in normalize("NFKC", text).casefold() if c.isalnum())


def spaces(left, right):
    if not left or not right or left.endswith("-"):
        return ""
    if re.search(r"[\u3000-\u9fff，。]$", left) and re.match(r"[\u3000-\u9fff，。]", right):
        return ""
    return " "


def visual_rows(lines):
    def center(i):
        box = lines[i].box
        return box.top + height(box) / 2

    rows = []
    for i in sorted(range(len(lines)), key=center):
        if rows:
            first = rows[-1][0]
            tolerance = 0.45 * max(height(lines[first].box), height(lines[i].box))
            if center(i) - center(first) <= tolerance:
                rows[-1].append(i)
                continue
        rows.append([i])
    return [tuple(sorted(ids, key=lambda i: lines[i].box.left)) for ids in rows]


def printed_label(text):
    return re.fullmatch(r"(?:\d+|[ivxlcdmIVXLCDM]+)", text)


def contents_rows(page, rows, titles):
    """Require a repeated right edge plus independent link or outline evidence."""
    candidates = {}
    for ids in rows:
        last = page.lines[ids[-1]]
        label = last.text.split()[-1] if last.text.strip() else ""
        if not printed_label(label) or (len(ids) == 1 and label == last.text):
            continue
        text = " ".join(page.lines[i].text for i in ids)
        title = text[:-len(label)].strip()
        box = envelope(page.lines[i].box for i in ids)
        linked = any(a.target.startswith("#p") and a.box.overlaps(box) for a in page.links)
        candidates[ids] = (last.box.right, linked or title_key(title) in titles)
    supported = [x for x, evidence in candidates.values() if evidence]
    if len(supported) < 2:
        return set()
    edge = median(supported)
    aligned = {ids for ids, (x, _) in candidates.items() if abs(x - edge) <= 3}
    return aligned if sum(candidates[i][1] for i in aligned) >= 2 else set()


def column_pair(page, ids):
    if len(ids) != 2:
        return False
    a, b = (page.lines[i] for i in ids)
    return (b.box.left - a.box.right > 2 * height(a.box)
            and a.group != b.group and len(a.text.split()) >= 3 and len(b.text.split()) >= 3)


def reading_order(page, rows, contents):
    for paired, group in groupby(rows, lambda ids: ids not in contents and column_pair(page, ids)):
        run = list(group)
        if paired and len(run) >= 3:
            left = [page.lines[a] for a, b in run]
            right = [page.lines[b] for a, b in run]
            gutter = min(l.box.left for l in right) - max(l.box.right for l in left)
            if gutter > 0 and all(len({l.group for l in col}) == 1 for col in (left, right)):
                for column in zip(*run):
                    for i in column:
                        yield (i,)
                continue
        yield from run


def risk(lines, contents):
    if any(l.mono for l in lines):
        return "code"
    if any(re.search("[\ufffd\ue000-\uf8ff∑∫√∏∂∇∮]", l.text) for l in lines):
        return "formula"
    for a, b in zip(lines, lines[1:]):
        gap = b.box.left - a.box.right
        scale = max(height(a.box), height(b.box))
        if gap < -0.12 * scale:
            return "overprint"
        if not contents and gap > 2 * scale:
            return "columns"
    return ""


def row_block(page, ids, contents, titles):
    lines = [page.lines[i] for i in ids]
    source = Source(page.number, envelope(l.box for l in lines), ids)
    reason = risk(lines, contents)
    if reason:
        return Block("image", source, role=reason)
    text = ""
    for line in lines:
        text += spaces(text, line.text) + line.text
    if contents:
        return Block("contents", source, text)
    if title_key(text) in titles:
        return Block("heading", source, text)
    return Block("line", source, text)


def joined(a, b):
    bounds = envelope((a.source.box, b.source.box))
    ids = a.source.lines + b.source.lines
    return Block("image", Source(a.source.page, bounds, ids), role=a.role or b.role)


def add_image(blocks, image):
    """Grow a rectangle to a fixed point before claiming any neighbouring text."""
    index = len(blocks)
    while True:
        for i, block in enumerate(blocks):
            if image.source.box.overlaps(block.source.box):
                index = min(i, index)
                image = joined(image, blocks.pop(i))
                break
        else:
            break
    if index == len(blocks):
        index = next((i for i, b in enumerate(blocks)
                      if b.source.box.top > image.source.box.top), index)
    blocks.insert(index, image)


def regions(page, titles, outline):
    rows = visual_rows(page.lines)
    contents = contents_rows(page, rows, outline)
    blocks = []
    images = []
    previous = None
    for ids in reading_order(page, rows, contents):
        block = row_block(page, ids, ids in contents, titles)
        if block.kind == "image":
            gap = block.source.box.top - previous.source.box.bottom if previous else None
            if previous and previous.kind == "image" and 0 <= gap < 12:
                block = joined(images.pop(), block)
            images.append(block)
        else:
            blocks.append(block)
        previous = block
    images.extend(Block("image", Source(page.number, rect), role="graphic") for rect in page.graphics)
    for image in images:
        add_image(blocks, image)
    return blocks
