"""Identify print-only furniture, paragraph indents and linked footnotes in PDF points."""

from collections import defaultdict
from dataclasses import asdict, replace
import re

from .visual import contains_center, envelope, height, printed_label, script, spaces, visual_rows


def rule(box, page, scale, *, above_note=False):
    width = box.right - box.left
    return (0 < height(box) <= 0.6 * scale and width >= 12 * height(box)
            and not any(a.box.overlaps(box) and
                        (not above_note or a.box.top < box.bottom - .25 * height(box))
                        for a in page.links))


def header_candidate(page, body):
    if not body or page.rotation or len(page.lines) < 2:
        return
    rows = visual_rows(page.lines)
    if len(rows[0]) != 1 or len(rows) < 2:
        return
    i, = rows[0]
    line = page.lines[i]
    box = line.box
    if (box.bottom > 0.12 * page.bounds.bottom or height(box) >= 0.95 * body
            or line.mono or any(a.box.overlaps(box) for a in page.links)):
        return
    for bar in page.graphics:
        if (rule(bar, page, height(box)) and bar.right - bar.left > 0.5 * page.bounds.right
                and bar.left <= box.left and box.right <= bar.right
                and -0.2 * body <= bar.top - box.bottom <= 0.6 * body
                and all(page.lines[j].box.top > bar.bottom for j in rows[1])):
            return i, bar


def running_heads(pages, body):
    # Alternating left and right titles can share the same rule and baseline.
    groups = defaultdict(list)
    for page in pages:
        candidate = header_candidate(page, body)
        if candidate:
            i, bar = candidate
            key = (round(page.bounds.right), round(bar.top), round(bar.right - bar.left),
                   round(page.lines[i].box.bottom))
            groups[key].append((page.number, candidate))
    heads = dict(item for group in groups.values() if len(group) >= 3 for item in group)
    # A tall glyph can interrupt a recurring rule in the graphics mask.
    templates = defaultdict(set)
    for page in pages:
        if page.number in heads:
            templates[page.bounds].add(heads[page.number][1])
    for page in pages:
        if page.number in heads or page.rotation or len(page.lines) < 2:
            continue
        rows = visual_rows(page.lines)
        if len(rows) < 2 or len(rows[0]) != 1:
            continue
        i, = rows[0]
        line = page.lines[i]
        box = line.box
        if line.mono or height(box) > 1.1*body or any(a.box.overlaps(box) for a in page.links):
            continue
        for bar in page.graphics:
            if (not rule(bar, page, body) or not 0 <= box.bottom-bar.top <= .25*body
                    or any(page.lines[j].box.top <= bar.bottom for j in rows[1])):
                continue
            if any(t.left == bar.left and t.top == bar.top and t.bottom == bar.bottom
                   and t.left <= box.left < box.right <= t.right
                   and (bar == t or abs(bar.right-box.left) < .1*body) for t in templates[page.bounds]):
                heads[page.number] = (i, bar)
                break
    return heads


def remove_margins(page, head, body, report, separators=()):
    if separators:
        for bar in sorted(separators, key=lambda b: b.top):
            report.records.append(dict(kind="note_rule", page=page.number, rule=asdict(bar)))
        page = replace(page, graphics=tuple(b for b in page.graphics if b not in separators))
    omitted = []
    if head:
        index, bar = head
        title = page.lines[index].box
        page = replace(page, graphics=tuple(b for b in page.graphics if b != bar and not (
            b.overlaps(title) and b.bottom < bar.top and height(b) < body/2
            and b.right-b.left < body/2 and not any(a.box.overlaps(b) for a in page.links))))
        omitted.append(index)
        report.records.append(dict(kind="running_head", page=page.number, line=index, rule=asdict(bar)))
    if page.rotation or len(page.lines) <= len(omitted) + 1:
        return page, tuple(omitted)
    last = visual_rows(page.lines)[-1]
    if len(last) == 1:
        i, = last
        line = page.lines[i]
        box = line.box
        if (line.text.strip() == page.label and printed_label(page.label)
                and box.top >= 0.90 * page.bounds.bottom and height(box) < body
                and not any(a.box.overlaps(box) for a in page.links)
                and not any(b.overlaps(box) for b in page.graphics)):
            omitted.append(i)
            report.records.append(dict(kind="printed_footer", page=page.number, line=i))
    return page, tuple(omitted)


def note_number(line):
    if len(line.fragments) >= 2:
        marker = line.fragments[0]
        if marker.text.isdecimal() and script(marker, line) == "sup":
            return marker.text


def note_link(page, line):
    """A raised number alone is not proof of a note, especially in mathematics."""
    marker = note_number(line)
    if not marker or line.box.top < 0.5 * page.bounds.bottom:
        return
    size = height(line.box)
    matches = []
    for link in page.links:
        if link.target != f"#p{page.number}" or not link.position:
            continue
        x, y = link.position
        if not (line.box.left-size <= x <= line.box.right and abs(y-line.box.top) < size * 0.6):
            continue
        for prior in page.lines:
            if prior.box.bottom > line.box.top or not link.box.overlaps(prior.box):
                continue
            if any(f.text == marker and script(f, prior) == "sup" and contains_center(link.box, f.box)
                   for f in prior.fragments):
                matches.append(link)
    if len(matches) == 1:
        return matches[0]


def note_rules(pages, body):
    """Learn common separators from linked notes before merging nearby graphics."""
    matches = defaultdict(set)
    candidates = []
    for page in pages:
        if page.rotation:
            continue
        for bar in page.graphics:
            if not (bar.top > .5*page.bounds.bottom and rule(bar, page, body, above_note=True)
                    and bar.right-bar.left < .65*page.bounds.right
                    and not any(b != bar and b.overlaps(bar) for b in page.graphics)):
                continue
            key = (page.bounds, bar.left, bar.right, round(height(bar), 2))
            for line in page.lines:
                if (0 <= line.box.top-bar.bottom < .5*body and not line.mono
                        and .55*body < height(line.box) < .94*body
                        and bar.left <= line.box.left < bar.left+1.5*body):
                    if note_link(page, line):
                        matches[key].add(page.number)
                    candidates.append((page.number, bar, key))
                    break
    result = defaultdict(set)
    for number, bar, key in candidates:
        if len(matches[key]) >= 3:
            result[number].add(bar)
    return result


def note_continuation(page, note, line):
    last = page.lines[note.source.lines[-1]]
    size = height(last.box)
    # A raised label can indent just the first line of a footnote.
    inset = 1.5 if note_number(last) else 1
    # A local formula crop can extend above the baseline of the note text.
    limit = 1.25 if any(w.inline_crop for w in line.fragments) else 1.1
    return (not note_number(line) and not last.text.endswith((".", "!", "?"))
            and .8 * size <= height(line.box) <= limit * size
            and -.25 * size <= line.box.top - last.box.bottom <= .35 * size
            and -size < last.box.left - line.box.left < inset * size
            and last.box.right - last.box.left > page.bounds.right * .55)


def mark_notes(page, blocks, report):
    result = []
    for block in blocks:
        if block.kind == "paragraph":
            line = page.lines[block.source.lines[0]]
            link = note_link(page, line)
            if link:
                block.kind = "footnote"
                report.records.append(dict(kind="footnote", page=page.number,
                                           line=block.source.lines[0], position=link.position))
                if result and result[-1].kind == "image" and not result[-1].source.lines:
                    bar = result[-1].source.box
                    size = height(line.box)
                    if (rule(bar, page, size, above_note=True) and bar.left <= line.box.left <= bar.right
                            and 0 <= line.box.top - bar.bottom < size):
                        result.pop()
                        report.records.append(dict(kind="note_rule", page=page.number, rule=asdict(bar)))
            elif result and result[-1].kind == "footnote" and note_continuation(page, result[-1], line):
                note = result[-1]
                note.text += spaces(note.text, block.text) + block.text
                note.source = replace(note.source, lines=note.source.lines + block.source.lines,
                                      box=envelope((note.source.box, block.source.box)))
                continue
        result.append(block)
    return result


def margin(page, body):
    # Use the main text column, not short labels or lines in narrow lists.
    lines = [l for l in page.lines if abs(height(l.box) - body) <= 1
             and l.box.right - l.box.left > page.bounds.right * 0.55]
    if len(lines) >= 3:
        inset = len(lines) // 10
        return sorted(l.box.left for l in lines)[inset], sorted(l.box.right for l in lines)[-1-inset]


def starts_indented(line, edges):
    if not edges:
        return False
    size = height(line.box)
    return (0.55 * size <= line.box.left - edges[0] < 1.5 * size
            and abs(line.box.right - edges[1]) < size)


def paragraph_role(page, block, edges, starts):
    line = page.lines[block.source.lines[0]]
    size = height(line.box)
    if block.source.lines[0] in starts:
        if len(block.source.lines) > 1:
            following = page.lines[block.source.lines[1]]
            if following.box.left - line.box.left >= 0.7 * size:
                return "hanging"
        return "item"
    if not edges:
        return ""
    left, right = edges
    if (len(block.source.lines) > 1 and block.source.box.left > left + size
            and block.source.box.right < right - size):
        return "inset"
    return "indent" if starts_indented(line, edges) else ""


def epigraph_lines(page, edges):
    """A right-aligned run of italic lines followed by a short attribution."""
    if not edges:
        return {}
    groups = defaultdict(list)
    for i, line in enumerate(page.lines):
        groups[line.group].append(i)
    roles = {}
    for ids in groups.values():
        if len(ids) < 3:
            continue
        last = page.lines[ids[-1]]
        scale = height(last.box)
        if not re.fullmatch(r"\(.+\)", last.text) or last.box.left < edges[0] + scale:
            continue
        if any(abs(page.lines[i].box.right - last.box.right) > 0.4 * scale for i in ids):
            continue
        pieces = [f for i in ids[:-1] for f in page.lines[i].fragments]
        if pieces and sum(f.italic for f in pieces) >= 0.8 * len(pieces):
            roles.update((i, "epigraph") for i in ids[:-1])
            roles[ids[-1]] = "attribution"
    return roles


ROMAN = [tens+ones for tens in ("", "x", "xx", "xxx", "xl", "l", "lx", "lxx", "lxxx", "xc")
         for ones in ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix")]


def consecutive(x, y):
    return (
        (x.lower() in ROMAN and y.lower() in ROMAN and ROMAN.index(y.lower()) == ROMAN.index(x.lower())+1)
        or (len(x) == len(y) == 1 and ord(y) == ord(x)+1)
        or (x.isdecimal() and y.isdecimal() and max(len(x), len(y)) < 8 and int(y) == int(x)+1)
    )


def join_page_lists(left, previous, right, following):
    """Recover a stranded marker only across adjacent body paragraphs."""
    a = next((b for b in reversed(previous) if b.kind != "footnote"), None)
    b = next((b for b in following if b.kind != "footnote"), None)
    if (not a or not b or right.number != left.number + 1
            or not any(k.role in ("item", "hanging") for k in (a, b))):
        return
    markers, columns, heights = [], [], []
    for sheet, block in ((left, a), (right, b)):
        if (block.kind != "paragraph" or not block.source.lines
                or block.role not in ("", "indent", "item", "hanging")):
            return
        line = sheet.lines[block.source.lines[0]]
        marker = re.match(r"^\(([a-zA-Z]|\d+|[ivxlcdmIVXLCDM]+)\)\s+", line.text)
        if (not marker or len(line.fragments) < 2
                or line.fragments[0].text != marker[0].strip()):
            return
        heights.append(height(line.box))
        markers.append(marker[1])
        columns.append(line.fragments[1].box.left)
    if consecutive(*markers) and abs(columns[0]-columns[1]) < .35*min(heights):
        for block in (a, b):
            if block.role in ("", "indent"):
                block.role = "item"


def list_starts(page):
    """An actual series of line-initial markers supports a list. References stay inline."""
    starts = set()
    candidates = []
    for i, line in enumerate(page.lines):
        match = re.match(r"^\(([a-zA-Z]|\d+|[ivxlcdmIVXLCDM]+)\)\s+\S", line.text)
        if not match:
            continue
        value = match[1]
        if re.search(r"\s\((?:[a-zA-Z]|\d+|[ivxlcdmIVXLCDM]+)\)\s", line.text[match.end():]):
            continue
        prior = page.lines[i-1] if i else None
        if prior and prior.group == line.group and re.search(
                r"\b(and|or|see|by|from|in|of|to|as|parts?|cases?|steps?|conditions?|clauses?|items?|equations?|statements?)\s*$",
                prior.text, re.I):
            # A conjunction may end the preceding item. Require both a
            # matching text column and an actual return to the marker column.
            if (not re.search(r"\b(and|or)\s*$", prior.text, re.I)
                    or not candidates or not consecutive(candidates[-1][1], value)):
                continue
            previous = page.lines[candidates[-1][0]]
            if (len(previous.fragments) < 2 or len(line.fragments) < 2
                    or prior.box.left-line.box.left < .7*height(line.box)
                    or abs(previous.fragments[1].box.left-line.fragments[1].box.left) > .35*height(line.box)):
                continue
        candidates.append((i, value))
        if (len(value) == 1 and value.lower() not in ROMAN) or value.isdecimal():
            if (not prior or prior.group != line.group or prior.text.endswith((".", ";", ":"))
                    or (i+1 < len(page.lines) and page.lines[i+1].box.left-line.box.left >= .7*height(line.box))):
                starts.add(i)
    for (a, x), (b, y) in zip(candidates, candidates[1:]):
        first, second = page.lines[a], page.lines[b]
        if not consecutive(x, y) or b-a > 12 or abs(first.box.left-second.box.left) >= height(first.box):
            continue
        prior = page.lines[b-1]
        hanging = a+1 < b and page.lines[a+1].box.left-first.box.left >= .7*height(first.box)
        if first.group != second.group or prior.text.endswith((";", ".", ",", ":")) or hanging:
            starts.update((a, b))
    return starts
