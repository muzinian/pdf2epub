"""Book-independent analysis and reading order recovery."""

import re
from collections import Counter, defaultdict
from dataclasses import asdict

from .domain import Block, Document, Source
from .structured import recover_structure
from .visual import envelope, height, protect_ink, regions, spaces, title_key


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


def layout(page, report, titles=(), outline=()):
    if page.white and not (page.lines or page.interactive or page.links or page.graphics):
        report.records.append(dict(kind="blank_page", page=page.number, label=page.label, proof="white"))
        return []
    if page.rotation or not page.lines:
        reason = "Rotated page" if page.rotation else "No extractable text"
        report.warn(page.number, reason, code="layout.page_image", action="page_image", degraded=True)
        return [Block("image", Source(page.number, page.bounds, tuple(range(len(page.lines)))))]
    blocks = regions(page, titles, outline)
    for block in blocks:
        if block.kind == "image" and block.role not in ("code", "columns"):
            report.warn(page.number, "Preserved region", code="layout." + block.role,
                        bounds=asdict(block.source.box), action="crop", degraded=block.role != "graphic")
    return blocks


def continuous(page, previous, block):
    if previous.kind != "paragraph" or block.kind != "paragraph":
        return False
    first = page.lines[block.source.lines[0]]
    last = page.lines[previous.source.lines[-1]]
    step = height(first.box)
    return (first.group == last.group and -0.4 * step < first.box.top - last.box.bottom < 0.9 * step
            and abs(first.box.left - last.box.left) < step * 2
            and not re.match(r"^(?:[•◦]|\d+[.)]\s|\([a-z]\)\s)", first.text)
            and not any(link.box.overlaps(b.source.box)
                        for b in (previous, block) for link in page.links))


def recover(page, blocks, report, *, body_height):
    result = []
    for block in blocks:
        if block.kind == "line":
            large = body_height and height(block.source.box) > 1.25 * body_height
            block.kind = "heading" if large else "paragraph"
        if result and continuous(page, result[-1], block):
            prev = result[-1]
            prev.text += spaces(prev.text, block.text) + block.text
            prev.source = Source(page.number, envelope((prev.source.box, block.source.box)),
                                 prev.source.lines + block.source.lines)
        else:
            recovery = recover_structure(page, block, len(result) + 1)
            result.extend(recovery.blocks)
            report.records.extend(dict(kind="recovery", page=page.number, **asdict(r))
                                  for r in recovery.records)
            if block.kind == "image" and block.role in ("code", "columns") and not recovery.records:
                report.warn(page.number, "Insufficient grid evidence", code="layout." + block.role,
                            bounds=asdict(block.source.box), action="crop", degraded=True)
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


def compose(raw, rules, report):
    pages = {}

    titles = defaultdict(set)
    for _, number, title in raw.outline:
        titles[number].add(title_key(title))
    outline = set().union(*titles.values())
    for page in raw.pages:
        blocks = layout(page, report, titles[page.number], outline)
        pages[page.number] = recover(page, blocks, report, body_height=rules.body_height)
        protect_ink(page, pages[page.number])
    doc = Document(
        raw.title,
        raw.author,
        rules.language,
        pages,
        navigation(raw, pages),
        {p.number: p.label for p in raw.pages},
    )
    return doc
