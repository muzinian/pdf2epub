"""Optional one-dimensional arrow evidence. No page edits during matching."""

from dataclasses import replace

from .domain import Candidate, Claim, Rect, Source, TextFragment, Token
from .visual import envelope, height


def indexed(page, shaft, direction, scale):
    if not .7*scale < shaft.right-shaft.left < 2*scale:
        return
    for j, label in enumerate(page.lines):
        b = label.box
        if (len(label.fragments) != 1 or len(label.text) != 1 or not label.text.isalpha()
                or label.mono or label.math_crop or label.terminal
                or not .3*scale < height(b) < .7*scale
                or not shaft.left-.15*scale < b.left < b.right < shaft.right
                or not 0 < shaft.top-b.bottom < .3*scale):
            continue
        for i, line in enumerate(page.lines):
            if (line.mono or line.math_crop or not line.box.top < shaft.top < line.box.bottom
                    or not line.box.left < shaft.left < shaft.right < line.box.right):
                continue
            hits = [w for w in line.fragments if w.box.left < shaft.right and shaft.left < w.box.right]
            if len(hits) != 1:
                continue
            index = hits[0]
            p = index.box
            if (index.expression or index.inline_crop or not index.text.isdecimal()
                    or not 0 <= shaft.top-p.bottom < .25*scale or not 0 < p.top-b.top < .4*scale
                    or abs(p.left-b.right) > .12*scale or height(p) >= height(b)):
                continue
            box = Rect(shaft.left, shaft.top-.35*scale, shaft.right, shaft.top+.35*scale)
            top = (Token(label.text), Token(index.text, script="sub"))
            word = TextFragment(direction, box, index.order, styles=(None,),
                                expression=(Token(direction, above=top),))
            yield i, j, index, word, "indexed_arrow"


def primed(page, shaft, direction, scale):
    for j, label in enumerate(page.lines):
        if label.mono or label.math_crop or label.terminal or len(label.fragments) != 2:
            continue
        name, prime = label.fragments
        a, b = name.box, prime.box
        if (len(name.text) != 1 or not name.text.isalpha() or prime.text not in ("′", "′′")
                or not 0 <= b.left-a.right < .15*scale or not b.top < a.top < b.bottom < a.bottom
                or height(a) >= .7*scale or not shaft.left <= a.left < b.right <= shaft.right
                or abs(a.left+b.right-shaft.left-shaft.right) >= .4*scale
                or not 0 < shaft.top-a.bottom < .3*scale):
            continue
        for i, line in enumerate(page.lines):
            if line.mono or line.math_crop:
                continue
            for w in line.fragments:
                if (direction not in w.text or w.text not in ("−→","←−","→","←")
                        or w.above or w.expression or w.inline_crop
                        or not w.box.top < shaft.top < w.box.bottom
                        or abs(w.box.left-shaft.left)+abs(w.box.right-shaft.right) >= .35*scale):
                    continue
                top = (Token(name.text), Token(prime.text, script="sup"))
                word = replace(w, text=direction, styles=(None,), expression=(Token(direction, above=top),))
                yield i, j, w, word, "primed_arrow"


def candidates(page, scale):
    for axis, (shaft, direction) in enumerate(page.arrows):
        if direction not in ("←", "→") or any(g.overlaps(shaft) for g in page.graphics):
            continue
        for rule in (indexed, primed):
            for i, j, base, arrow, name in rule(page, shaft, direction, scale):
                area = envelope((page.lines[j].box, base.box, arrow.box))
                if (i == j or any(a.box.overlaps(area) for a in page.links)
                        or any(g.overlaps(area) for g in page.graphics)
                        or any(w.box.overlaps(area)
                               and min(w.box.bottom, area.bottom) - max(w.box.top, area.top)
                               > .1 * min(height(area), height(w.box))
                               for k, line in enumerate(page.lines)
                               if k != j for w in line.fragments if w is not base)):
                    continue
                spans = tuple((k, n, 0, len(w.text)) for k in (i, j)
                              for n, w in enumerate(page.lines[k].fragments) if k == j or w is base)
                claim = Claim(page.number, (i, j), spans, arrows=(axis,))
                yield Candidate("math_diagrams", claim, name, (base, arrow), Source(page.number, area, (i,j)))
