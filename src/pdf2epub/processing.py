"""Book-independent analysis and reading order recovery."""

import re
from collections import Counter, defaultdict
from dataclasses import asdict

from .domain import Block, Document, Source
from .print_layout import (epigraph_lines, join_page_lists, list_starts, margin, mark_notes, note_number, note_rules, paragraph_role,
                           remove_margins, running_heads, starts_indented)
from .structured import recover_structure
from .visual import contains_center, envelope, height, protect_ink, regions, spaces, title_key


def analyze(raw):
    sizes = Counter(round(line.box.bottom - line.box.top) for p in raw.pages for line in p.lines)
    body = sizes.most_common(1)[0][0] if sizes else 0
    small = [
        h for h, n in sizes.items() if 5 <= h < body and n >= max(2, sum(sizes.values()) * 0.02)
    ]
    margins = Counter(
        round(line.box.left)
        for page in raw.pages
        for line in page.lines
        if round(line.box.bottom - line.box.top) == body
    )
    repeated = Counter(
        text
        for page in raw.pages
        for text in {
            re.sub(r"\d+", "#", line.text)
            for line in page.lines
            if line.box.bottom < page.bounds.bottom * 0.1 or line.box.top > page.bounds.bottom * 0.9
        }
    )
    tiny_regions = sum(
        min(r.right - r.left, r.bottom - r.top) < 24 for p in raw.pages for r in p.graphics
    )
    fine = (small and min(small) < 8) or (0 < body < 8)
    dpi = 288 if fine or tiny_regions >= max(2, len(raw.pages) * 0.2) else 216
    return dict(
        title=raw.title,
        author=raw.author,
        page_count=len(raw.pages),
        outline=raw.outline,
        line_heights_pt=dict(sizes),
        body_height_pt=body,
        recommended_output_dpi=dpi,
        body_left_pt=margins.most_common(1)[0][0] if margins else None,
        repeated_margin_text=[t for t, n in repeated.items() if n >= max(3, len(raw.pages) * 0.5)],
        reason="Frequent small text"
        if fine
        else ("Small graphic regions" if dpi == 288 else "Default for diagrams and labels"),
        uncertainty="Line height approximates type size. Embedded bitmap detail is unknown.",
        pages=[
            dict(
                number=p.number,
                label=p.label,
                width=p.bounds.right,
                height=p.bounds.bottom,
                rotation=p.rotation,
                lines=len(p.lines),
                links=len(p.links),
                regions=[asdict(b) for b in p.graphics],
            )
            for p in raw.pages
        ],
    )


def layout(page, report, titles=(), outline=(), omitted=(), grids=()):
    if page.white and not (page.lines or page.interactive or page.links or page.graphics):
        report.records.append(dict(kind="blank_page", page=page.number, label=page.label, proof="white"))
        return []
    if page.rotation or not page.lines:
        reason = "Rotated page" if page.rotation else "No extractable text"
        report.warn(page.number, reason, code="layout.page_image", action="page_image", degraded=True)
        return [Block("image", Source(page.number, page.bounds, tuple(range(len(page.lines)))))]
    blocks = regions(page, titles, outline, omitted, grids)
    for block in blocks:
        if block.kind == "image" and block.role not in ("code", "columns"):
            report.warn(page.number, "Preserved region", code="layout." + block.role,
                        bounds=asdict(block.source.box), action="crop", degraded=block.role != "graphic")
    return blocks


def record_label(text):
    """Recognize parallel identifier rows or dated entries with a shared field name."""
    identifier = re.match(r"^([A-Z]{2,})(?:-\d+)?[: ]+\d", text)
    if identifier:
        return identifier[1]
    dated = re.match(r"^\w+\s+([^\W\d_]+)[,:]\s+.*\b\d{4}$", text)
    return dated[1].casefold() if dated else None


def link_edges(line, links):
    """Use word centers so annotation padding cannot claim the next line."""
    left = line.fragments[0].box if line.fragments else line.box
    right = line.fragments[-1].box if line.fragments else line.box
    return tuple({a for a in links if contains_center(a.box, box)} for box in (left, right))


def index_entry(line, end_links):
    return re.search(r"\d+$", line.text) and any(a.target.startswith("#p") for a in end_links)


def separate_links(page, last, first):
    if not page.links:
        return False
    start, end = link_edges(last, page.links)
    following, final = link_edges(first, page.links)
    if index_entry(last, end) and index_entry(first, final):
        return True
    targets = {(a.target, a.position) for a in end | following}
    if end and following and len(targets) == 1:
        return False
    return bool(start & end or following & final)


def continuous(page, previous, block, edges=None, starts=()):
    if previous.kind != "paragraph" or block.kind != "paragraph":
        return False
    i, j = previous.source.lines[-1], block.source.lines[0]
    last, first = page.lines[i], page.lines[j]
    step = height(first.box)
    gap = first.box.top - last.box.bottom
    if previous.end_mark or j in starts:
        return False
    if any(t.rows for l in (first, last) for w in l.fragments for t in w.expression):
        return False
    # Keep aligned steps of a derivation with their own explanations.
    if (first.text.startswith("= ") and last.text.startswith("= ")
            and abs(first.box.left - last.box.left) < .5 * step):
        return False
    if (previous.source.lines[0] in starts and len(previous.source.lines) > 1
            and last.box.left-first.box.left >= .7*step
            and first.box.left <= previous.source.box.left
            and last.text.endswith((".", "!", "?"))):
        return False
    if block.end_mark and last.text.endswith(",") and 0 < first.box.top-last.box.top < 1.5*step:
        return True
    # A detached arrow label can split the PDF text group mid-sentence.
    continuation = (first.text[:1].islower() and last.text[-1:].isalpha()
                    and abs(first.box.left-last.box.left) < .3*step
                    and -.15*step < gap < .5*step
                    and any(w.above or any(t.above for t in w.expression) for w in first.fragments))
    if (first.group != last.group and not continuation) or not -0.4 * step < gap < 0.9 * step:
        return False
    if previous.role != block.role or block.role == "attribution":
        return False
    if block.role == "epigraph":
        return True
    if (first.box.left < last.box.left-2*step and not note_number(first)
            and any(f.box.right < last.box.left and f.box.top < last.box.bottom
                    and last.box.top < f.box.bottom <= first.box.bottom for f in page.side_figures)):
        return not separate_links(page, last, first)
    if abs(first.box.left - last.box.left) >= step * 2 or note_number(first):
        return False
    if (page.side_figures and last.text.endswith((".", "!", "?"))
            and .55 * step < first.box.left - last.box.left < 1.5 * step):
        return False
    if starts_indented(first, edges) and first.box.left - last.box.left >= 0.5 * step:
        return False
    if re.match(r"^(?:[•◦]|\d+[.)]\s)", first.text):
        return False
    label = record_label(first.text)
    if label and label == record_label(last.text):
        return False
    if gap > 0.25 * step and last.text.endswith((".", "!", "?")) and first.text[:1].isupper():
        return False
    return not separate_links(page, last, first)


def recover(page, blocks, report, *, body_height, flags=None):
    result = []
    edges = margin(page, body_height)
    quotes = epigraph_lines(page, edges)
    starts = list_starts(page)
    for block in blocks:
        if block.kind == "line":
            large = body_height and height(block.source.box) > 1.25 * body_height
            block.kind = "heading" if large else "paragraph"
            block.role = quotes.get(block.source.lines[0], "")
        if result and continuous(page, result[-1], block, edges, starts):
            prev = result[-1]
            prev.end_mark = block.end_mark
            prev.text += spaces(prev.text, block.text) + block.text
            prev.source = Source(page.number, envelope((prev.source.box, block.source.box)),
                                 prev.source.lines + block.source.lines)
        else:
            recovery = recover_structure(page, block, len(result) + 1, flags=flags)
            result.extend(recovery.blocks)
            report.records.extend(dict(kind="recovery", page=page.number, **asdict(r))
                                  for r in recovery.records)
            if block.kind == "image" and block.role in ("code", "columns") and not recovery.records:
                name = "code" if block.role == "code" else "tables"
                if flags and not getattr(flags, name):
                    report.records.append(dict(kind="protected_grid", page=page.number,
                                               lines=block.source.lines, owner=name, action="crop"))
                else:
                    report.warn(page.number, "Insufficient grid evidence", code="layout." + block.role,
                                bounds=asdict(block.source.box), action="crop", degraded=True)
    result = mark_notes(page, result, report)
    for block in result:
        if block.kind == "paragraph" and not block.role:
            block.role = paragraph_role(page, block, edges, starts)
    return result


def contents_headings(raw, pages):
    """Only a matching visible heading and a unique destination can fill a gap."""
    for page in raw.pages:
        for entry in pages[page.number]:
            if entry.kind != "contents":
                continue
            title = entry.text.rsplit(maxsplit=1)[0]
            targets = {int(a.target[2:]) for a in page.links if a.target.startswith("#p")
                       and entry.source.box.top <= (a.box.top+a.box.bottom)/2 <= entry.source.box.bottom
                       and entry.source.box.overlaps(a.box)}
            if len(targets) != 1:
                continue
            n = targets.pop()
            matching = [b for b in pages.get(n, ()) if b.kind == "heading"
                        and title_key(b.text) == title_key(title)]
            if len(matching) == 1:
                yield n, matching[0].text


def navigation(raw, pages):
    if raw.outline:
        result = list(raw.outline)
        if any(a[1] > b[1] for a, b in zip(result, result[1:])):
            return result
        existing = {(n, title_key(t)) for _, n, t in raw.outline}
        for n, title in contents_headings(raw, pages):
            key = n, title_key(title)
            if key in existing:
                continue
            index = next((i for i, (_, p, _) in enumerate(result) if p > n), len(result))
            result.insert(index, (1, n, title))
            existing.add(key)
        return result
    headings = [
        (1, n, b.text) for n, blocks in pages.items() for b in blocks if b.kind == "heading"
    ]
    return headings or [(1, p.number, p.label) for p in raw.pages]


def compose(raw, rules, report, *, choices=None, grids=None):
    pages = {}
    omitted = {}
    separators = note_rules(raw.pages, rules.body_height)
    heads = running_heads(raw.pages, rules.body_height)

    titles = defaultdict(set)
    for _, number, title in raw.outline:
        titles[number].add(title_key(title))
    outline = set().union(*titles.values())
    for page in raw.pages:
        page, excluded = remove_margins(page, heads.get(page.number), rules.body_height,
                                        report, separators[page.number])
        omitted[page.number] = excluded
        blocks = layout(page, report, titles[page.number], outline, excluded,
                        grids.get(page.number, ()) if grids else ())
        flags = choices[page.number] if choices else rules.profile
        pages[page.number] = recover(page, blocks, report, body_height=rules.body_height, flags=flags)
        for figure in page.side_figures:
            groups = pages[page.number]
            after = next((i for i, b in enumerate(groups) if b.source.box.top >= figure.box.bottom),
                         len(groups))
            groups.insert(after, Block("image", figure, role="diagram"))
        protect_ink(page, pages[page.number])
    for left, right in zip(raw.pages, raw.pages[1:]):
        join_page_lists(left, pages[left.number], right, pages[right.number])
    doc = Document(
        raw.title,
        raw.author,
        rules.language,
        pages,
        navigation(raw, pages),
        {p.number: p.label for p in raw.pages},
        omitted,
    )
    return doc
