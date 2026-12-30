"""Image ownership and side figures, independent of formula tokenization."""

from dataclasses import replace
import re

from .domain import Rect, Source
from .visual import envelope, height, visual_rows


def rebuild(line, words):
    return replace(line, text=" ".join(w.text for w in words), fragments=tuple(words),
                   box=envelope(w.box for w in words))


def within(box, area):
    return (area.left <= box.left and box.right <= area.right
            and area.top <= box.top and box.bottom <= area.bottom)


def side_figure(page, rect, scale):
    """Require a compact diagram, separate labels and a sustained prose column."""
    width = page.bounds.right
    on_left = rect.right < .45 * width
    if not ((on_left or rect.left > .55 * width) and 1.5 * scale < height(rect) < .3 * page.bounds.bottom
            and 1.5 * scale < rect.right - rect.left < .4 * width):
        return
    band = Rect(rect.left - scale, rect.top - scale, rect.right + scale, rect.bottom + scale)
    labels, ids, body, moved = [], [], {}, []
    for i, line in enumerate(page.lines):
        if not (rect.top - .5*scale < (line.box.top+line.box.bottom)/2 < rect.bottom + .5*scale):
            continue
        if line.mono or not line.fragments or line.terminal or line.math_crop:
            return
        def outside(w):
            return w.box.left > band.right if on_left else w.box.right < band.left
        prose = tuple(w for w in line.fragments if outside(w))
        marks = tuple(w for w in line.fragments if not outside(w))
        if any(not within(w.box, band) or len(w.text) > 4 for w in marks):
            return
        labels.extend(marks)
        if prose:
            body[i] = rebuild(line, prose) if marks else line
            moved.extend(marks)
        else:
            ids.append(i)
    if len(ids) < 2 or len(body) < 3 or len(labels) < 3:
        return
    rows = visual_rows(list(body.values()))
    ordered = list(body.values())
    boxes = [envelope(ordered[i].box for i in row) for row in rows]
    if (sum(b.right-b.left >= .3*width for b in boxes) < 3
            or sum(bool(re.search(r"[^\W\d_]{3,}", l.text)) for l in ordered) < 3
            or any(not .45*scale < b.top-a.top < 1.65*scale for a,b in zip(boxes, boxes[1:]))):
        return
    box = envelope([rect, *(w.box for w in labels)])
    gutter = (min(b.left for b in boxes) - box.right if on_left else
              box.left - max(b.right for b in boxes))
    if gutter < .5 * scale:
        return
    crop = Rect(box.left-1, box.top-1, box.right+1, box.bottom+1)
    if (not within(crop, page.bounds) or any(a.box.overlaps(crop) for a in page.links)
            or any(r != rect and r.overlaps(crop) for r in page.graphics)
            or any(l.box.overlaps(crop) for i,l in enumerate(page.lines)
                   if i not in ids and i not in body)):
        return
    lines = list(page.lines)
    for i, line in body.items():
        lines[i] = line
    # Keep labels in the crop only, including any appended to a prose line.
    lines[ids[0]] = rebuild(lines[ids[0]], (*lines[ids[0]].fragments, *moved))
    source = Source(page.number, crop, tuple(ids))
    return replace(page, lines=tuple(lines), graphics=tuple(b for b in page.graphics if b != rect),
                   side_figures=page.side_figures+(source,))


def diagram_bounds(page, rect, scale, hidden):
    """Include compact node labels just beyond the end of a shaft."""
    if height(rect) < 1.5*scale or rect.right-rect.left < scale:
        return rect
    labels = []
    # Diagonal paths may lack a separately extracted vertical stroke.
    # Require a cluster of compact labels inside the drawing in that case.
    interior = [l for l in page.lines if l.box.overlaps(rect) and not l.mono and l.text]
    def label(line, *, inside=False):
        # Evaluate each run against the drawing's scale. A multi-letter math
        # identifier is still a node, while long prose runs must stay outside.
        return (line.fragments and not line.mono and line.box.right-line.box.left <= 5*scale
                and height(line.box) <= 1.25*scale and not re.search(r"[=;!?]", line.text)
                and all(not re.search(r"[^\W\d_]{3,}", w.text)
                        or (inside and len(w.styles) == len(w.text) and all(
                            s and s.family in ("math", "ams") for s in w.styles))
                        for w in line.fragments))

    cluster = len(interior) >= 3 and all(label(l, inside=True) for l in interior)
    for i, line in enumerate(page.lines):
        b = line.box
        if (i in hidden or line.mono or not line.fragments or line.absorbed_by is not None
                or not label(line)
                or not -.25*scale <= max(rect.top-b.bottom, b.top-rect.bottom,
                                         rect.left-b.right, b.left-rect.right) <= .45*scale
                or not any(s and s.family in ("math", "ams") for w in line.fragments for s in w.styles)):
            continue
        if cluster or any(s.left == s.right and b.left <= s.left <= b.right
               and (0 <= s.top-b.bottom < .85*scale or 0 <= b.top-s.bottom < .85*scale)
               and within(s,rect) for s in page.strokes):
            labels.append(i)
    if not labels:
        return rect
    # A node's subscript may have a separate text box outside the shaft.
    nodes = tuple(labels)
    labels.extend(i for i,l in enumerate(page.lines) if i not in hidden and i not in labels
                  and l.text.isalnum() and len(l.text) <= 2 and height(l.box) < .7*scale
                  and any(l.box.overlaps(page.lines[j].box) for j in nodes))
    grown = envelope([rect, *(page.lines[i].box for i in labels)])
    if (any(b != rect and grown.overlaps(b) for b in page.graphics)
            or any(grown.overlaps(a.box) for a in page.links)
            or any(grown.overlaps(l.box) and i not in labels and not rect.overlaps(l.box)
                   for i, l in enumerate(page.lines))):
        return rect
    return grown
