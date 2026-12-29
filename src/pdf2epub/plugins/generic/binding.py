"""Bind a PDF annotation only to visible source fragments on its own page."""

from dataclasses import dataclass

from ...domain import Link, TextFragment
from ...visual import spaces


@dataclass
class Run:
    text: str
    link: Link | None = None
    prefix: str = ""
    label: bool = False


def contains_center(box, word):
    return (box.left <= (word.left + word.right) / 2 <= box.right
            and box.top <= (word.top + word.bottom) / 2 <= box.bottom)


def words(page, block):
    for i in block.source.lines:
        line = page.lines[i]
        yield from line.fragments or (TextFragment(line.text, line.box, i),)


def carrier(links, box):
    candidates = [i for i, a in enumerate(links) if contains_center(a.box, box)]
    targets = {(links[i].target, links[i].position) for i in candidates}
    return candidates if len(targets) == 1 else []


def runs_for(page, block, index, bindings):
    if block.kind in ("image", "code"):
        return []
    if not page.links and block.kind != "contents":
        return [Run(block.text)]
    pieces = list(words(page, block))
    runs = []
    for i, piece in enumerate(pieces):
        matches = carrier(page.links, piece.box)
        link = page.links[matches[0]] if matches else None
        label = block.kind == "contents" and i == len(pieces) - 1
        prefix = spaces(pieces[i-1].text, piece.text) if i else ""
        if runs and same_run(runs[-1], link, label):
            runs[-1].text += prefix + piece.text
        else:
            runs.append(Run(piece.text, link, prefix, label))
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
            reason = "No unambiguous text fragment at annotation"
            report.warn(page.number, reason, code="link.unbound", ordinal=ordinal,
                        bounds=vars(link.box), target=link.target, degraded=True, action="keep content")
        seen.update(carriers)
        report.records.append(dict(kind="annotation", page=page.number, ordinal=ordinal,
                                   bounds=vars(link.box), target=link.target, position=link.position,
                                   status=status, reason=reason, carriers=sorted(carriers)))
    return result
