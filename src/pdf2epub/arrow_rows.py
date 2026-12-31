"""Reconcile single-baseline arrows with separate labels before image grouping."""

from dataclasses import replace
import re

from .domain import Candidate, Claim, Rect, Source, TextFragment, Token
from .ownership import resolve_candidates
from .visual import envelope, height


def centered(label, shaft, size, *, below=False):
    box = label.box
    offset = shaft.top - (box.top+box.bottom)/2
    return (len(label.text) == 1 and label.text.isalpha() and height(box) < .72*size
            and abs(box.left+box.right-shaft.left-shaft.right) < .43*size
            and .16*size < (-offset if below else offset) < .87*size)


def glyph_labels(page, scale, hidden):
    # A label and its arrow are often on different extraction rows.
    for i, line in enumerate(page.lines):
        if i in hidden or line.mono or line.math_crop:
            continue
        for word in line.fragments:
            if word.text not in ("−→", "←−", "→", "←") or word.above:
                continue
            b = word.box
            matches = [(a, d) for a,d in page.arrows if abs(a.left-b.left)+abs(a.right-b.right)
                       < .35*scale and b.top < a.top < b.bottom and d in word.text]
            if len(matches) != 1:
                continue
            shaft, direction = matches[0]
            labels = [(j,l) for j,l in enumerate(page.lines)
                      if j not in hidden and len(l.fragments) == 1 and not l.mono
                      and centered(l.fragments[0], shaft, scale)]
            if len(labels) != 1:
                continue
            j, label = labels[0]
            bounds = envelope((b, label.box))
            if (any(a.box.overlaps(bounds) for a in page.links)
                    or any(g.overlaps(bounds) for g in page.graphics)):
                continue
            if i == j:
                continue
            spans = ((i, line.fragments.index(word), 0, len(word.text)), (j, 0, 0, len(label.text)))
            claim = Claim(page.number, (i, j), spans, arrows=(page.arrows.index(matches[0]),))
            arrow = replace(word, text=direction, styles=(None,), above=label.text)
            yield Candidate("math_diagrams", claim, "arrow_label", (word, arrow),
                            Source(page.number, bounds, (i, j)))


def aligned_shafts(shafts, scale, pair_symbol):
    """Preserve individual axes unless the caller recognizes a pair."""
    result = []
    for box, direction in shafts:
        if not result or result[-1][0].right < box.left:
            result.append((box, direction, False))
            continue
        prior, d, paired = result.pop()
        if paired or pair_symbol is None:
            return []
        symbol = pair_symbol((prior, d), (box, direction), scale)
        if not symbol:
            return []
        y = (box.top+prior.top)/2
        result.append((Rect(min(box.left,prior.left), y, max(box.right,prior.right), y), symbol, True))
    return result


def recovered_chain(page, rect, scale, hidden, pair_symbol):
    """Each arrow or parallel pair needs a node on either side."""
    if not (.42*scale < height(rect) < 1.25*scale and rect.right-rect.left > scale):
        return
    shafts = sorted(((s,d) for s,d in page.arrows if rect.top < s.top < rect.bottom
                     and rect.left <= s.left < s.right <= rect.right), key=lambda a:a[0].left)
    shafts = aligned_shafts(shafts, scale, pair_symbol)
    paired = any(pair for _,_,pair in shafts)
    if not paired and height(rect) >= .95*scale:
        return
    if not shafts or shafts[0][0].left-rect.left > .28*scale or rect.right-shafts[-1][0].right > .28*scale:
        return
    axis = shafts[0][0].top
    if (any(abs(s.top-axis) > .06*scale for s,_,pair in shafts)
            or any(a.right >= b.left for (a,_,_),(b,_,_) in zip(shafts,shafts[1:]))):
        return
    ids, words = [], []
    for i, line in enumerate(page.lines):
        if i in hidden or line.absorbed_by is not None:
            continue
        if not (line.box.top < axis < line.box.bottom or
                any(centered(w,s,scale) or (pair and centered(w,s,scale,below=True))
                    for w in line.fragments for s,_,pair in shafts)):
            continue
        if not line.fragments or line.mono or line.terminal or line.math_crop:
            return
        ids.append(i)
        words.extend(line.fragments)
    if not words or any(a.box.overlaps(rect) for a in page.links):
        return
    # A lone question mark may denote the unknown node between two arrows.
    for (left, d, pair), (right, e, other) in zip(shafts, shafts[1:]):
        if pair or other or (d,e) != ("←","→"):
            continue
        middle = [w for w in words if left.right <= w.box.left and w.box.right <= right.left]
        if len(middle) == 1 and middle[0].text == "?" and not middle[0].expression:
            words[words.index(middle[0])] = replace(middle[0], expression=(Token("?"),))
    for shaft, direction, pair in shafts:
        labels = [w for w in words if w.box.left < shaft.right and shaft.left < w.box.right]
        over = [w for w in labels if centered(w,shaft,scale)]
        under = [w for w in labels if centered(w,shaft,scale,below=True)]
        if pair:
            if len(labels) != 2 or len(over) != 1 or len(under) != 1:
                return
        elif len(labels) != len(over) or len(over) > 1:
            return
        for word in labels:
            if any(a.box.overlaps(word.box) for a in page.links):
                return
            words.remove(word)
        label = over[0].text if over else ""
        if over and not pair:
            # Some extractors put even a single label's index on its own row.
            base = over[0].box
            indices = [(i, l) for i,l in enumerate(page.lines) if i not in hidden and i not in ids
                       and l.absorbed_by is None and shaft.left < l.box.left < shaft.right
                       and base.top < l.box.top and l.box.bottom < axis
                       and l.box.top < base.bottom]
            if indices:
                i, index = indices[0]
                b = index.box
                if (len(indices) != 1 or index.mono or index.terminal or index.math_crop
                        or len(index.fragments) != 1 or not index.text.isdecimal()
                        or any(a.box.overlaps(b) for a in page.links)
                        or abs(b.left-base.right) > .08*scale or height(b) >= .9*height(base)
                        or b.bottom <= base.bottom or b.right > shaft.right
                        or abs(base.left+b.right-shaft.left-shaft.right) > .2*scale):
                    return
                label = (Token(label), Token(index.text, script="sub"))
                ids.append(i)
        sides = [[w for w in words if w.box.top < axis < w.box.bottom and 0 <= distance(w) < .68*scale]
                 for distance in (lambda w: shaft.left-w.box.right, lambda w: w.box.left-shaft.right)]
        if any(not side or not any(w.expression == (Token("?"),)
                                   or len(w.text) <= 3 and any(c.isalnum() for c in w.text)
                                   for w in side) for side in sides):
            return
        box = Rect(shaft.left,axis-.35*scale,shaft.right,axis+.35*scale)
        if under or isinstance(label, tuple):
            token = Token(direction, above=label, below=under[0].text if under else "")
            words.append(TextFragment(direction, box, 0, styles=(None,), expression=(token,)))
        else:
            words.append(TextFragment(direction, box, 0, styles=(None,), above=label))
    words.sort(key=lambda w:w.box.left)
    if any(not -.1*scale <= b.box.left-a.box.right <= 1.6*scale for a,b in zip(words,words[1:])):
        return
    return ids, words


def inline_graphic(page, rect, scale, hidden):
    """Keep multi-path diagrams intact, but separate baseline prose on both sides."""
    if not (.45*scale < height(rect) < 1.45*scale and scale < rect.right-rect.left < 11*scale):
        return
    axis = (rect.top+rect.bottom)/2
    ids, inside, outside = [], [], []
    for i, line in enumerate(page.lines):
        if i in hidden or line.absorbed_by is not None:
            continue
        b = line.box
        if not (b.top < axis < b.bottom or
                rect.left < (b.left+b.right)/2 < rect.right and abs((b.top+b.bottom)/2-axis) < .79*scale):
            continue
        if not line.fragments or line.mono or line.terminal or line.math_crop:
            return
        ids.append(i)
        for word in line.fragments:
            if word.box.left >= rect.left and word.box.right <= rect.right:
                if re.search(r"[^\W\d_]{3,}", word.text):
                    return
                inside.append(word)
            elif word.box.left < rect.right and word.box.right > rect.left:
                return
            else:
                outside.append(word)
    if (not inside or not any(re.search(r"[^\W\d_]{3,}", w.text) for w in outside)
            or not any(w.box.right <= rect.left for w in outside)
            or not any(w.box.left >= rect.right for w in outside)):
        return
    b = envelope([rect, *(w.box for w in inside)])
    crop = Rect(b.left,b.top-.25,b.right,b.bottom+.25)
    if (crop.top < 0 or crop.bottom > page.bounds.bottom or height(crop) > 2*scale
            or any(a.box.overlaps(crop) for a in page.links)
            or any(g != rect and g.overlaps(crop) for g in page.graphics)
            or any(l.box.overlaps(crop) and min(l.box.bottom-crop.top, crop.bottom-l.box.top) > .1*scale
                   for i,l in enumerate(page.lines) if i not in ids)):
        return
    outside.append(TextFragment(" ".join(w.text for w in inside),rect,0,size=scale*.8,inline_crop=crop))
    outside.sort(key=lambda w:w.box.left)
    if any(not -.1*scale <= b.box.left-a.box.right <= 1.6*scale for a,b in zip(outside,outside[1:])):
        return
    return ids, outside


def protrusion(page, rect, scale):
    # A one-pixel residual at a slanted glyph edge after the padded text mask.
    if any(a.box.overlaps(rect) for a in page.links):
        return False
    if any(height(l.box) > 1.3*scale and l.box.left < rect.left < rect.right < l.box.right
           and 0 < rect.bottom-l.box.top < .1*scale and height(rect) < .26*height(l.box)
           and not l.mono and l.fragments and not l.math_crop
           and all(not s or s.family in ("serif","sans") for w in l.fragments for s in w.styles)
           for l in page.lines):
        return True
    if max(height(rect), rect.right-rect.left) > .4*scale:
        return False
    return any(w.box.left < rect.left < w.box.right < rect.right
               and rect.left > w.box.right-.1*scale and w.box.top-.2*scale < rect.top
               and rect.bottom <= w.box.bottom and w.text.isalpha()
               and any(s and s.italic for s in w.styles)
               for l in page.lines if l.box.overlaps(rect) for w in l.fragments)


def recover_arrows(page, scale, hidden, report, pair_symbol, *, recognize=True):
    lines = list(page.lines)
    labels = glyph_labels(page, scale, hidden) if recognize else ()
    protected = set()
    for proposal in resolve_candidates(labels, report, protect=protected):
        i, j = proposal.claim.lines
        base, arrow = proposal.structure
        if lines[j].absorbed_by is not None:
            continue
        words = tuple(arrow if w is base else w for w in lines[i].fragments)
        lines[i] = replace(lines[i], fragments=words, text=" ".join(w.text for w in words))
        lines[j] = replace(lines[j], text="", fragments=(), absorbed_by=i)
        report.records.append(dict(kind="arrow_label", page=page.number, lines=(i,j)))
    for i in protected:
        lines[i] = replace(lines[i], math_crop=True)
    page = replace(page, lines=tuple(lines))
    proposals = []
    removed = set()
    for index, rect in enumerate(page.graphics):
        if protrusion(page, rect, scale):
            removed.add(index)
            report.records.append(dict(kind="glyph_edge", page=page.number, bounds=vars(rect)))
            continue
        result = recovered_chain(page,rect,scale,hidden,pair_symbol) if recognize else None
        kind = "arrow_chain"
        if not result:
            kind = "inline_diagram"
            result = inline_graphic(page,rect,scale,hidden)
        if not result:
            continue
        ids, words = result
        if any(l.absorbed_by in ids for l in lines):
            continue
        axes = tuple(k for k, (shaft, _) in enumerate(page.arrows)
                     if rect.top < shaft.top < rect.bottom and rect.left <= shaft.left < shaft.right <= rect.right)
        claim = Claim(page.number, tuple(ids), graphics=(index,), arrows=axes)
        proposals.append(Candidate("math_diagrams" if kind == "arrow_chain" else "layout",
                                   claim, kind, tuple(words), Source(page.number, rect, tuple(ids))))
    for proposal in resolve_candidates(proposals, report):
        ids, words = proposal.claim.lines, proposal.structure
        rect, kind = proposal.fallback.box, proposal.rule
        main = max(ids, key=lambda i:len(lines[i].text))
        for i in ids:
            if i != main:
                lines[i] = replace(lines[i],text="",fragments=(),absorbed_by=main)
        lines[main] = replace(lines[main],text=" ".join(w.text for w in words),fragments=tuple(words),
                              box=envelope(w.box for w in words))
        removed.update(proposal.claim.graphics)
        report.records.append(dict(kind=kind, page=page.number, lines=ids, bounds=vars(rect),
                                   arrows=proposal.claim.arrows, graphics=proposal.claim.graphics))
    return replace(page, lines=tuple(lines),
                   graphics=tuple(g for i, g in enumerate(page.graphics) if i not in removed))
