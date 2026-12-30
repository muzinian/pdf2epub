"""Recover stacked and column-aligned formula fragments before layout."""

from dataclasses import replace
from itertools import chain
import re

from .domain import Rect, TextFragment
from .figures import rebuild, within
from .mathematics import fragments
from .visual import envelope, height, risk, script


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


def mapping_row(page, ids, scale):
    """Recover separated mapping columns only with a printed mapping operator."""
    lines = [page.lines[i] for i in ids]
    if (len(lines) < 2 or any(l.mono or l.terminal or l.math_crop or not l.fragments for l in lines)
            or any(re.search(r"[^\W\d_]{3,}", l.text) for l in lines)):
        return
    words = sorted((w for l in lines for w in l.fragments), key=lambda w:w.box.left)
    box = envelope(l.box for l in lines)
    if (any(a.box.overlaps(box) for a in page.links) or any(g.overlaps(box) for g in page.graphics)
            or height(box) > 1.25*scale):
        return
    result = []
    mapped = False
    for w in words:
        if (result and w.text == "·" and result[-1].text.endswith(":")
                and w.box.left >= result[-1].box.left-.1 and w.box.overlaps(result[-1].box)
                and abs(w.box.right-result[-1].box.right) < .1):
            prior = result.pop()
            w = replace(prior, text=prior.text[:-1]+"⁝")
        if result and w.box.left < result[-1].box.right-.1*scale:
            return
        mapped |= w.text in ("⟼", "↦")
        result.append(w)
    if mapped:
        return result
