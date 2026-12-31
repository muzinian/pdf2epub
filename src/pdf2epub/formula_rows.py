"""Recover stacked and column-aligned formula fragments before layout."""

from dataclasses import replace
from itertools import chain
import re

from .domain import Rect, TextFragment, Token
from .figures import rebuild, within
from .mathematics import fragments
from .visual import envelope, height, risk, script, visual_rows


def overlay(first, second, scale):
    """Only compose a centered tilde printed above the other glyph."""
    upper, base = sorted((first, second), key=lambda w: w.box.top)
    a, b = upper.box, base.box
    # Some extractors join the digit after an equality to its glyph.
    if (upper.text == "∼" and base.text in ("=0", "=1") and 0 < b.top-a.top < .6*scale
            and abs(a.left-b.left) < .05*scale and a.right < b.right):
        return "≅" + base.text[1:]
    if (upper.text != "∼" or not 0 < b.top-a.top < .6*scale
            or abs(a.left+a.right-b.left-b.right) > .35*scale):
        return
    if base.text == "=":
        return "≅" + base.text[1:]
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


def detached_indices(page, main, lines, scale):
    """Only attach isolated indices touching math bases, never note links."""
    for line in lines:
        if line is main:
            continue
        if line.mono or len(line.fragments) != 1:
            return False
        index = line.fragments[0]
        position = script(index, main)
        math_index = index.styles and index.styles[0] and index.styles[0].family == "math"
        if (len(index.text) != 1 or not index.text.isalnum()
                or not (position == "sub" or position == "sup" and math_index and index.text.isalpha())
                or any(a.box.overlaps(index.box) for a in page.links)):
            return False
        bases = [w for w in main.fragments if abs(w.box.right-index.box.left) < .08*scale
                 and w.box.top < index.box.bottom and index.box.top < w.box.bottom
                 and not script(w, main)
                 and (w.styles and w.styles[-1] and w.styles[-1].family == "math"
                      or math_index and w.text.lstrip("‘“").isdecimal())]
        if len(bases) != 1:
            return False
    return True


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
        if (word.text in ("̸", "/") and abs(word.box.left-prior.box.left) < .2
                and word.box.top < prior.box.bottom and prior.box.top < word.box.bottom):
            if word.text == "̸":
                value = {"=": "≠", "≡": "≢", "≅": "≇", "∈": "∉"}.get(prior.text)
            elif prior.text == "∈":
                value = "∉"
        if (prior.text == "∈" and word.text == "/" and prior.box.overlaps(word.box)
                and abs(prior.box.left + prior.box.right - word.box.left - word.box.right) < .1*scale
                and word.box.left >= prior.box.left and word.box.right <= prior.box.right):
            value = "∉"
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
        elif detached_indices(page, main, lines, scale):
            resolved.append("index")
    if resolved and (prose or any(v != "inline_crop" for v in resolved)):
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


def vector_base(line, mark, axis, scale):
    """Find the complete base below a horizontal arrow, excluding diagram labels."""
    if line.mono or line.terminal or line.math_crop or line.absorbed_by is not None:
        return
    parts = [w for w in line.fragments if w.box.left < mark.right and mark.left < w.box.right]
    if not parts or len(parts) == len(line.fragments):
        return
    if not all(w.text.isalpha() and w.styles and all(s and s.family == "math" for s in w.styles)
               and not (w.expression or w.inline_crop or w.overlines or w.fraction or w.above)
               for w in parts):
        return
    base = envelope(w.box for w in parts)
    if (max(abs(base.left-mark.left), abs(base.right-mark.right)) > .1*scale
            or not .04*scale < base.top-axis < .45*scale
            or not .4*scale < height(base) < 1.1*scale
            or any(not -.05*scale <= b.box.left-a.box.right <= .18*scale
                   for a,b in zip(parts,parts[1:]))):
        return
    return parts, base


def recover_vectors(page, scale, report):
    """Recover an extension and a head printed over the same math run."""
    if not page.arrows or not any(l.text == "−" for l in page.lines):
        return page
    lines = list(page.lines)
    for ids in visual_rows(lines):
        if len(ids) != 2:
            continue
        left, right = (lines[i] for i in ids)
        if ((left.text, right.text) != ("−", "→") or left.group != right.group
                or any(l.mono or len(l.fragments) != 1 for l in (left, right))):
            continue
        a, b = left.box, right.box
        if not (a.left < b.left < a.right < b.right and abs(a.top-b.top) < .06*scale):
            continue
        mark = envelope((a,b))
        axes = [s.top for s,d in page.arrows if d == "→" and mark.top < s.top < mark.bottom
                and max(abs(s.left-mark.left),abs(s.right-mark.right)) < .1*scale]
        if len(axes) != 1:
            continue
        matches = [(i, hit) for i,l in enumerate(lines) if l.group == left.group
                   and (hit := vector_base(l, mark, axes[0], scale))]
        if len(matches) != 1:
            continue
        owner, (parts, base) = matches[0]
        area = envelope((mark, base))
        if any(g.overlaps(area) for g in page.graphics) or any(a.box.overlaps(area) for a in page.links):
            continue
        line = lines[owner]
        start = line.fragments.index(parts[0])
        if tuple(parts) != line.fragments[start:start+len(parts)]:
            continue
        value = "".join(w.text for w in parts)
        children = tuple(Token(w.text, style=w.styles[0]) for w in parts)
        token = Token(value, accent="⃗", children=children)
        word = TextFragment(value, base, parts[0].order, styles=(None,)*len(value), expression=(token,))
        words = line.fragments[:start] + (word,) + line.fragments[start+len(parts):]
        lines[owner] = replace(line, text=" ".join(w.text for w in words), fragments=words)
        for i in ids:
            lines[i] = replace(lines[i], fragments=(), text="", absorbed_by=owner)
        report.records.append(dict(kind="vector_accent", page=page.number, lines=ids, base=owner))
    return replace(page, lines=tuple(lines))
