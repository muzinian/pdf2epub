"""Bind a PDF annotation only to visible source fragments on its own page."""

from dataclasses import dataclass, field
import re

from ...domain import Link, TextFragment
from ...mathematics import inline_parts
from ...visual import contains_center, script, spaces


@dataclass
class Run:
    text: str
    link: Link | None = None
    prefix: str = ""
    label: bool = False
    script: str = ""
    italic: bool = False
    words: list = field(default_factory=list)
    parts: tuple = ()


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


def linked_range(piece, links):
    """Only separate numeric endpoints with two independent, ordered PDF hit boxes."""
    match = re.fullmatch(r"(\d+)([–-])(\d+)([).,;:]*)", piece.text)
    if not match:
        return
    indices = sorted((i for i, a in enumerate(links)
                      if contains_center(piece.box, a.box) or contains_center(a.box, piece.box)),
                     key=lambda i: links[i].box.left)
    if len(indices) != 2:
        return
    left, right = (links[i] for i in indices)
    if not all(a.target.startswith("#p") and contains_center(piece.box, a.box) for a in (left, right)):
        return
    mid = (piece.box.left + piece.box.right) / 2
    if (left.box.right < right.box.left
            and (left.box.left + left.box.right) / 2 < mid < (right.box.left + right.box.right) / 2
            and (left.target, left.position) != (right.target, right.position)):
        return indices, match.groups()


def section_links(piece, links):
    """Require a distinct hit per part, allowing small annotation padding."""
    match = re.fullmatch(r"(§\d+(?:\.\d+)+)((?:\([A-Za-z0-9]+\))+)([).,;:]*)", piece.text)
    if not match:
        return
    sections = [match[1], *re.findall(r"\([A-Za-z0-9]+\)", match[2])]
    hits = sorted((i for i, a in enumerate(links) if contains_center(piece.box, a.box)),
                  key=lambda i: links[i].box.left)
    if len(hits) != len(sections) or not all(links[i].target.startswith("#p") for i in hits):
        return
    if any(links[i].box.right > links[j].box.left+2.1 or links[i].box.left >= links[j].box.left
           for i,j in zip(hits, hits[1:])):
        return
    return list(zip(hits, sections)), match[3]


def contents_links(page, block, pieces, matches, destinations):
    """Keep a folio-only annotation reachable through the visible title."""
    if len(pieces) < 2 or pieces[-1][1]:
        return None
    sources = {i for group in matches for i in group}
    for i, link in enumerate(page.links):
        if i not in sources and contains_center(block.source.box, link.box):
            return None
    targets = {(page.links[i].target, page.links[i].position) for i in sources}
    if len(targets) > 1:
        return None
    original = page.links[min(sources)] if sources else None
    target = destinations.contents_target(block, pieces[-2][0], pieces[-1][0], original)
    if not target:
        return None
    if matches[-1]:
        linked = [group for group in matches[:-1] if group]
        for group in linked or matches[:-1]:
            group.extend(matches[-1])
        matches[-1] = []
    return target


def runs_for(page, block, index, bindings, destinations, report):
    if block.kind in ("image", "code", "table"):
        return []
    pieces = list(words(page, block))
    matches = [carrier(page.links, piece.box) for piece, _ in pieces]
    entry = None
    if block.kind == "contents" and destinations:
        entry = contents_links(page, block, pieces, matches, destinations)
        if entry:
            report.records.append(dict(kind="contents", page=page.number, block=index,
                                       title=block.text.rsplit(maxsplit=1)[0],
                                       printed_label=pieces[-1][0].text, target=entry.target))
    runs = []
    for i, (piece, style) in enumerate(pieces):
        link = page.links[matches[i][0]] if matches[i] else None
        label = entry is not None and i == len(pieces) - 1
        if entry and entry.target.startswith("symbol:") and not label:
            link = entry
        prefix = spaces(pieces[i-1][0].text, piece.text) if i and not style else ""
        if i and (piece.text.startswith(("′", "″", "‴")) or
                  (piece.text[:1] in ".,;:)]}" and (pieces[i-1][1] or pieces[i-1][0].expression
                                                  or pieces[i-1][0].text.endswith(("′", "ˆ", "̃"))))):
            prefix = ""
        split = linked_range(piece, page.links) if block.kind == "paragraph" and not style else None
        sections = section_links(piece, page.links) if not style and block.kind == "paragraph" else None
        if sections:
            hits, tail = sections
            for source, text in hits:
                bindings[source].add((index, len(runs)))
                runs.append(Run(text, page.links[source], prefix))
                prefix = ""
            if tail:
                runs.append(Run(tail))
            continue
        if split:
            (left, right), (start, dash, end, tail) = split
            bindings[left].add((index, len(runs)))
            runs.append(Run(start, page.links[left], prefix, italic=piece.italic))
            runs.append(Run(dash, italic=piece.italic))
            bindings[right].add((index, len(runs)))
            runs.append(Run(end, page.links[right], italic=piece.italic))
            if tail:
                runs.append(Run(tail, italic=piece.italic))
            continue
        marker_end = (i == 1 and block.role in ("item", "hanging")
                      and pieces[0][0].text == block.text.split(maxsplit=1)[0])
        rich = bool(piece.styles or piece.overlines or piece.join_hyphen or piece.expression)
        isolated = piece.inline_crop or (runs and runs[-1].words and runs[-1].words[-1][1].inline_crop)
        if (runs and not isolated and not marker_end and not (block.end_mark == piece.text and i == len(pieces)-1) and
                ((rich and runs[-1].words and not link) or
                 (runs[-1].script == style and runs[-1].italic == piece.italic))
                and same_run(runs[-1], link, label)):
            runs[-1].text += prefix + piece.text
            runs[-1].words.append((prefix, piece, style))
        else:
            runs.append(Run(piece.text, link, prefix, label, style, piece.italic, [("", piece, style)]))
        for source in matches[i]:
            bindings[source].add((index, len(runs) - 1))
    return runs


def same_run(run, link, label):
    if label != run.label:
        return False
    if not run.link or not link:
        return run.link == link
    return (run.link.target, run.link.position) == (link.target, link.position)


def image_carriers(page, blocks, bindings, result):
    """Map only unambiguous original annotations entirely inside one crop."""
    for i, link in enumerate(page.links):
        box = link.box
        if (bindings[i] or box.left == box.right or box.top == box.bottom
                or any(box.overlaps(a.box) for j,a in enumerate(page.links) if j != i)):
            continue
        hits = []
        for index, block in enumerate(blocks):
            if block.kind != "image" or block.role not in ("columns", "graphic", "overprint", "formula"):
                continue
            crop = block.crop_source.box
            if (crop.left <= box.left and box.right <= crop.right and crop.top <= box.top
                    and box.bottom <= crop.bottom):
                hits.append(index)
        if len(hits) == 1:
            index, = hits
            bindings[i].add((index, len(result[index])))
            result[index].append(Run("", link))


def plan_inline(page, block, runs, enabled, report, index):
    # Link ranges and image boundaries are known before grouping math tokens.
    for n, run in enumerate(runs):
        if not run.words or run.words[0][1].inline_crop:
            continue
        if not any(w.expression or w.above or w.fraction or w.styles or w.overlines
                   or w.join_hyphen or "̃" in w.text or "≅" in w.text for _, w, _ in run.words):
            continue
        run.parts = inline_parts(run.words, enabled and block.kind != "contents")
        spans = [(i, len(items)) for i, (formula, items) in enumerate(run.parts) if formula]
        if spans:
            report.records.append(dict(kind="inline_math", page=page.number, lines=block.source.lines,
                                       block=index, run=n, spans=spans))


def bind(page, blocks, report, destinations=None, *, math=True, eligible=None):
    bindings = [set() for _ in page.links]
    result = [runs_for(page, block, i, bindings, destinations, report) for i, block in enumerate(blocks)]
    for index, (block, runs) in enumerate(zip(blocks, result, strict=True)):
        enabled = math and (eligible is None or not eligible.isdisjoint(block.source.lines)
                            or any(page.lines[i].absorbed_by in block.source.lines for i in eligible))
        plan_inline(page, block, runs, enabled, report, index)
    image_carriers(page, blocks, bindings, result)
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
