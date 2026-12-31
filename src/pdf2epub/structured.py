"""Recover simple structures only when every source cell is accounted for."""

import re
from statistics import median

from .domain import Candidate, Claim, CodeBlock, CodeFragment, RecoveryRecord, RecoveryResult, Source, TableBlock
from .visual import envelope, height, visual_rows


def grid_column(distance, pitch):
    columns = distance / pitch
    if abs(columns - round(columns)) > 0.15:
        return None
    return round(columns)


def code_block(source, lines):
    if len(lines) < 2 or not all(line.mono and line.fragments for line in lines):
        return
    if not any(any(c.isalpha() for c in line.text) for line in lines):
        return
    if not any(re.search(r"[=;():{}]", line.text) for line in lines):
        return
    pieces = [word for line in lines for word in line.fragments]
    if any(not word.text or not word.text.isascii() for word in pieces):
        return
    pitches = [(word.box.right - word.box.left) / len(word.text) for word in pieces]
    pitch = median(pitches)
    if pitch <= 0 or any(abs(w - pitch) > pitch * 0.05 for w in pitches):
        return
    fragments = []
    previous = None
    for index, line in zip(source.lines, lines, strict=True):
        if previous and previous.bottom > line.box.top:
            return
        previous = line.box
        text = ""
        for word in line.fragments:
            column = grid_column(word.box.left - source.box.left, pitch)
            if column is None or column < len(text):
                return
            text = text.ljust(column) + word.text
        fragments.append(CodeFragment(Source(source.page, line.box, (index,)), text))
    return CodeBlock("code", source, fragments=tuple(fragments))


def aligned_columns(rows, lines):
    for column in zip(*rows, strict=True):
        edges = [lines[i].box.left for i in column]
        if max(edges) - min(edges) > 1:
            return False
    return True


def table_block(source, lines):
    rows = visual_rows(lines)
    if len(rows) < 3 or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        return
    cells = tuple(tuple(lines[i].text for i in row) for row in rows)
    if not all(any(c.isalpha() for c in heading) for heading in cells[0]):
        return
    if not all(re.fullmatch(r"-?\d+(?:\.\d+)?%?", value) for row in cells[1:] for value in row[1:]):
        return
    if not aligned_columns(rows, lines):
        return
    if any(lines[i].box.right >= lines[j].box.left for row in rows for i, j in zip(row, row[1:])):
        return
    return TableBlock("table", source, cells=cells)


def recover_structure(page, block, index, *, flags=None):
    candidate = grid_candidate(page, block, flags)
    if not candidate:
        return RecoveryResult((block,))
    result = candidate.structure
    if candidate.claim.lines != result.source.lines or result.source != block.source:
        return RecoveryResult((block,))
    record = RecoveryRecord(block.source, block.kind, result.kind, f"b{page.number}-{index}",
                            block.role, candidate.rule)
    return RecoveryResult((result,), (record,))


def grid_sources(page):
    """Reserve contiguous grids before general image grouping can join unrelated rows."""
    rows = visual_rows(page.lines)
    group = []
    previous = None
    role = ""
    for ids in (*rows, ()):
        lines = [page.lines[i] for i in ids]
        box = envelope(l.box for l in lines) if ids else None
        kind = ""
        if len(ids) == 1 and lines[0].mono:
            kind = "code"
        elif len(ids) > 1 and all(b.box.left-a.box.right > 2*height(a.box)
                                  for a, b in zip(lines, lines[1:])):
            kind = "columns"
        if group and (not kind or role != kind or len(ids) != len(group[-1])
                      or box.top - previous.bottom >= 12 or box.top < previous.bottom):
            if len(group) >= (2 if role == "code" else 3):
                indices = tuple(i for row in group for i in row)
                area = envelope(page.lines[i].box for i in indices)
                aligned = role == "code" or aligned_columns(group, page.lines)
                if (aligned and not any(area.overlaps(g) for g in page.graphics)
                        and not any(area.overlaps(a.box) for a in page.links)
                        and not any(area.overlaps(l.box) for i, l in enumerate(page.lines) if i not in indices)):
                    yield role, Source(page.number, area, indices)
            group = []
        if kind:
            group.append(ids)
        previous, role = box, kind


def grid_candidate(page, block, flags):
    """Only propose a structure. Do not change the source block or manufacture cells."""
    source = block.source
    if block.kind != "image" or block.role not in ("columns", "code"):
        return
    name = "code" if block.role == "code" else "tables"
    if flags and not getattr(flags, name):
        return
    if any(item.overlaps(source.box) for item in page.graphics) or any(
            link.box.overlaps(source.box) for link in page.links):
        return
    lines = [page.lines[i] for i in source.lines]
    if any(line.math_crop or line.absorbed_by is not None or any(
            w.expression or w.above or w.inline_crop or w.digit_stack or w.fraction or w.overlines
            for w in line.fragments) for line in lines):
        return
    rule = code_block if name == "code" else table_block
    structure = rule(source, lines)
    if structure:
        return Candidate(name, Claim(page.number, source.lines), rule.__name__, structure, source)
