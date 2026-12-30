"""Small inline expressions from font-backed tokens. Never infer a new operator."""

from dataclasses import dataclass
from html import escape
from itertools import groupby
import re
from unicodedata import lookup

from .domain import GlyphStyle


def blackboard(letter):
    for prefix in ("DOUBLE-STRUCK CAPITAL ", "MATHEMATICAL DOUBLE-STRUCK CAPITAL "):
        try:
            return lookup(prefix + letter)
        except KeyError:
            continue
    return letter


OPERATORS = "⋄⋆∗∼≡≤≥≠⊂⊃∈∉∩∪→←⇒↔×÷⊥⊤¬∘⊕⊗∧∨∣"
PRIMES = "′″‴"
PARTS = re.compile(r"[^\W\d_]+|\d+|.", re.DOTALL)


@dataclass(frozen=True)
class Token:
    value: str
    gap: str = ""
    style: GlyphStyle | None = None
    script: str = ""
    accent: bool = False

    @property
    def special(self):
        return self.accent or (self.style and self.style.family in ("math", "ams")) \
            or self.value in OPERATORS + PRIMES

    @property
    def eligible(self):
        return (self.special or self.value.isdecimal() or self.value in "()+−-=[]{},<>/."
                or (len(self.value) == 1 and self.value.isupper()))


def glyph(char, style):
    # Only the uppercase alphabet of the AMS blackboard-bold font has this mapping.
    if style and style.family == "ams" and "A" <= char <= "Z":
        return blackboard(char)
    return char


def tokens(words):
    for gap, piece, script in words:
        text = piece.text[:-1] if piece.join_hyphen else piece.text
        if not text:
            continue
        styles = piece.styles or (None,)*len(text)
        def key(i):
            return styles[i], i if i in piece.overlines else None
        for (style, accent), indices in groupby(range(len(text)), key):
            segment = "".join(glyph(text[i], style) for i in indices)
            for value in PARTS.findall(segment):
                yield Token(value, gap, style, script, accent is not None)
                gap = ""


def mathml(items):
    """Return None for an ambiguous or incomplete script attachment."""
    items = list(items)
    nodes = []
    prior_script = False
    for part in items:
        value = part.value
        kind = "mn" if value.isdecimal() else "mi" if value.isalpha() else "mo"
        variant = ""
        if kind == "mi" and part.style:
            if part.style.bold:
                variant = ' mathvariant="bold"'
            elif part.style.family == "serif" and not part.style.italic:
                variant = ' mathvariant="normal"'
        if value in ("⋄", "⋆"):
            variant = ' mathsize="125%"'
        node = f"<{kind}{variant}>{escape(value)}</{kind}>"
        if part.accent:
            node = f'<mover accent="true">{node}<mo>¯</mo></mover>'
        if value in PRIMES:
            node = f'<mo lspace="0" rspace="0">{value}</mo>'
        if part.script:
            if not nodes or prior_script or part.script not in ("sup", "sub"):
                return None
            node = f"<m{part.script}>{nodes.pop()}{node}</m{part.script}>"
        nodes.append(node)
        prior_script = bool(part.script)
    if not nodes:
        return None
    alt = "".join(t.gap + t.value + ("̅" if t.accent else "") for t in items).strip()
    return ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline" '
            f'alttext="{escape(alt)}"><mrow>{"".join(nodes)}</mrow></math>')


def formula(items):
    """Leave prose delimiters outside. A font switch alone cannot make text a formula."""
    start, end = 0, len(items)
    while start < end and items[start].value in ".,)]}":
        start += 1
    while end > start and items[end-1].value in ".,([{":
        end -= 1
    if not any(t.special for t in items[start:end]):
        return
    expr = items[start:end]
    if not (any(t.accent for t in expr) or
            (len(expr) > 1 and any(t.value in OPERATORS + "=+−" or t.script for t in expr))):
        return
    if any(sum(t.value == a for t in expr) != sum(t.value == b for t in expr)
           for a,b in ("()", "[]", "{}")):
        return
    result = mathml(expr)
    if result:
        return start, end, expr[0].gap + result


def plain(items, body):
    def attributes(t):
        s = t.style
        family = s.family if s else ""
        if family == body:
            family = ""
        if t.value in ("⋄", "⋆"):
            family = "operator"
        elif family == "ams" or t.value in OPERATORS + PRIMES:
            family = "math"
        return family, bool(s and s.bold), bool(s and s.italic and t.value not in OPERATORS + PRIMES), t.script, t.accent

    for (family, bold, italic, script, accent), group in groupby(items, attributes):
        first = next(group)
        content = escape(first.value + "".join(t.gap+t.value for t in group))
        if italic:
            content = f"<em>{content}</em>"
        if bold:
            content = f"<strong>{content}</strong>"
        if family in ("math", "operator", "sans", "serif", "mono"):
            content = f'<span class="{family}">{content}</span>'
        if script in ("sup", "sub"):
            content = f"<{script}>{content}</{script}>"
        if accent:
            content = f'<span class="overline">{content}</span>'
        yield first.gap + content


def render_inline(words, body="serif", allow_math=True):
    """Each word supplies its original leading space, fragment and script position."""
    items = list(tokens(words))
    if not allow_math:
        return "".join(plain(items, body))
    result, pending = [], []
    for eligible, group in groupby(items, lambda t: bool(t.eligible)):
        parts = list(group)
        match = formula(parts) if eligible else None
        if not match:
            pending.extend(parts)
            continue
        start, end, markup = match
        result.extend(plain(pending + parts[:start], body))
        result.append(markup)
        pending = parts[end:]
    result.extend(plain(pending, body))
    return "".join(result)
