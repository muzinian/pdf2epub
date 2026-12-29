"""Join a split word only at an otherwise unambiguous physical page boundary."""

import re
from dataclasses import replace

from ...visual import height


def split_word(left, right, before, after):
    if not before or not after or left.rotation or right.rotation:
        return False
    end, start = before[-1], after[0]
    if end.kind != "paragraph" or start.kind != "paragraph":
        return False
    if not re.search(r"[^\W\d_]{2,}-$", end.text) or not start.text[:1].islower():
        return False
    a = left.lines[end.source.lines[-1]].box
    b = right.lines[start.source.lines[0]].box
    return (a.bottom >= left.bounds.bottom * 0.85 and b.top <= right.bounds.bottom * 0.15
            and abs(height(a) - height(b)) <= 1 and abs(a.left - b.left) <= height(b)
            and not any(link.box.overlaps(a) for link in left.links)
            and not any(link.box.overlaps(b) for link in right.links))


def connect(book, raw, doc, report):
    """Move all following content and its logical targets into the same spine item."""
    openings = {page for _, page, _ in raw.outline}
    for i in range(len(raw.pages) - 1, 0, -1):
        left, right = raw.pages[i-1:i+1]
        if right.number in openings or not split_word(
            left, right, doc.pages[left.number], doc.pages[right.number]
        ):
            continue
        prior, following = book.documents[i-1:i+1]
        body = prior.root.getElementsByTagName("body")[0]
        tail = following.root.getElementsByTagName("body")[0]
        marker, first = tail.childNodes[:2]
        if first.hasAttribute("id"):
            continue
        paragraph = body.lastChild
        paragraph.appendChild(marker)
        for child in list(first.childNodes):
            paragraph.appendChild(child)
        tail.removeChild(first)
        for child in list(tail.childNodes):
            body.appendChild(child)
        for key, symbol in book.symbols.items():
            if symbol.document == following.id:
                book.symbols[key] = replace(symbol, document=prior.id)
        del book.documents[i]
        report.records.append(dict(kind="continuation", page=right.number, previous=left.number))
