"""Book-independent analysis and conservative single-column recovery."""

import re
from collections import Counter
from dataclasses import asdict

from .domain import Block, Document, Rect, Source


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


def layout(page, report):
    """Use the original page whenever text ordering or graphic boundaries are ambiguous."""
    if page.white and not (page.lines or page.interactive or page.links or page.graphics):
        report.records.append(dict(kind="blank_page", page=page.number, label=page.label, proof="white"))
        return []
    ordered = sorted(enumerate(page.lines), key=lambda item: (item[1].box.top, item[1].box.left))
    reason = None
    if page.rotation:
        reason = "Rotated page"
    elif not ordered:
        reason = "No extractable text"
    elif any(re.search("[\\ufffd\\ue000-\\uf8ff]", line.text) for _, line in ordered):
        reason = "Unknown glyphs"
    elif any(
        b.box.top < a.box.bottom - 0.35 * (a.box.bottom - a.box.top)
        for (_, a), (_, b) in zip(ordered, ordered[1:])
    ):
        reason = "Overlapping lines or multiple columns"
    elif any(g.overlaps(line.box) for g in page.graphics for _, line in ordered):
        reason = "Text inside graphic"
    if not reason:
        blocks = text_regions(page, ordered)
        if any(rect.overlaps(b.source.box) for rect in page.graphics for b in blocks):
            reason = "Ambiguous code or math bounds"
    if reason:
        report.warn(page.number, reason, code="layout.page_image", action="page_image", degraded=True)
        blocks = [Block("image", Source(page.number, page.bounds, tuple(range(len(ordered)))))]
    else:
        for block in blocks:
            if block.kind == "image":
                report.warn(page.number, "Preserved code or math", code="layout.formula", bounds=asdict(block.source.box))
        for rect in page.graphics:
            report.warn(page.number, "Preserved non-text region", code="layout.graphic", bounds=asdict(rect))
            blocks.append(Block("image", Source(page.number, rect)))
        blocks.sort(key=lambda b: b.source.box.top)
    return attach_links(page, blocks, report)


def text_regions(page, ordered):
    """Keep original whitespace and symbols when word extraction is lossy."""
    blocks = []
    for i, line in ordered:
        box = line.box
        if not (line.mono or re.search("[∑∫√∏∂∇∮]", line.text)):
            blocks.append(Block("line", Source(page.number, box, (i,)), line.text))
            continue
        ids = (i,)
        if blocks and blocks[-1].kind == "image" and box.top - blocks[-1].source.box.bottom < 12:
            previous = blocks.pop().source
            old = previous.box
            box = Rect(min(old.left, box.left), old.top, max(old.right, box.right), box.bottom)
            ids = previous.lines + ids
        blocks.append(Block("image", Source(page.number, box, ids)))
    return blocks


def attach_links(page, blocks, report):
    for link in page.links:
        matches = [b for b in blocks if link.box.overlaps(b.source.box)]
        if len(matches) == 1 and not matches[0].target and matches[0].kind == "line":
            matches[0].target = link.target
        else:
            blocks.append(
                Block(
                    "link",
                    Source(page.number, link.box),
                    link.target.removeprefix("#p") if link.target.startswith("#") else link.target,
                    link.target,
                )
            )
            report.warn(page.number, "Link rendered separately", code="link.unbound", target=link.target, degraded=True)
    return blocks


def recover(page, blocks, report, *, body_height):
    result = []
    for b in blocks:
        if b.kind != "line":
            result.append(b)
            continue
        i = b.source.lines[0]
        line = page.lines[i]
        box = line.box
        height = box.bottom - box.top
        if body_height and height > 1.25 * body_height:
            b.kind = "heading"
        else:
            b.kind = "paragraph"
        if result and b.kind == "paragraph" and not b.target:
            prev = result[-1]
            if prev.kind == "paragraph" and not prev.target and prev.source.lines:
                last = page.lines[prev.source.lines[-1]]
                if (
                    line.group == last.group
                    and box.top - last.box.bottom < height * 0.9
                    and abs(box.left - last.box.left) < height * 2
                ):
                    p = prev.source.box
                    prev.text += ("" if prev.text.endswith("-") else " ") + b.text
                    prev.source = Source(
                        page.number,
                        Rect(min(p.left, box.left), p.top, max(p.right, box.right), box.bottom),
                        prev.source.lines + (i,),
                    )
                    continue
        result.append(b)
    return result


def navigation(raw, pages):
    if raw.outline:
        return list(raw.outline)
    headings = [
        (1, n, b.text) for n, blocks in pages.items() for b in blocks if b.kind == "heading"
    ]
    return headings or [(1, p.number, p.label) for p in raw.pages]


def compose(raw, rules, report):
    pages = {}

    for page in raw.pages:
        blocks = layout(page, report)
        pages[page.number] = recover(page, blocks, report, body_height=rules.body_height)
    doc = Document(
        raw.title,
        raw.author,
        rules.language,
        pages,
        navigation(raw, pages),
        {p.number: p.label for p in raw.pages},
    )
    return doc
