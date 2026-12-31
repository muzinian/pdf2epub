"""Small inline expressions from font-backed tokens. Never infer a new operator."""

from dataclasses import replace
from html import escape
from itertools import groupby
import re
from unicodedata import combining, lookup

from .domain import OPERATORS, PRIMES, Token


def blackboard(letter):
    for prefix in ("DOUBLE-STRUCK CAPITAL ", "MATHEMATICAL DOUBLE-STRUCK CAPITAL "):
        try:
            return lookup(prefix + letter)
        except KeyError:
            continue
    return letter


PARTS = re.compile(r"[^\W\d_]+|\d+|.", re.DOTALL)


def glyph(char, style):
    # Only the uppercase alphabet of the AMS blackboard-bold font has this mapping.
    if style and style.family == "ams" and "A" <= char <= "Z":
        return blackboard(char)
    return char


MARKS = {"̂": "ˆ", "̃": "∼", "̅": "¯", "⃗": "→"}
FUNCTIONS = {"cos", "sin", "tan", "log", "exp"}


def measured_gap(previous, piece):
    if not previous:
        return 0
    a, b = previous.box, piece.box
    if a.top >= b.bottom or a.bottom <= b.top:
        return 0
    size = piece.size or previous.size or max(a.bottom - a.top, b.bottom - b.top)
    gap = (b.left - a.right) / size if size else 0
    return gap if .05 <= gap <= .65 else 0


def fragments(words, *, vector_prefix=False):
    previous = None
    for gap, piece, script in words:
        text = piece.text[:-1] if piece.join_hyphen else piece.text
        if not text:
            continue
        distance = measured_gap(previous, piece)
        previous = piece
        if vector_prefix and "⃗" in text and piece.styles:
            # A combining arrow extracted before a single math letter can
            # only bind forward if no preceding base is available.
            text = re.sub(r"(?<!\w)⃗([^\W\d_])(?!\w)",
                          lambda m: m[1]+"⃗" if all(
                              s and s.family == "math" for s in piece.styles[m.start():m.end()]
                          ) else m[0], text)
        if piece.expression:
            # A declared expression already establishes the role of each
            # identifier, including lowercase letters without font evidence.
            for i, token in enumerate(piece.expression):
                yield replace(token, gap=token.gap if i else gap, explicit=True)
            continue
        if piece.above:
            yield Token(text, gap, box=piece.box, above=piece.above)
            continue
        if piece.fraction:
            yield Token("⁄".join(piece.fraction), gap, box=piece.box, fraction=piece.fraction)
            continue
        styles = piece.styles or (None,)*len(text)
        def key(i):
            return styles[i], i if i in piece.overlines else None
        for (style, accent), indices in groupby(range(len(text)), key):
            segment = "".join(glyph(text[i], style) for i in indices)
            for value in PARTS.findall(segment):
                yield Token(value, gap, style, script, accent is not None, piece.box, distance)
                gap, distance = "", 0


def tokens(words):
    pending = None
    for part in fragments(words, vector_prefix=True):
        if pending and pending.value == "̸" and part.value in ("=", "≡", "≅"):
            a, b = pending.box, part.box
            if (a == b or (a and b and abs(a.left-b.left) < .2 and a.top < b.bottom and b.top < a.bottom)):
                pending = replace(part, value={"=": "≠", "≡": "≢", "≅": "≇"}[part.value],
                                  gap=pending.gap, gap_em=pending.gap_em)
                continue
        if pending and len(part.value) == 1:
            a, b = pending.box, part.box
            raised = (part.value == "ˆ" and len(pending.value) == 1 and pending.value.isalpha()
                      and a and b and a.overlaps(b) and b.top < a.top and b.bottom < a.bottom)
            if raised or (combining(part.value) and part.value != "̸" and not part.gap):
                mark = "̂" if raised else part.value
                if len(pending.value) == 1 and mark in MARKS and not pending.accent:
                    pending = replace(pending, accent=mark)
                else:
                    pending = replace(pending, value=pending.value+mark)
                continue
        if pending:
            yield pending
        pending = part
    if pending:
        yield pending


def label_text(label):
    if isinstance(label, str):
        return label
    def describe(t):
        if t.rows:
            return " / ".join(" ".join(label_text(cell) for cell in row) for row in t.rows)
        base = label_text(t.children) if t.children else t.value
        if t.children and t.accent and len(base)>1:
            base = "(" + base + ")"
        if t.children and t.script:
            base = ("_" if t.script=="sub" else "^") + "{" + base + "}"
        return base + mark_text(t)
    return "".join(t.gap + describe(t) for t in label)


def mark_text(part):
    if part.above:
        top = label_text(part.above)
        return f"[{top},{label_text(part.below)}]" if part.below else f"[{top}]"
    if part.below:
        return "[" + label_text(part.below) + "]"
    if not part.accent:
        return ""
    return "̅" if part.accent is True else part.accent


def label_math(label):
    if isinstance(label, str):
        return f"<mi>{escape(label)}</mi>"
    row = math_row(label)
    if not row:
        raise ValueError("Expected a complete arrow label")
    return row


def array_math(rows):
    width = len(rows[0])
    if not width or any(len(row) != width for row in rows):
        raise ValueError("Expected a rectangular formula array")
    result = []
    for row in rows:
        cells = []
        for cell in row:
            value = math_row(cell) if cell else ""
            if value is None:
                raise ValueError("Invalid expression in formula array")
            cells.append(f"<mtd>{value}</mtd>")
        result.append("<mtr>" + "".join(cells) + "</mtr>")
    return '<mtable columnspacing="0.45em" rowspacing="0.2em">' + "".join(result) + "</mtable>"


def atom(part, *, flat=False):
    if part.rows:
        return array_math(part.rows)
    if part.children:
        base = math_row(part.children)
        if not base:
            raise ValueError("Expected an accented expression")
        if not part.accent:
            return base
        mark = "~" if part.accent == "̃" else MARKS.get(mark_text(part), mark_text(part))
        return f'<mover accent="true">{base}<mo stretchy="true">{escape(mark)}</mo></mover>'

    if part.below and not part.above:
        base = atom(replace(part, below=""))
        return (f'<munder accentunder="false">{base}'
                f'{label_math(part.below)}</munder>')
    if part.above:
        label = label_math(part.above)
        if part.below:
            return (f'<munderover accent="false" accentunder="false">'
                    f'<mo stretchy="false">{escape(part.value)}</mo>'
                    f'{label_math(part.below)}{label}</munderover>')
        return f'<mover accent="false"><mo stretchy="false">{escape(part.value)}</mo>{label}</mover>'
    if part.fraction:
        top, bottom = part.fraction
        if isinstance(top, tuple) and isinstance(bottom, tuple):
            return f"<mfrac>{label_math(top)}{label_math(bottom)}</mfrac>"
        return f"<mfrac><mn>{escape(top)}</mn><mn>{escape(bottom)}</mn></mfrac>"
    value = part.value
    kind = "mn" if value.isdecimal() else "mi" if value.isalpha() else "mo"
    variant = ""
    if kind == "mi" and part.style:
        if part.style.bold:
            variant = ' mathvariant="bold"'
        elif part.style.family == "sans":
            variant = ' mathvariant="sans-serif" class="sans"'
        elif len(value) > 1 and part.style.family == "math" and part.style.italic:
            variant = ' mathvariant="italic" class="math-italic"'
        elif value in FUNCTIONS or (part.style.family == "serif" and not part.style.italic):
            variant = ' mathvariant="normal"'
    if part.style and part.style.family == "small-caps":
        variant = ' mathvariant="normal" class="small-caps"'
    if value in ("⋄", "⋆"):
        variant = ' mathsize="125%"'
    if value in PRIMES:
        variant = ' lspace="0" rspace="0"'
    # Stretchy arrows can reserve a full extra line between the shaft and tilde.
    arrow = part.accent == "̃" and value in ("→", "⟶", "⟹")
    # An inline-block can reserve the maximum width of every stretchy
    # delimiter even when the rendered glyphs are much narrower.
    delimiter = flat and value in ("⟨", "⟩", "(", ")", "[", "]", "{", "}")
    fixed = ' stretchy="false"' if arrow or delimiter else ""
    node = f"<{kind}{variant}{fixed}>{escape(value)}</{kind}>"
    if part.accent:
        mark = mark_text(part)
        if mark == "̲":
            return f'<munder accentunder="true">{node}<mo stretchy="true">_</mo></munder>'
        if mark == "̂" and len(value) == 1:
            # Non-stretching spacing circumflex glyphs carry their own ascent.
            return (f'<mover accent="true">{node}'
                    '<mo stretchy="true" style="font-size:65%">^</mo></mover>')
        node = f'<mover accent="true">{node}<mo{fixed}>{escape(MARKS.get(mark, mark))}</mo></mover>'
    return node


def scripts(items, i, base):
    attached = {}
    first = items[i]
    while i < len(items) and items[i].script:
        part = items[i]
        if part.script not in ("sub", "sup") or part.script in attached:
            return None, i
        declared = first.box is None and part.box is None and first.explicit and part.explicit
        if attached and not (declared or stacked(first, part)):
            return None, i
        pieces = [atom(part)]
        i += 1
        while (i < len(items) and items[i].script == part.script
               and adjacent_script(items[i-1], items[i])):
            pieces.append(atom(items[i]))
            i += 1
        attached[part.script] = pieces[0] if len(pieces) == 1 else "<mrow>"+"".join(pieces)+"</mrow>"
    tag = "m" + "".join(k for k in ("sub", "sup") if k in attached)
    return f'<{tag}>{base}{attached.get("sub","")}{attached.get("sup","")}</{tag}>', i


def adjacent_script(left, right):
    a, b = left.box, right.box
    if not a or not b:
        return False
    if a == b:
        return not right.gap
    return (left.value.isalpha() and right.value.isalpha()
            and abs(a.top - b.top) < .12 * (a.bottom - a.top)
            and 0 <= b.left - a.right < .28 * (a.bottom - a.top))


def stacked(first, second):
    a, b = first.box, second.box
    return (a and b and max(a.left, b.left) < min(a.right, b.right)
            and (a.bottom <= b.top or b.bottom <= a.top))


def math_row(items):
    """Use observed gaps for adjacent identifiers. Operators keep native spacing."""
    items = list(items)
    flat = not any(t.accent or t.above or t.fraction or t.children for t in items)
    nodes = []
    i = 0
    while i < len(items):
        part = items[i]
        if part.script:
            if not nodes:
                return None
            node, i = scripts(items, i, nodes.pop())
            if not node:
                return None
        else:
            if (i and part.gap_em and part.value.isalnum()
                    and items[i-1].value.isalnum()):
                nodes.append(f'<mspace width="{part.gap_em:.3f}em"/>')
            node = atom(part, flat=flat)
            i += 1
        nodes.append(node)
    if not nodes:
        return None
    return "<mrow>" + "".join(nodes) + "</mrow>"


def mathml(items):
    items = tuple(items)
    row = math_row(items)
    if not row:
        return None
    alt = label_text(items).strip()
    return ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline" '
            f'alttext="{escape(alt)}">{row}</math>')


def formula(items):
    """Leave prose delimiters outside. A font switch alone cannot make text a formula."""
    start, end = 0, len(items)
    # A separated numeric label belongs to the prose, including section numbers.
    if end >= 3 and items[0].value.isdecimal() and items[1].value == ".":
        after = 3 if items[2].value.isdecimal() and not items[2].gap else 2
        label = after == 2 or (items[0].style and items[0].style.family == "sans")
        if label and after < end and items[after].gap and not items[1].gap:
            start = after
    while start < end and items[start].value in ".,:)]}⟩":
        start += 1
    while end > start and items[end-1].value in ".,:([{⟨":
        end -= 1
    if not any(t.special for t in items[start:end]):
        return
    expr = items[start:end]
    if not (any(t.above or t.below or t.rows or t.children or t.accent or t.fraction for t in expr) or
            (len(expr) > 1 and any(t.value in OPERATORS + "=+−" or t.script for t in expr))):
        return
    if any(sum(t.value == a for t in expr) != sum(t.value == b for t in expr)
           for a,b in ("()", "[]", "{}", "⟨⟩")):
        return
    if math_row(expr) is not None:
        return start, end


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
        return family, bool(s and s.bold), bool(s and s.italic and t.value not in OPERATORS + PRIMES), t.script, t.accent, t.above

    for (family, bold, italic, script, accent, above), group in groupby(items, attributes):
        first = next(group)
        suffix = mark_text(first) if isinstance(accent, str) or above else ""
        content = escape(first.value + suffix + "".join(t.gap+t.value+suffix for t in group))
        if italic:
            content = f"<em>{content}</em>"
        if bold:
            content = f"<strong>{content}</strong>"
        if family in ("math", "operator", "sans", "serif", "mono", "small-caps"):
            content = f'<span class="{family}">{content}</span>'
        if script in ("sup", "sub"):
            content = f"<{script}>{content}</{script}>"
        if accent is True:
            content = f'<span class="overline">{content}</span>'
        yield first.gap + content


def inline_parts(words, allow_math=True):
    """Each word supplies its original leading space, fragment and script position."""
    if not allow_math:
        return ((False, tuple(fragments(words))),)
    items = list(tokens(words))
    result, pending = [], []
    def mathematical(index):
        t = items[index]
        if index and t.gap and t.value in ("A", "I") and items[index-1].value == ".":
            return False
        if index and t.style and t.style.family == "sans" and t.value.isalpha():
            if items[index-1].value in ("→", "⇒", "↣", "↠", "⟶", "⟹") or t.script == "sub":
                return True
        # A lowered word touching a relation belongs to that operator.
        if (index and t.script == "sub" and t.value.isalpha() and not t.gap
                and items[index-1].value in ("=", "≡") and t.box and items[index-1].box
                and abs(t.box.left - items[index-1].box.right) < .2):
            return True
        if t.value in FUNCTIONS:
            return (index + 1 < len(items) and bool(items[index+1].special)
                    and index > 0 and (items[index-1].value in ("=", "+", "−", "(")
                                      or items[index-1].special))
        return bool(t.eligible)
    # A declared array owns all its cells. Never append adjacent prose to it.
    for eligible, group in groupby(range(len(items)), lambda i: i+2 if items[i].rows else mathematical(i)):
        parts = [items[i] for i in group]
        match = formula(parts) if eligible else None
        if not match:
            pending.extend(parts)
            continue
        start, end = match
        if pending or start:
            result.append((False, tuple(pending + parts[:start])))
        result.append((True, tuple(parts[start:end])))
        pending = parts[end:]
    if pending:
        result.append((False, tuple(pending)))
    return tuple(result)


def serialize_parts(parts, body):
    result = []
    for mathematical, items in parts:
        if mathematical:
            markup = mathml(items)
            if not markup:
                raise ValueError("Invalid approved expression")
            result.append(items[0].gap + markup)
        else:
            result.extend(plain(items, body))
    return "".join(result)


def render_inline(words, body="serif", allow_math=True):
    return serialize_parts(inline_parts(words, allow_math), body)
