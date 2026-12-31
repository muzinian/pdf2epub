"""Resolve decorations and raster fallback at expression boundaries."""

from dataclasses import replace
import re

from .domain import TextFragment, Token
from .mathematics import math_row, tokens
from .visual import envelope, height, script


def decorated(line, bar):
    """Match a rule to complete tokens, processing inner bars first."""
    scale = height(line.box)
    if line.mono or not line.fragments or not scale or not line.box.top-.3*scale <= bar.top <= line.box.bottom:
        return
    words = line.fragments
    indices = [j for j,w in enumerate(words) if bar.left <= (w.box.left+w.box.right)/2 <= bar.right]
    if not indices or indices != list(range(indices[0], indices[-1]+1)):
        return
    i, j = indices[0], indices[-1]+1
    span = words[i:j]
    if any(w.inline_crop or w.fraction or w.digit_stack or
           (w.expression and not (len(w.expression)==1 and w.expression[0].accent=="̅"))
           for w in span):
        return
    first = span[0]
    below = abs(bar.top-first.box.bottom) <= .18*scale
    if not below and not -.35*scale <= bar.top-first.box.top < .20*scale:
        return
    if not any(w.expression or any(s and s.family=="math" for s in w.styles) for w in span):
        return
    if all(w.text.isdecimal() for w in span):
        return
    if below:
        if len(span) != 1 or not re.fullmatch(r"\(?[^\W\d_][.,]?", first.text) or first.expression:
            return
        if abs(first.box.left-bar.left) > (.4 if first.text.startswith("(") else .12)*scale:
            return
        if abs(first.box.right-bar.right) > (.35 if first.text.endswith((".",",")) else .17)*scale:
            return
        parts = tuple(replace(t, accent="̲") if t.value.isalpha() else t
                      for t in tokens([("",first,"")]))
    else:
        if (abs(first.box.left-bar.left) > .12*scale or
                abs(span[-1].box.right-bar.right) > (.32 if span[-1].text.endswith((".",",")) else .14)*scale):
            return
        if len(span)==1 and not (first.expression or first.text.isalpha()):
            return
        inner = tuple(tokens(("",w,script(w,line) if k else "") for k,w in enumerate(span)))
        suffix = ()
        if inner and inner[-1].value in (",",".") and span[-1].box.right > bar.right:
            inner,suffix = inner[:-1],inner[-1:]
        if (not inner or not all(t.eligible for t in inner) or not math_row(inner)
                or not inner[0].value[0].isalpha() and not inner[0].value.isdecimal()):
            return
        parts = (Token("".join(t.value for t in inner), accent="̅", children=inner),*suffix)
    box = envelope(w.box for w in span)
    word = replace(first, text="".join(w.text for w in span), styles=(), box=box, expression=parts)
    return replace(line, fragments=words[:i]+(word,)+words[j:])


def decorate(lines, page, report):
    consumed = set()
    for bar in sorted(page.strokes, key=lambda s: -s.top):
        if (bar.top != bar.bottom or bar.right-bar.left < 2
                or any(g.overlaps(bar) for g in page.graphics)
                or any(a.box.overlaps(bar) for a in page.links)):
            continue
        matches = [(i,new) for i,l in enumerate(lines) if l.box.left < bar.right
                   and l.box.right > bar.left and (new := decorated(l,bar))]
        if len(matches)>1:
            # At a line boundary require one exact start, not just a nearby letter.
            exact = [(i,new) for i,new in matches if any(
                w.expression and abs(w.box.left-bar.left)<.15 for w in new.fragments
                if w not in lines[i].fragments)]
            if len(exact)==1:
                matches = exact
        if len(matches)==1:
            i, line = matches[0]
            lines[i] = line
            consumed.add(bar)
            report.records.append(dict(kind="math_rule", page=page.number, line=i, bounds=vars(bar)))
    return consumed


def math_word(word):
    if word.inline_crop or word.expression or word.above or word.fraction:
        return True
    if re.search(r"[^\W\d_]{3,}", word.text) and not word.text.isupper():
        return False
    return bool(word.text and all(t.eligible for t in tokens([("",word,"")])))


def whole_crops(line, page, report):
    """Absorb adjacent formula fragments into one crop before links are bound."""
    if not any(w.inline_crop for w in line.fragments):
        return line
    words = line.fragments
    out = []
    i = 0
    while i < len(words):
        if not math_word(words[i]):
            out.append(words[i])
            i += 1
            continue
        j = i+1
        while j < len(words) and math_word(words[j]):
            if words[j-1].text.endswith((".", ";")) or words[j].text in (".",",",":",";"):
                break
            j += 1
        span = words[i:j]
        if len(span)>1 and any(w.inline_crop for w in span):
            crop = envelope(w.inline_crop or w.box for w in span)
            if (any(a.box.overlaps(crop) for a in page.links)
                    or any(w.box.overlaps(crop) for w in words[:i]+words[j:])
                    or any(l is not line and l.absorbed_by is None and l.box.overlaps(crop)
                           and any(w.box.overlaps(crop) for w in l.fragments) for l in page.lines)):
                return replace(line, math_crop=True)
            text = " ".join(w.text for w in span)
            out.append(TextFragment(text, crop, span[0].order, size=max(w.size or 0 for w in span),
                                    inline_crop=crop, crop_alt=" ".join(w.crop_alt or w.text for w in span)))
            report.records.append(dict(kind="whole_formula_crop", page=page.number, bounds=vars(crop)))
        else:
            out.extend(span)
        i = j
    return replace(line, fragments=tuple(out))
