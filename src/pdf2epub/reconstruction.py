"""Isolate ink before region fallback, retaining physical line numbers in a derived view."""

from dataclasses import replace
from itertools import chain
import re

from .arrow_rows import mapping_row, recover_arrows
from .domain import Rect, Source, TextFragment
from .mathematics import fragments
from .strokes import terminal_box
from .visual import contains_center, envelope, height, risk, script, sentence_end, visual_rows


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


def overlay(first, second, scale):
    """Only compose a centered tilde printed above the other glyph."""
    upper, base = sorted((first, second), key=lambda w: w.box.top)
    a, b = upper.box, base.box
    if (upper.text != "∼" or not 0 < b.top-a.top < .6*scale
            or abs(a.left+a.right-b.left-b.right) > .35*scale):
        return
    if base.text == "=":
        return "≅"
    if base.text == "=⇒":
        return "⟹̃"
    if base.text in ("−→", "→", "⟶"):
        return ("⟶" if base.text == "−→" else base.text) + "̃"


def local_crop(page, pair, scale):
    box = envelope(w.box for w in pair)
    if (box.right-box.left > 2*scale or height(box) > 1.6*scale
            or any(len(w.text)>2 for w in pair)
            or not any(s and s.family == "math" for w in pair for s in w.styles)):
        return
    crop = Rect(box.left-.5, box.top-.5, box.right+.5, box.bottom+.5)
    if (not within(crop, page.bounds) or any(a.box.overlaps(crop) for a in page.links)
            or any(w not in pair and w.box.overlaps(crop) for line in page.lines for w in line.fragments)):
        return
    return crop


def reassemble(page, ids):
    lines = [page.lines[i] for i in ids]
    if (len(ids) < 2 or risk(lines, False) != "overprint"
            or any(not l.fragments or l.terminal for l in lines)
            or any(l.absorbed_by is not None for l in lines)):
        return
    box = envelope(l.box for l in lines)
    scale = max(height(l.box) for l in lines)
    if any(b.overlaps(box) and min(b.bottom-box.top,box.bottom-b.top) > .05*scale
           for b in page.graphics):
        return
    prose = any(re.search(r"[^\W\d_]{2,}", l.text) for l in lines)
    words = sorted(chain.from_iterable(l.fragments for l in lines),
                   key=lambda w: (w.box.left, w.text == "̸"))
    # A slash of zero advance can be emitted before or after the printed base.
    # Resolve it last so that a tilde and equals first become one relation.
    for i in range(1, len(words)):
        if (words[i-1].text == "̸" and words[i].text in ("=", "∼")
                and abs(words[i-1].box.left-words[i].box.left) < .2):
            words[i-1], words[i] = words[i], words[i-1]
    reference = replace(lines[0], box=box, fragments=tuple(words))
    resolved, output = [], []
    for word in words:
        if not output:
            output.append(word)
            continue
        prior = output[-1]
        gap = word.box.left - prior.box.right
        if (gap > 2*scale and word is words[-1] and word.text in ("△", "□", "∎")
                and prior.text.endswith((".", "!", "?"))):
            output.append(word)
            continue
        if gap > 2*scale:
            return
        if gap >= -.12*scale:
            output.append(word)
            continue
        pair = (prior, word)
        bounds = envelope(w.box for w in pair)
        if (prior.inline_crop or any(a.box.overlaps(bounds) for a in page.links)
                or any(w.overlines for w in pair)):
            return
        if (word.text in ("′", "″", "‴") and script(prior, reference) == "sub"
                and word.box.bottom <= prior.box.top + .15*scale):
            resolved.append("prime")
            output.append(word)
            continue
        if ({script(w, reference) for w in pair} == {"sup", "sub"}
                and not prior.box.overlaps(word.box) and len(output) >= 2
                and abs(bounds.left-output[-2].box.right) < .3*scale):
            output.append(word)
            resolved.append("subsup")
            continue
        value = overlay(*pair, scale)
        if (word.text == "̸" and abs(word.box.left-prior.box.left) < .2
                and word.box.top < prior.box.bottom and prior.box.top < word.box.bottom):
            value = {"=": "≠", "≡": "≢", "≅": "≇"}.get(prior.text)
        if not value and not prose:
            return
        crop = None if value else local_crop(page, pair, scale)
        if not value and not crop:
            return
        resolved.append(value or "inline_crop")
        output[-1] = replace(prior, text=value or prior.text+word.text, box=bounds,
                             styles=(None,)*len(value) if value else (),
                             inline_crop=crop, italic=False)
    if not resolved and prose and all(l.group == lines[0].group for l in lines):
        main = max(lines, key=lambda l: len(l.text))
        if all(not l.text.strip("′″‴") for l in lines if l is not main):
            resolved.append("prime")
    if resolved and (prose or any(v not in ("subsup", "inline_crop") for v in resolved)):
        return rebuild(reference, output), resolved


def isolate_formulas(page, ids, scale):
    """Use the smallest unambiguous run for undecoded stacked glyphs inside prose."""
    lines = [page.lines[i] for i in ids]
    if (risk(lines, False) != "overprint" or len({l.group for l in lines}) != 1
            or any(not l.fragments or l.terminal for l in lines)):
        return
    words = sorted(chain.from_iterable(l.fragments for l in lines), key=lambda w: w.box.left)
    if not any(re.search(r"[^\W\d_]{3,}", w.text) for w in words):
        return
    row = envelope(l.box for l in lines)
    if height(row) > 1.3*scale or any(g.overlaps(row) for g in page.graphics):
        return
    clusters = []
    edge = row.left
    for w in words:
        if w.box.left-edge > 2*scale:
            return
        if not clusters or w.box.left >= edge-.08*scale:
            clusters.append([])
        clusters[-1].append(w)
        edge = max(edge,w.box.right)
    result, changes = [], []
    for cluster in clusters:
        if len(cluster) == 1:
            result.extend(cluster)
            continue
        box = envelope(w.box for w in cluster)
        if (box.right-box.left > 5*scale or any(len(w.text) > 3 for w in cluster)
                or not any(s and s.family == "math" for w in cluster for s in w.styles)):
            return
        # A large accent's metric box can extend down into the next line.
        below = [l.box.top for i,l in enumerate(page.lines) if i not in ids
                 and l.box.left < box.right and box.left < l.box.right
                 and l.box.top > row.top+.9*scale]
        bottom = min([row.bottom+.2, *below])
        crop = Rect(box.left-.4, row.top-.4, box.right+.4, bottom)
        if (not within(crop,page.bounds) or any(a.box.overlaps(crop) for a in page.links)
                or any(w.box.overlaps(crop) for w in words if w not in cluster)
                or any(l.box.overlaps(crop) and min(l.box.bottom-crop.top,crop.bottom-l.box.top) > .22*scale
                       for i,l in enumerate(page.lines) if i not in ids)):
            return
        alt = "".join(t.value for t in fragments(("",w,"") for w in cluster))
        result.append(TextFragment(alt, box, cluster[0].order,
                                   inline_crop=crop, size=.8*scale))
        changes.append("inline_crop")
    if changes:
        return rebuild(lines[0],result), changes


def diagram_bounds(page, rect, scale, hidden):
    """Include compact node labels just beyond the end of a shaft."""
    if height(rect) < 1.5*scale or rect.right-rect.left < scale:
        return rect
    labels = []
    # Diagonal paths may lack a separately extracted vertical stroke.
    # Require a cluster of compact labels inside the drawing in that case.
    interior = [l for l in page.lines if l.box.overlaps(rect) and not l.mono and l.text]
    cluster = len(interior) >= 3 and all(not re.search(r"[^\W\d_]{3,}", l.text) for l in interior)
    for i, line in enumerate(page.lines):
        b = line.box
        if (i in hidden or line.mono or not line.fragments or line.absorbed_by is not None
                or b.right-b.left > 5*scale or height(b) > 1.25*scale
                or not -.25*scale <= max(rect.top-b.bottom, b.top-rect.bottom,
                                         rect.left-b.right, b.left-rect.right) <= .45*scale
                or re.search(r"[^\W\d_]{3,}|[=;!?]", line.text)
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


def detached_reference(page, ids):
    if len(ids) != 3:
        return
    body, number, end = (page.lines[i] for i in ids)
    if (end.text not in ("△", "□", "∎") or end.box.left < .72*page.bounds.right
            or not body.fragments or not number.text.isdecimal() or len(number.fragments) != 1
            or not sentence_end(body) or not -.05*height(body.box) <= number.box.left-body.box.right < .3*height(body.box)
            or script(number.fragments[0],body) != "sup"
            or not any(contains_center(a.box,number.box) and a.target == f"#p{page.number}"
                       and a.position and a.position[1] > body.box.bottom for a in page.links)):
        return
    return rebuild(body, body.fragments + number.fragments)


def reconstruct_page(page, scale, report):
    if not scale or page.rotation:
        return page
    for rect in page.graphics:
        separated = side_figure(page, rect, scale)
        if separated:
            page = separated
            report.records.append(dict(kind="side_figure", page=page.number,
                                       lines=page.side_figures[-1].lines, bounds=vars(page.side_figures[-1].box)))
    labels = {i for src in page.side_figures for i in src.lines}
    page = recover_arrows(page, scale, labels, report)
    graphics = []
    for rect in page.graphics:
        grown = diagram_bounds(page, rect, scale, labels)
        if grown != rect:
            report.records.append(dict(kind="diagram_labels", page=page.number, bounds=vars(grown)))
        graphics.append(grown)
    page = replace(page, graphics=tuple(graphics))
    lines = list(page.lines)
    for ids in visual_rows(page.lines):
        if labels.intersection(ids) or any(l.absorbed_by in ids for l in page.lines):
            continue
        reference = detached_reference(page, ids)
        if reference:
            ids = ids[:2]
            result = reference, ["note_reference"]
        elif mapped := mapping_row(page, ids, scale):
            result = rebuild(lines[ids[0]], mapped), ["mapping"]
        else:
            result = reassemble(page, ids) or isolate_formulas(page, ids, scale)
        if not result:
            continue
        line, changes = result
        primary = min(ids)
        lines[primary] = line
        for i in ids:
            if i != primary:
                lines[i] = replace(lines[i], text="", fragments=(), absorbed_by=primary)
        report.records.append(dict(kind="reassembled", page=page.number, lines=ids, changes=changes))
        if "inline_crop" in changes:
            report.warn(page.number, "Isolated overprinted symbols", code="layout.inline_crop",
                        action="inline_crop", degraded=True, lines=ids)
    merged = replace(page, lines=tuple(lines))
    for rect in page.graphics:
        index = terminal_box(merged, rect)
        if index is not None and not lines[index].terminal:
            lines[index] = replace(lines[index], terminal=rect)
            report.records.append(dict(kind="end_mark", page=page.number, line=index, symbol="□"))
    return replace(page, lines=tuple(lines))


def reconstruct(raw, scale, report):
    return replace(raw, pages=tuple(reconstruct_page(p, scale, report) for p in raw.pages))
