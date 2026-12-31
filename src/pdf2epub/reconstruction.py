"""Run recognition on a derived view without renumbering physical lines."""

from dataclasses import replace

from .math_spans import whole_crops
from .arrow_rows import recover_arrows
from .domain import Candidate, Claim, Source
from .figures import diagram_bounds, include_regions, rebuild, side_figure
from .formula_rows import isolate_formulas, mapping_row, reassemble, recover_vectors
from .reflow import ReflowProfile, parallel_symbol
from .label_candidates import candidates
from .ownership import resolve_candidates
from .strokes import apply_strokes, terminal_box
from .visual import contains_center, envelope, height, script, sentence_end, visual_rows


def detached_reference(page, ids):
    if len(ids) != 3:
        return
    body, number, end = (page.lines[i] for i in ids)
    if (end.text not in ("△", "□", "∎") or end.box.left < .72*page.bounds.right
            or not body.fragments or not number.text.isdecimal() or len(number.fragments) != 1
            or not sentence_end(body) or not -.05*height(body.box) <= number.box.left-body.box.right < .3*height(body.box)
            or script(number.fragments[0],body) != "sup"
            or not any(contains_center(a.box,number.box) and a.target == f"#p{page.number}"
                       and a.position and a.position[1] > body.box.bottom for a in page.links)):
        return
    return rebuild(body, body.fragments + number.fragments)


def recover_figures(page, scale, report, profile):
    if not profile.diagrams:
        return page
    if profile.figure_regions is not None:
        page = include_regions(page, profile.figure_regions(page), report)
    for rect in page.graphics:
        separated = side_figure(page, rect, scale)
        if separated:
            page = separated
            report.records.append(dict(kind="side_figure", page=page.number,
                                       lines=page.side_figures[-1].lines, bounds=vars(page.side_figures[-1].box)))
    labels = {i for src in page.side_figures for i in src.lines}
    if profile.math and profile.math_diagrams:
        pair = profile.pair_symbol or (parallel_symbol if profile.structured_labels else None)
        page = recover_arrows(page, scale, labels, report, pair)
    elif not profile.math_diagrams:
        page = recover_arrows(page, scale, labels, report, None, recognize=False)
    graphics = []
    for rect in page.graphics:
        grown = diagram_bounds(page, rect, scale, labels, profile.allow_detached)
        if grown != rect:
            report.records.append(dict(kind="diagram_labels", page=page.number, bounds=vars(grown)))
        graphics.append(grown)
    page = replace(page, graphics=tuple(graphics))
    return page


def protect_labels(page, scale, report):
    """A separately printed label cannot be left on an independent prose line."""
    lines = list(page.lines)
    for shaft, _ in page.arrows:
        if any(g.overlaps(shaft) for g in page.graphics):
            continue
        labels = [j for j, l in enumerate(lines)
                  if not l.mono and l.absorbed_by is None and height(l.box) < .75*scale
                  and shaft.left-.15*scale <= l.box.left < l.box.right <= shaft.right+.15*scale
                  and 0 < shaft.top-l.box.bottom < .35*scale]
        if not labels:
            continue
        bases = [i for i, l in enumerate(lines) if not l.mono and l.absorbed_by is None
                 and l.box.top < shaft.top < l.box.bottom
                 and l.box.left <= shaft.left+.15*scale and shaft.right <= l.box.right+.15*scale]
        if bases:
            for i in labels + bases:
                lines[i] = replace(lines[i], math_crop=True)
            report.records.append(dict(kind="protected_label", page=page.number, lines=labels+bases))
    return replace(page, lines=tuple(lines))


def reconstruct_page(page, scale, report, profile=ReflowProfile()):
    if not scale or page.rotation:
        return page
    page = profile.prepare(page, report)
    if profile.math and profile.diagrams and profile.math_diagrams and profile.structured_labels:
        lines = list(page.lines)
        protect = set()
        for proposal in resolve_candidates(candidates(page, scale), report, protect=protect):
            i, j = proposal.claim.lines
            base, arrow = proposal.structure
            words = tuple(arrow if w is base else w for w in lines[i].fragments)
            lines[i] = replace(lines[i], fragments=words, text=" ".join(w.text for w in words))
            lines[j] = replace(lines[j], text="", fragments=(), absorbed_by=i)
            report.records.append(dict(kind=proposal.rule, page=page.number, lines=(i, j),
                                       spans=proposal.claim.spans, arrows=proposal.claim.arrows))
        for i in protect:
            lines[i] = replace(lines[i], math_crop=True)
        page = replace(page, lines=tuple(lines))
    if not (profile.math and profile.diagrams and profile.math_diagrams):
        page = protect_labels(page, scale, report)
    page = apply_strokes(page, report, math=profile.math)
    if profile.math:
        page = recover_vectors(page, scale, report)
    page = recover_figures(page, scale, report, profile)
    labels = {i for src in page.side_figures for i in src.lines}
    lines = list(page.lines)
    proposals = []
    for ids in visual_rows(page.lines):
        if labels.intersection(ids) or any(l.absorbed_by in ids for l in page.lines):
            continue
        reference = detached_reference(page, ids)
        if reference:
            ids = ids[:2]
            result = reference, ["note_reference"]
        elif not profile.math or any(lines[i].math_crop for i in ids):
            continue
        elif mapped := mapping_row(page, ids, scale):
            result = rebuild(lines[ids[0]], mapped), ["mapping"]
        else:
            result = reassemble(page, ids) or isolate_formulas(page, ids, scale)
        if not result:
            continue
        area = envelope(lines[i].box for i in ids)
        proposals.append(Candidate("math" if not reference else "footnote",
                                   Claim(page.number, ids), "reassembled", result,
                                   Source(page.number, area, ids)))
    for proposal in resolve_candidates(proposals, report):
        ids = proposal.claim.lines
        line, changes = proposal.structure
        primary = min(ids)
        lines[primary] = line
        for i in ids:
            if i != primary:
                lines[i] = replace(lines[i], text="", fragments=(), absorbed_by=primary)
        report.records.append(dict(kind="reassembled", page=page.number, lines=ids, changes=changes))
        if "inline_crop" in changes:
            report.warn(page.number, "Isolated overprinted symbols", code="layout.inline_crop",
                        action="inline_crop", degraded=True, lines=ids)
    merged = replace(page, lines=tuple(lines))
    for rect in page.graphics:
        index = terminal_box(merged, rect)
        if index is not None and not lines[index].terminal:
            lines[index] = replace(lines[index], terminal=rect)
            report.records.append(dict(kind="end_mark", page=page.number, line=index, symbol="□"))
    if profile.math:
        lines = [whole_crops(line, merged, report) for line in lines]
    return replace(page, lines=tuple(lines))


def reconstruct(raw, scale, report, profile=ReflowProfile(), *, choices=None):
    return replace(raw, pages=tuple(reconstruct_page(p, scale, report,
                            choices[p.number] if choices else profile) for p in raw.pages))
