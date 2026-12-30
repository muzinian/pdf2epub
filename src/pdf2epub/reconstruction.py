"""Isolate ink before region fallback, retaining physical line numbers in a derived view."""

from dataclasses import replace
from itertools import chain
import re

from .domain import Rect
from .visual import envelope, height, risk, script, visual_rows


def rebuild(line, words):
    return replace(line, text=" ".join(w.text for w in words), fragments=tuple(words),
                   box=envelope(w.box for w in words))


def within(box, area):
    return (area.left <= box.left and box.right <= area.right
            and area.top <= box.top and box.bottom <= area.bottom)


def overlay(first, second, scale):
    """Only compose a centered tilde printed above the other glyph."""
    upper, base = sorted((first, second), key=lambda w: w.box.top)
    a, b = upper.box, base.box
    if (upper.text != "∼" or not 0 < b.top-a.top < .6*scale
            or abs(a.left+a.right-b.left-b.right) > .35*scale):
        return
    if base.text == "=":
        return "≅"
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
            or not any(re.search(r"[^\W\d_]{2,}", l.text) for l in lines)):
        return
    box = envelope(l.box for l in lines)
    if any(b.overlaps(box) for b in page.graphics):
        return
    scale = max(height(l.box) for l in lines)
    words = sorted(chain.from_iterable(l.fragments for l in lines), key=lambda w: w.box.left)
    reference = replace(lines[0], box=box, fragments=tuple(words))
    resolved, output = [], []
    for word in words:
        if not output:
            output.append(word)
            continue
        prior = output[-1]
        gap = word.box.left - prior.box.right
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
                and word.box.bottom <= prior.box.top + .05*scale):
            output.append(word)
            continue
        if ({script(w, reference) for w in pair} == {"sup", "sub"}
                and not prior.box.overlaps(word.box) and len(output) >= 2
                and abs(bounds.left-output[-2].box.right) < .3*scale):
            output.append(word)
            resolved.append("subsup")
            continue
        value = overlay(*pair, scale)
        crop = None if value else local_crop(page, pair, scale)
        if not value and not crop:
            return
        resolved.append(value or "inline_crop")
        output[-1] = replace(prior, text=value or prior.text+word.text, box=bounds, styles=(),
                             inline_crop=crop, italic=False)
    if resolved:
        return rebuild(reference, output), resolved


def reconstruct_page(page, scale, report):
    if not scale or page.rotation:
        return page
    lines = list(page.lines)
    for ids in visual_rows(page.lines):
        result = reassemble(page, ids)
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
    return replace(page, lines=tuple(lines))


def reconstruct(raw, scale, report):
    return replace(raw, pages=tuple(reconstruct_page(p, scale, report) for p in raw.pages))
