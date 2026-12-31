"""Run recognition on a derived view without renumbering physical lines."""

from dataclasses import replace

from .arrow_rows import recover_arrows
from .figures import diagram_bounds, include_regions, rebuild, side_figure
from .formula_rows import isolate_formulas, mapping_row, reassemble, recover_vectors
from .reflow import ReflowProfile
from .strokes import apply_strokes, terminal_box
from .visual import contains_center, height, script, sentence_end, visual_rows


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
    if profile.math:
        page = recover_arrows(page, scale, labels, report, profile.pair_symbol)
    graphics = []
    for rect in page.graphics:
        grown = diagram_bounds(page, rect, scale, labels, profile.allow_detached)
        if grown != rect:
            report.records.append(dict(kind="diagram_labels", page=page.number, bounds=vars(grown)))
        graphics.append(grown)
    page = replace(page, graphics=tuple(graphics))
    return page


def reconstruct_page(page, scale, report, profile=ReflowProfile()):
    if not scale or page.rotation:
        return page
    page = profile.prepare(page, report)
    page = apply_strokes(page, report, math=profile.math)
    if profile.math:
        page = recover_vectors(page, scale, report)
    page = recover_figures(page, scale, report, profile)
    labels = {i for src in page.side_figures for i in src.lines}
    lines = list(page.lines)
    for ids in visual_rows(page.lines):
        if labels.intersection(ids) or any(l.absorbed_by in ids for l in page.lines):
            continue
        reference = detached_reference(page, ids)
        if reference:
            ids = ids[:2]
            result = reference, ["note_reference"]
        elif not profile.math:
            continue
        elif mapped := mapping_row(page, ids, scale):
            result = rebuild(lines[ids[0]], mapped), ["mapping"]
        else:
            result = reassemble(page, ids) or isolate_formulas(page, ids, scale)
        if not result:
            continue
        line, changes = result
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
    return replace(page, lines=tuple(lines))


def reconstruct(raw, scale, report, profile=ReflowProfile()):
    return replace(raw, pages=tuple(reconstruct_page(p, scale, report, profile) for p in raw.pages))
