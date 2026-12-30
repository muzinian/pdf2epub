"""Group physical pages without losing their position, links or source identity."""

import re
from collections import Counter
from dataclasses import replace

from ...visual import height


def vocabulary(raw):
    # Count unbroken evidence only. The very wrap under review cannot attest either half.
    counts = Counter()
    after_break = False
    for page in raw.pages:
        for line in page.lines:
            text = line.text
            for token in re.finditer(r"[^\W\d_]+(?:-[^\W\d_]+)*", text):
                if (after_break and not token.start()) or text[token.end():] == "-":
                    continue
                counts[token.group().casefold()] += 1
            after_break = text.endswith("-")
    return counts


def discretionary(left, right, lexicon):
    a = re.search(r"\b([a-zA-Z]{2,})-$", left)
    b = re.match(r"([a-z]{2,})\b", right)
    if not a or not b:
        return False
    front, back = a[1].casefold(), b[1]
    return (lexicon[front+back] >= 2 and not lexicon[front+"-"+back]
            and not (lexicon[front] and lexicon[back]))


def repair_wraps(page, blocks, lexicon, report):
    """Keep original text for coverage and remove only attested discretionary hyphens."""
    lines = list(page.lines)
    for block in blocks:
        if block.kind not in ("paragraph", "footnote"):
            continue
        ids = block.source.lines
        for i, j in zip(ids, ids[1:]):
            last, first = lines[i], lines[j]
            if not last.fragments or not discretionary(last.text, first.text, lexicon):
                continue
            word = last.fragments[-1]
            if any(a.box.overlaps(word.box) for a in page.links):
                continue
            lines[i] = replace(last, fragments=last.fragments[:-1]+(replace(word, join_hyphen=True),))
            report.records.append(dict(kind="dehyphenation", page=page.number, line=i))
    return replace(page, lines=tuple(lines))


def continuation(left, right, before, after):
    if not before or not after or left.rotation or right.rotation:
        return False
    end = next((b for b in reversed(before) if b.kind != "footnote"), None)
    if end is None:
        return False
    start = after[0]
    if (end.kind != "paragraph" or start.kind != "paragraph" or end.end_mark
            or end.role not in ("", "indent", "item", "hanging") or start.role):
        return False
    if not re.search(r"[\w,–—-]$", end.text) or not start.text[:1].islower():
        return False
    a = left.lines[end.source.lines[-1]].box
    b = right.lines[start.source.lines[0]].box
    if end.text.endswith("-") and (any(link.box.overlaps(a) for link in left.links)
                                  or any(link.box.overlaps(b) for link in right.links)):
        return False
    return (a.bottom >= left.bounds.bottom * .82 and b.top <= right.bounds.bottom * .16
            and a.right >= left.bounds.right * .7 and abs(height(a)-height(b)) <= 2
            and abs(a.left/left.bounds.right-b.left/right.bounds.right) < .1)


def splice(body, tail, remove_hyphen):
    paragraph = body.lastChild
    while paragraph and paragraph.tagName == "aside":
        paragraph = paragraph.previousSibling
    if not paragraph:
        return False
    marker, first = tail.childNodes[:2]
    if paragraph.tagName != "p" or first.tagName != "p":
        return False
    last = paragraph.lastChild
    while last and last.lastChild:
        last = last.lastChild
    if not last or last.nodeType != last.TEXT_NODE:
        return False
    if last.data.endswith("-"):
        if remove_hyphen:
            last.data = last.data[:-1]
    else:
        paragraph.appendChild(paragraph.ownerDocument.createTextNode(" "))
    paragraph.appendChild(marker)
    if first.hasAttribute("id"):
        anchor = paragraph.ownerDocument.createElementNS(first.namespaceURI, "span")
        anchor.setAttribute("id", first.getAttribute("id"))
        paragraph.appendChild(anchor)
    for child in list(first.childNodes):
        paragraph.appendChild(child)
    tail.removeChild(first)
    return True


def connect(book, raw, doc, report, lexicon=None):
    """Migrate all logical symbols once. Original nodes keep their reference bindings."""
    boundaries = {n for level, n, _ in raw.outline if level == 1}
    toc = {n for n, blocks in doc.pages.items() if sum(b.kind == "contents" for b in blocks) >= 2}
    owners = {}
    sections = []
    first_page = 1
    lexicon = lexicon if lexicon is not None else vocabulary(raw)
    for page, part in zip(raw.pages, book.documents, strict=True):
        n = page.number
        before, after = doc.pages.get(n-1, []), doc.pages[n]
        left = raw.pages[n-2] if n > 1 else None
        body_only = bool(before and after and not page.rotation and not left.rotation
                         and any(b.kind != "image" for b in before)
                         and any(b.kind != "image" for b in after))
        same_toc = n in toc and n-1 in toc
        join = (body_only and n not in boundaries and n not in toc and n-1 not in toc
                and continuation(left, page, before, after))
        group = (body_only and n not in boundaries and n not in toc and n-1 not in toc
                 and n > 2 and n-first_page < 24
                 and (before[-1].source.box.bottom >= .5*left.bounds.bottom
                      or after[-1].source.box.bottom >= .5*page.bounds.bottom)
                 and (bool(boundaries) or after[0].kind != "heading"))
        if not (same_toc or join or group):
            sections.append(part)
            first_page = n
            continue
        target = sections[-1]
        body = target.root.getElementsByTagName("body")[0]
        tail = part.root.getElementsByTagName("body")[0]
        if join:
            end = next(b for b in reversed(before) if b.kind != "footnote")
            join = splice(body, tail, discretionary(end.text, after[0].text, lexicon))
        if join:
            note = body.lastChild
            while note and note.tagName == "aside":
                if not note.hasAttribute("data-source-page"):
                    note.setAttribute("data-source-page", str(n-1))
                note = note.previousSibling
            report.records.append(dict(kind="continuation", page=n, previous=n-1))
        for child in list(tail.childNodes):
            body.appendChild(child)
        owners[part.id] = target.id
        report.records.append(dict(kind="page_owner", page=n, document=target.id))
    for key, symbol in book.symbols.items():
        if symbol.document in owners:
            book.symbols[key] = replace(symbol, document=owners[symbol.document])
    book.documents[:] = sections
