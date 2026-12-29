"""Bind a PDF annotation only to visible source fragments on its own page."""

from dataclasses import dataclass

from ...domain import Link, TextFragment
from ...visual import height, spaces


@dataclass
class Run:
    text: str
    link: Link | None = None
    prefix: str = ""
    label: bool = False
    script: str = ""


def contains_center(box, word):
    return (box.left <= (word.left + word.right) / 2 <= box.right
            and box.top <= (word.top + word.bottom) / 2 <= box.bottom)


def script(piece, line):
    # A small italic on the same baseline is ordinary text.
    scale = height(line.box)
    if not scale or height(piece.box) > 0.65 * scale:
        return ""
    center = (piece.box.top + piece.box.bottom) / 2 - line.box.top
    if center < 0.35 * scale:
        return "sup"
    if center > 0.65 * scale:
        return "sub"
    return ""


def words(page, block):
    for i in block.source.lines:
        line = page.lines[i]
        for piece in line.fragments or (TextFragment(line.text, line.box, i),):
            yield piece, script(piece, line)


def carrier(links, box):
    candidates = [i for i, a in enumerate(links) if contains_center(a.box, box)]
    if not candidates:
        return []
    # A second, shorter annotation can lie entirely inside the same word.
    targets = {(a.target, a.position) for i, a in enumerate(links)
               if i in candidates or contains_center(box, a.box)}
    return candidates if len(targets) == 1 else []


def runs_for(page, block, index, bindings):
    if block.kind in ("image", "code", "table"):
        return []
    pieces = list(words(page, block))
    runs = []
    for i, (piece, style) in enumerate(pieces):
        matches = carrier(page.links, piece.box)
        link = page.links[matches[0]] if matches else None
        label = block.kind == "contents" and i == len(pieces) - 1
        prefix = spaces(pieces[i-1][0].text, piece.text) if i and not style else ""
        if runs and runs[-1].script == style and same_run(runs[-1], link, label):
            runs[-1].text += prefix + piece.text
        else:
            runs.append(Run(piece.text, link, prefix, label, style))
        for source in matches:
            bindings[source].add((index, len(runs) - 1))
    return runs


def same_run(run, link, label):
    if label != run.label:
        return False
    if not run.link or not link:
        return run.link == link
    return (run.link.target, run.link.position) == (link.target, link.position)


def bind(page, blocks, report):
    bindings = [set() for _ in page.links]
    result = [runs_for(page, block, i, bindings) for i, block in enumerate(blocks)]
    seen = set()
    for i, (link, carriers) in enumerate(zip(page.links, bindings, strict=True), 1):
        ordinal = link.ordinal or i
        status = "merged" if carriers <= seen else "bound"
        reason = ""
        if not carriers:
            status = "unrecovered"
            image = any(b.kind == "image" and contains_center(b.source.box, link.box) for b in blocks)
            reason = ("Annotation inside retained image" if image
                      else "No unambiguous text fragment at annotation")
            report.warn(page.number, reason, code="link.unbound", ordinal=ordinal,
                        bounds=vars(link.box), target=link.target, degraded=True, action="keep content")
        seen.update(carriers)
        report.records.append(dict(kind="annotation", page=page.number, ordinal=ordinal,
                                   bounds=vars(link.box), target=link.target, position=link.position,
                                   status=status, reason=reason, carriers=sorted(carriers)))
    return result
