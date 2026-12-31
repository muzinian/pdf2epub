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


def contains_center(box, word):
    return (box.left <= (word.left + word.right) / 2 <= box.right
            and box.top <= (word.top + word.bottom) / 2 <= box.bottom)


def script(piece, line):
    if not piece.text.strip("′″‴"):
        return ""
    if any(s and s.family == "ams" for s in piece.styles):
        # A normal-size double-struck glyph has a shallow bounding box; a smaller
        # glyph in an actual index must still be tested against its neighbours.
        sizes = [w.size for w in line.fragments if w.size]
        if not sizes or not piece.size or piece.size >= .9*max(sizes):
            return ""
    scale = height(line.box)
    if not scale or height(piece.box) > 0.65 * scale:
        return ""
    center = (piece.box.top + piece.box.bottom) / 2 - line.box.top
    if center < 0.35 * scale or (height(piece.box) < .5*scale and center < .375*scale):
        return "sup"
    # A stacked operator can raise the row top. Check a trailing note
    # against the preceding punctuation before treating it as baseline text.
    if (piece.text.isdecimal() and len(line.fragments) >= 2 and piece is line.fragments[-1]
            and line.fragments[-2].text in (".", "!", "?")):
        stop = line.fragments[-2].box
        if (height(piece.box) < .6*height(stop) and piece.box.bottom <= stop.top+.6*height(stop)
                and abs(piece.box.left-stop.right) < .15*scale):
            return "sup"
    if center > 0.65 * scale:
        return "sub"
    return ""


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
    for i in sorted((j for j, line in enumerate(lines) if line.absorbed_by is None), key=center):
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
        # A raised note or the last word of a sentence is not a page label.
        if last.fragments and script(last.fragments[-1], last) == "sup":
            continue
        if len(ids) == 1 and title.endswith(",") and title_key(title) not in titles:
            continue
        label_box = last.fragments[-1].box if len(ids) == 1 and last.fragments else box
        linked = any(a.target.startswith("#p") and a.box.overlaps(label_box)
                     and a.target != f"#p{page.number}" for a in page.links)
        candidates[ids] = (last.box.right, linked or title_key(title) in titles)
    supported = [x for x, evidence in candidates.values() if evidence]
    if len(supported) < 2:
        return set()
    edge = median(supported)
    aligned = {ids for ids, (x, _) in candidates.items() if abs(x - edge) <= 3
               and not (len(ids) >= 2 and all(linked_number(page, i) for i in ids[:2]))}
    return aligned if sum(candidates[i][1] for i in aligned) >= 2 else set()


def column_pair(page, ids):
    if len(ids) != 2:
        return False
    a, b = (page.lines[i] for i in ids)
    return (b.box.left - a.box.right > 2 * height(a.box)
            and a.group != b.group and len(a.text.split()) >= 3 and len(b.text.split()) >= 3)


def index_columns(page, rows):
    """Separate a linked index only when both sides have independent references."""
    if len(page.links) < 6:
        return
    mid = page.bounds.right / 2
    left, right, count = [], [], 0
    for ids in rows:
        a = tuple(i for i in ids if page.lines[i].box.right <= mid)
        b = tuple(i for i in ids if page.lines[i].box.left >= mid)
        if len(a) + len(b) != len(ids):
            return
        if a:
            left.append(a)
        if b:
            right.append(b)
        if a and b and all(linked_number(page, part[-1]) for part in (a, b)):
            count += 1
    if count >= 3:
        yield from left
        yield from right


def linked_number(page, index):
    line = page.lines[index]
    return re.search(r"\d+$", line.text) and any(
        a.target.startswith("#p") and line.box.overlaps(a.box) for a in page.links
    )


def reading_order(page, rows, contents):
    if not contents:
        central = [ids for ids in rows if 0.1 < page.lines[ids[0]].box.top / page.bounds.bottom < 0.95]
        columns = list(index_columns(page, central))
        if columns:
            start = rows.index(central[0])
            yield from rows[:start]
            yield from columns
            yield from rows[start + len(central):]
            return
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
    if any(l.math_crop for l in lines):
        return "formula"
    if any(l.mono for l in lines):
        return "code"
    for line in lines:
        if re.search("[\ufffd\ue000-\uf8ff]", line.text):
            return "formula"
        # Only waive the fallback for operators claimed by a reconstructed expression.
        operators = re.findall("[∑∫√∏∂∇∮]", line.text)
        if operators and operators != [c for w in line.fragments if w.expression
                                       for c in w.text if c in "∑∫√∏∂∇∮"]:
            return "formula"
    for a, b in zip(lines, lines[1:]):
        gap = b.box.left - a.box.right
        scale = max(height(a.box), height(b.box))
        if gap < -0.12 * scale:
            return "overprint"
        if not contents and gap > 2 * scale:
            return "columns"
    return ""


def sentence_end(line):
    text = line.text.rstrip()
    if line.fragments:
        last = line.fragments[-1]
        if last.text.isdecimal() and script(last, line) == "sup":
            text = text.removesuffix(last.text).rstrip()
    return text.rstrip(")’”").endswith((".", "!", "?", "。"))


def row_block(page, ids, contents, titles):
    lines = [page.lines[i] for i in ids]
    source = Source(page.number, envelope(l.box for l in lines), ids)
    end_mark = "□" if len(lines) == 1 and lines[0].terminal else ""
    if (len(lines) == 1 and not contents and lines[0].text.endswith((" △", " □", " ∎"))
            and lines[0].fragments and (lines[0].box.right > page.bounds.right * .72 or lines[0].text.endswith(". △")
                or any(f.box.left > lines[0].box.right and f.box.overlaps(
                    Rect(f.box.left, source.box.top, f.box.right, source.box.bottom))
                       for f in page.side_figures))
            and lines[0].fragments[-1].text == lines[0].text[-1]
            and not any(a.box.overlaps(lines[0].fragments[-1].box) for a in page.links)):
        end_mark = lines[0].text[-1]
    if (len(lines) == 2 and not contents and lines[-1].text in ("△", "□", "∎", "◻")
            and (sentence_end(lines[0]) or any(w.expression for w in lines[0].fragments))
            and (lines[1].box.left > page.bounds.right * .72 or any(
                f.box.top < lines[1].box.top < f.box.bottom and 0 < f.box.left-lines[1].box.right < 2*height(lines[0].box)
                for f in page.side_figures))
            and lines[1].box.left > lines[0].box.right
            and not any(a.box.overlaps(lines[1].box) for a in page.links)):
        end_mark = lines[1].text
    reason = risk(lines[:1] if end_mark and len(lines) == 2 else lines, contents)
    if reason:
        return Block("image", source, role=reason)
    text = ""
    for line in lines:
        text += spaces(text, line.text) + line.text
    if contents:
        return Block("contents", source, text)
    if title_key(text) in titles:
        return Block("heading", source, text)
    return Block("line", source, text, end_mark=end_mark)


def joined(a, b):
    bounds = envelope((a.source.box, b.source.box))
    ids = a.source.lines + b.source.lines
    return Block("image", Source(a.source.page, bounds, ids), role=a.role or b.role)


def intersects(image, block):
    a, b = image.source.box, block.source.box
    if not a.overlaps(b):
        return False
    # Adjacent extracted line boxes can share a thin band of leading.
    overlap = min(a.bottom, b.bottom) - max(a.top, b.top)
    return block.kind == "image" or overlap > 0.1 * min(height(a), height(b))


def add_image(blocks, image, index=None):
    """Grow a rectangle to a fixed point before claiming any neighbouring text."""
    while True:
        for i, block in enumerate(blocks):
            if intersects(image, block):
                index = min(i, index) if index is not None else i
                image = joined(image, blocks.pop(i))
                break
        else:
            break
    if index is None:
        index = next((i for i, b in enumerate(blocks)
                      if b.source.box.top > image.source.box.top), len(blocks))
    blocks.insert(index, image)


def wrapped_entry(previous, block, outline):
    if previous.kind != "line" or block.kind != "contents":
        return False
    a, b = previous.source.box, block.source.box
    title = previous.text + block.text.rsplit(maxsplit=1)[0]
    return (title_key(title) in outline and abs(a.left-b.left) <= 2 * height(a)
            and -0.2 * height(a) <= b.top - a.bottom <= height(a))


def regions(page, titles, outline, omitted=(), grids=()):
    hidden = set(omitted)
    for figure in page.side_figures:
        hidden.update(figure.lines)
    rows = [tuple(i for i in ids if i not in hidden) for ids in visual_rows(page.lines)]
    rows = [ids for ids in rows if ids]
    # A detached margin glyph must not widen a diagram to the page edge.
    detached = []
    for k, ids in enumerate(rows):
        last = page.lines[ids[-1]]
        if (last.text in ("△","□","∎") and not last.mono
                and last.box.left > .8*page.bounds.right
                and not any(a.box.overlaps(last.box) for a in page.links)
                and not any(g.overlaps(last.box) for g in page.graphics)
                and (len(ids) != 2 or any(g.overlaps(page.lines[ids[0]].box) for g in page.graphics))):
            detached.append(ids[-1])
            rows[k] = ids[:-1]
    rows = [ids for ids in rows if ids]
    contents = contents_rows(page, rows, outline)
    protected = {}
    for role, source in grids:
        if any(i in hidden or page.lines[i].absorbed_by is not None for i in source.lines):
            continue
        hits = [ids for ids in rows if set(ids).intersection(source.lines)]
        if (not any(ids in contents for ids in hits)
                and tuple(i for ids in hits for i in ids) == source.lines):
            for ids in hits:
                protected[ids] = (role, source)
    blocks = []
    previous = None
    for ids in reading_order(page, rows, contents):
        if ids in protected:
            role, source = protected[ids]
            if ids[0] == source.lines[0]:
                blocks.append(Block("image", source, role=role))
            previous = None
            continue
        block = row_block(page, ids, ids in contents, titles)
        if previous and wrapped_entry(previous, block, outline):
            start = blocks.pop()
            block.text = start.text + spaces(start.text, block.text) + block.text
            block.source = Source(page.number, envelope((start.source.box, block.source.box)),
                                  start.source.lines + ids)
        if block.kind == "image":
            gap = block.source.box.top - previous.source.box.bottom if previous else None
            if previous and previous.kind == "image" and 0 <= gap < 12:
                block = joined(blocks.pop(), block)
        blocks.append(block)
        previous = block
    for image in tuple(blocks):
        if image.kind == "image" and image in blocks:
            index = blocks.index(image)
            add_image(blocks, blocks.pop(index), index)
    for rect in page.graphics:
        # Only consume the vector glyph if its associated text survived region recovery.
        if any(b.end_mark == "□" and b.kind == "line"
               and page.lines[b.source.lines[-1]].terminal == rect for b in blocks):
            continue
        add_image(blocks, Block("image", Source(page.number, rect), role="graphic"))
    for i in detached:
        line = page.lines[i]
        pos = next((k for k,b in enumerate(blocks) if b.source.box.top > line.box.bottom),len(blocks))
        blocks.insert(pos, Block("line", Source(page.number,line.box,(i,)), line.text, end_mark=line.text))
    return blocks


def protect_ink(page, blocks):
    """Allow glyph overhang beyond measured boxes without crossing adjacent text."""
    bounds = page.bounds
    for block in blocks:
        source = block.source
        if block.kind != "image" or block.role == "diagram" or not source.lines or source.box == bounds:
            continue
        box = source.box
        left, right = max(0, box.left - 1), min(bounds.right, box.right + 1)
        top, bottom = max(0, box.top - 1.5), min(bounds.bottom, box.bottom + 0.75)
        for index, line in enumerate(page.lines):
            if index in source.lines:
                continue
            other = line.box
            if other.left < right and other.right > left:
                if other.top < box.top < other.bottom and other.bottom-box.top < .1*height(box):
                    top = max(top, box.top)
                if other.bottom <= box.top:
                    top = max(top, (box.top + other.bottom) / 2)
                if other.top >= box.bottom:
                    bottom = min(bottom, (box.bottom + other.top) / 2)
            if other.top < bottom and other.bottom > top:
                if other.right <= box.left:
                    left = max(left, (box.left + other.right) / 2)
                if other.left >= box.right:
                    right = min(right, (box.right + other.left) / 2)
        block.crop_bounds = Rect(left, top, right, bottom)
