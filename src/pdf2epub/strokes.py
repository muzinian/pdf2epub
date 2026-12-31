"""Independent short stroke evidence for vector accents and end marks."""

from dataclasses import replace
import json
import os
import subprocess

from .domain import Rect
from .math_spans import decorate
from .tools import ROOT
from .visual import sentence_end


def with_strokes(raw, source, work, report):
    env = dict(os.environ, CLANG_MODULE_CACHE_PATH=str(work / "modules"))
    try:
        data = subprocess.check_output(["swift", ROOT / "native/strokes.swift", source],
                                       env=env, stderr=subprocess.PIPE)
        pages = tuple(replace(p, strokes=tuple(Rect(*coords) for coords in rows))
                      for p, rows in zip(raw.pages, json.loads(data), strict=True))
        return replace(raw, pages=pages)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        report.warn(None, str(exc), code="strokes.unavailable", degraded=True,
                    action="retain raster evidence and review math accents")
        return raw


def square(box, strokes):
    """Require four actual sides, not just a square bounding rectangle."""
    sides = [s for s in strokes if box.left <= s.left and s.right <= box.right
             and box.top <= s.top and s.bottom <= box.bottom]
    vertical = sorted((s for s in sides if s.right-s.left < .03), key=lambda s: s.left)
    horizontal = sorted((s for s in sides if s.bottom-s.top < .03), key=lambda s: s.top)
    if len(vertical) != 2 or len(horizontal) != 2:
        return
    left, right = vertical
    top, bottom = horizontal
    w, h = right.left-left.left, bottom.top-top.top
    if not (3 < w < 18 and .85*h <= w <= 1.15*h):
        return
    if any(abs(v.top-top.top) > .6 or abs(v.bottom-bottom.top) > .6 for v in vertical):
        return
    if any(abs(b.left-left.left) > .6 or abs(b.right-right.left) > .6 for b in horizontal):
        return
    return Rect(left.left, top.top, right.left, bottom.top)


def terminal_box(page, box):
    mark = square(box, page.strokes)
    if not mark or mark.left < .72*page.bounds.right or any(a.box.overlaps(mark) for a in page.links):
        return
    mid = (mark.top + mark.bottom)/2
    row = [i for i, line in enumerate(page.lines) if line.absorbed_by is None and line.box.top < mid < line.box.bottom]
    if len(row) != 1:
        return
    line = page.lines[row[0]]
    scale = line.box.bottom-line.box.top
    last = line.fragments[-1] if line.fragments else None
    linked_note = (last and last.text.isdecimal() and len(line.fragments)>1
                   and line.fragments[-2].text.endswith((".", "!", "?"))
                   and any(a.box.overlaps(last.box) for a in page.links))
    if (line.box.right < mark.left and (sentence_end(line) or linked_note)
            and not line.mono and .3*scale < mark.bottom-mark.top < .95*scale):
        return row[0]


def accent_index(word, line, bar):
    """Match a single glyph by its centre, including punctuation attached by Poppler."""
    h = line.box.bottom-line.box.top
    if not (word.text and -.12*h <= bar.top-word.box.top <= .30*h):
        return
    width = bar.right-bar.left
    if not .19*h < width < .95*h:
        return
    step = (word.box.right-word.box.left)/len(word.text)
    matches = [i for i, c in enumerate(word.text)
               if c.isalnum() and bar.left <= word.box.left+step*(i+.5) <= bar.right]
    if len(matches) == 1 and .55*step <= width <= 1.65*step:
        i = matches[0]
        if word.text[i].isdigit() or (word.styles and word.styles[i] and word.styles[i].family == "math"):
            return i


def numeric_fraction(line, bar):
    """Only accept one centred horizontal stroke between two attested numbers."""
    center = (bar.left + bar.right) / 2
    indices = [i for i, w in enumerate(line.fragments) if w.box.left < center < w.box.right]
    if not indices or len(indices) > 2 or indices[-1]-indices[0] != len(indices)-1:
        return
    words = line.fragments[indices[0]:indices[-1]+1]
    if any(not w.text.isdecimal() or w.overlines or w.fraction for w in words):
        return
    if len(words) == 1 and words[0].digit_stack:
        top, bottom = words[0].digit_stack
        digits = tuple(words[0].text)
    elif len(words) == 2:
        upper, lower = sorted(words, key=lambda w: w.box.top)
        top, bottom = upper.box, lower.box
        digits = (upper.text, lower.text)
    else:
        return
    if not (top.top < bar.top < bottom.bottom and top.bottom <= bottom.top
            and top.bottom-1 <= bar.top <= bottom.top+1
            and abs(top.bottom-bar.top) < 3 and abs(bottom.top-bar.top) < 3
            and all(abs(b.left+b.right-2*center) <= 2 for b in (top, bottom))
            and abs(max(top.right-top.left, bottom.right-bottom.left)-(bar.right-bar.left)) <= 1):
        return
    box = Rect(min(top.left, bottom.left), top.top, max(top.right, bottom.right), bottom.bottom)
    word = replace(words[0], box=box, fraction=digits, text="".join(w.text for w in words),
                   styles=tuple(s for w in words for s in (w.styles or (None,)*len(w.text))))
    return replace(line, fragments=line.fragments[:indices[0]]+(word,)+line.fragments[indices[-1]+1:])


def apply_strokes(page, report, *, math=True):
    if page.rotation:
        return page
    if not page.strokes and not any(w.digit_stack for l in page.lines for w in l.fragments):
        return page
    lines = list(page.lines)
    for box in page.graphics:
        index = terminal_box(page, box)
        if index is not None and not lines[index].terminal:
            lines[index] = replace(lines[index], terminal=box)
            report.records.append(dict(kind="end_mark", page=page.number, line=index, symbol="□"))
    consumed = decorate(lines, page, report) if math else set()
    for bar in page.strokes:
        if bar in consumed:
            continue
        if bar.bottom-bar.top > .03 or any(b.overlaps(bar) for b in page.graphics):
            continue
        fractions = [(i, f) for i, line in enumerate(lines)
                     if not line.mono and line.box.top < bar.top < line.box.bottom
                     and (f := numeric_fraction(line, bar))]
        if len(fractions) == 1:
            i, lines_i = fractions[0]
            if not math:
                # Never flatten a vertical stack into adjacent decimal digits.
                parts = list(lines_i.fragments)
                index = next(j for j, w in enumerate(parts) if w.fraction)
                fraction = parts[index]
                box = fraction.box
                crop = Rect(min(box.left, bar.left), box.top, max(box.right, bar.right), box.bottom)
                if (not lines[i].box.overlaps(crop) or any(a.box.overlaps(crop) for a in page.links)
                        or any(w.box.overlaps(crop) for j, w in enumerate(parts) if j != index)):
                    lines[i] = replace(lines[i], math_crop=True)
                else:
                    parts[index] = replace(fraction, inline_crop=crop, fraction=None,
                                           crop_alt="/".join(fraction.fraction),
                                           size=.8*(lines_i.box.bottom-lines_i.box.top))
                    lines[i] = replace(lines_i, fragments=tuple(parts),
                                       text=" ".join(w.text for w in parts))
                report.records.append(dict(kind="protected_fraction", page=page.number,
                                           line=i, bounds=vars(crop)))
                continue
            lines[i] = lines_i
            report.records.append(dict(kind="fraction", page=page.number, line=i))
            continue
        hits = []
        uncertain = set()
        for i, line in enumerate(lines):
            if line.mono or not line.box.top-2 <= bar.top <= line.box.bottom:
                continue
            for j, word in enumerate(line.fragments):
                if not word.expression and word.box.left < bar.right and word.box.right > bar.left:
                    k = accent_index(word, line, bar)
                    if k is not None:
                        hits.append((i,j,k))
                    elif (0 < bar.top-word.box.top < .25*(line.box.bottom-line.box.top)
                          and any(s and s.family in ("ams", "math") for s in word.styles)
                          and word.box.left <= (bar.left+bar.right)/2 <= word.box.right):
                        uncertain.add(i)
        if not math or len(hits) != 1:
            for i in uncertain.union(i for i, _, _ in hits):
                lines[i] = replace(lines[i], math_crop=True)
            continue
        i, j, k = hits[0]
        words = list(lines[i].fragments)
        words[j] = replace(words[j], overlines=(*words[j].overlines, k))
        lines[i] = replace(lines[i], fragments=tuple(words))
        report.records.append(dict(kind="overline", page=page.number, line=i, word=j, offset=k))
    # Even without a usable stroke scan, stacked digits cannot safely be
    # rendered as a decimal string. Preserve just their observed geometry.
    for i, line in enumerate(lines):
        for j, word in enumerate(line.fragments):
            if not word.digit_stack or word.fraction or word.inline_crop or line.math_crop:
                continue
            top, bottom = word.digit_stack
            box = Rect(min(top.left, bottom.left), top.top, max(top.right, bottom.right), bottom.bottom)
            if (any(a.box.overlaps(box) for a in page.links)
                    or any(w.box.overlaps(box) for w in line.fragments if w is not word)):
                lines[i] = replace(lines[i], math_crop=True)
            else:
                parts = list(lines[i].fragments)
                parts[j] = replace(word, inline_crop=box, crop_alt="stacked digits: " + ", ".join(word.text))
                lines[i] = replace(lines[i], fragments=tuple(parts))
            report.records.append(dict(kind="protected_stack", page=page.number, line=i, bounds=vars(box)))
    return replace(page, lines=tuple(lines))
