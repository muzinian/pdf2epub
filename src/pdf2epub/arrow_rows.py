"""Reconcile single-baseline arrows with separate labels before image grouping."""

from dataclasses import replace
import re

from .domain import Rect, TextFragment, Token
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
            yield i, j, word, replace(word, text=direction, styles=(None,), above=label.text)


PARALLEL = {"→": "⇉", "←": "⇇"}


def aligned_shafts(shafts, scale):
    """A parallel pair has two distinct axes but the same start, end and direction."""
    result = []
    for box, direction in shafts:
        if not result or result[-1][0].right < box.left:
            result.append((box, direction))
            continue
        prior, d = result.pop()
        if (d != direction or d not in PARALLEL
                or max(abs(prior.left-box.left), abs(prior.right-box.right)) > .08*scale
                or not .22*scale < abs(prior.top-box.top) < .6*scale):
            return []
        y = (box.top+prior.top)/2
        result.append((Rect(min(box.left,prior.left), y, max(box.right,prior.right), y), PARALLEL[d]))
    return result


def recovered_chain(page, rect, scale, hidden):
    """Each arrow or parallel pair needs a node on either side."""
    if not (.42*scale < height(rect) < 1.25*scale and rect.right-rect.left > scale):
        return
    shafts = sorted(((s,d) for s,d in page.arrows if rect.top < s.top < rect.bottom
                     and rect.left <= s.left < s.right <= rect.right), key=lambda a:a[0].left)
    shafts = aligned_shafts(shafts, scale)
    paired = any(d in PARALLEL.values() for _,d in shafts)
    if not paired and height(rect) >= .95*scale:
        return
    if not shafts or shafts[0][0].left-rect.left > .28*scale or rect.right-shafts[-1][0].right > .28*scale:
        return
    axis = shafts[0][0].top
    if (any(abs(s.top-axis) > .06*scale for s,d in shafts)
            or any(a.right >= b.left for (a,_),(b,_) in zip(shafts,shafts[1:]))):
        return
    ids, words = [], []
    for i, line in enumerate(page.lines):
        if i in hidden or line.absorbed_by is not None:
            continue
        if not (line.box.top < axis < line.box.bottom or
                any(centered(w,s,scale) or (d in PARALLEL.values() and centered(w,s,scale,below=True))
                    for w in line.fragments for s,d in shafts)):
            continue
        if not line.fragments or line.mono or line.terminal or line.math_crop:
            return
        ids.append(i)
        words.extend(line.fragments)
    if not words or any(a.box.overlaps(rect) for a in page.links):
        return
    for shaft, direction in shafts:
        labels = [w for w in words if w.box.left < shaft.right and shaft.left < w.box.right]
        over = [w for w in labels if centered(w,shaft,scale)]
        under = [w for w in labels if centered(w,shaft,scale,below=True)]
        if direction in PARALLEL.values():
            if len(labels) != 2 or len(over) != 1 or len(under) != 1:
                return
        elif len(labels) != len(over) or len(over) > 1:
            return
        for word in labels:
            if any(a.box.overlaps(word.box) for a in page.links):
                return
            words.remove(word)
        label = over[0].text if over else ""
        sides = [[w for w in words if w.box.top < axis < w.box.bottom and 0 <= distance(w) < .68*scale]
                 for distance in (lambda w: shaft.left-w.box.right, lambda w: w.box.left-shaft.right)]
        if any(not side or not any(len(w.text) <= 3 and any(c.isalnum() for c in w.text)
                                   for w in side) for side in sides):
            return
        box = Rect(shaft.left,axis-.35*scale,shaft.right,axis+.35*scale)
        if under:
            token = Token(direction, above=label, below=under[0].text)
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


def indexed_labels(page, lines, scale, hidden, report):
    """A small label index may mask a shaft inside a full-width text box."""
    for shaft, direction in page.arrows:
        if (any(b.overlaps(shaft) for b in page.graphics)
                or not .7*scale < shaft.right-shaft.left < 2*scale):
            continue
        labels = [(i,l) for i,l in enumerate(lines) if i not in hidden and len(l.fragments)==1
                  and not l.mono and l.text.isalpha() and len(l.text)==1
                  and .3*scale < height(l.box) < .7*scale
                  and shaft.left-.15*scale < l.box.left < l.box.right < shaft.right
                  and 0 < shaft.top-l.box.bottom < .3*scale]
        if len(labels) != 1:
            continue
        j, label = labels[0]
        for i,line in enumerate(lines):
            if (i in hidden or line.mono or line.math_crop or not line.fragments
                    or not line.box.top < shaft.top < line.box.bottom
                    or not line.box.left < shaft.left < shaft.right < line.box.right):
                continue
            inside = [w for w in line.fragments if shaft.left < w.box.right and w.box.left < shaft.right]
            if len(inside) != 1:
                continue
            index = inside[0]
            if (not index.text.isdecimal() or not 0 <= shaft.top-index.box.bottom < .25*scale
                    or not 0 < index.box.top-label.box.top < .4*scale
                    or abs(index.box.left-label.box.right) > .12*scale
                    or height(index.box) >= height(label.box)):
                continue
            box = Rect(shaft.left,shaft.top-.35*scale,shaft.right,shaft.top+.35*scale)
            area = envelope((box,index.box,label.box))
            if any(a.box.overlaps(area) for a in page.links):
                continue
            arrow = TextFragment(direction,box,index.order,styles=(None,),above=label.text+index.text)
            parts = tuple(arrow if w is index else w for w in line.fragments)
            lines[i] = replace(line,fragments=parts,text=" ".join(w.text for w in parts))
            lines[j] = replace(label,fragments=(),text="",absorbed_by=i)
            report.records.append(dict(kind="indexed_arrow", page=page.number, lines=(i,j)))
            break


def recover_arrows(page, scale, hidden, report):
    lines = list(page.lines)
    for i,j,base,arrow in glyph_labels(page,scale,hidden):
        if lines[j].absorbed_by is not None:
            continue
        words = tuple(arrow if w is base else w for w in lines[i].fragments)
        lines[i] = replace(lines[i], fragments=words, text=" ".join(w.text for w in words))
        lines[j] = replace(lines[j], text="", fragments=(), absorbed_by=i)
        report.records.append(dict(kind="arrow_label", page=page.number, lines=(i,j)))
    indexed_labels(page, lines, scale, hidden, report)
    page = replace(page, lines=tuple(lines))
    for rect in page.graphics:
        if protrusion(page, rect, scale):
            page = replace(page, graphics=tuple(b for b in page.graphics if b != rect))
            report.records.append(dict(kind="glyph_edge", page=page.number, bounds=vars(rect)))
            continue
        result = recovered_chain(page,rect,scale,hidden)
        kind = "arrow_chain"
        if not result:
            kind = "inline_diagram"
            result = inline_graphic(page,rect,scale,hidden)
        if not result:
            continue
        ids, words = result
        main = max(ids,key=lambda i:len(lines[i].text))
        if any(l.absorbed_by in ids for l in lines):
            continue
        for i in ids:
            if i != main:
                lines[i] = replace(lines[i],text="",fragments=(),absorbed_by=main)
        lines[main] = replace(lines[main],text=" ".join(w.text for w in words),fragments=tuple(words),
                              box=envelope(w.box for w in words))
        page = replace(page, lines=tuple(lines), graphics=tuple(b for b in page.graphics if b != rect))
        report.records.append(dict(kind=kind, page=page.number, lines=ids, bounds=vars(rect)))
    return page
