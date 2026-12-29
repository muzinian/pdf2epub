"""Recover simple structures only when every source cell is accounted for."""

import re
from statistics import median

from .domain import CodeBlock, CodeFragment, RecoveryRecord, RecoveryResult, Source, TableBlock
from .visual import visual_rows


def grid_column(distance, pitch):
    columns = distance / pitch
    if abs(columns - round(columns)) > 0.15:
        return None
    return round(columns)


def code_block(source, lines):
    if len(lines) < 2 or not all(line.mono and line.fragments for line in lines):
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


def table_block(source, lines):
    rows = visual_rows(lines)
    if len(rows) < 3 or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        return
    cells = tuple(tuple(lines[i].text for i in row) for row in rows)
    if not all(any(c.isalpha() for c in heading) for heading in cells[0]):
        return
    if not all(re.fullmatch(r"-?\d+(?:\.\d+)?%?", value) for row in cells[1:] for value in row[1:]):
        return
    for column in zip(*rows):
        edges = [lines[i].box.left for i in column]
        if max(edges) - min(edges) > 1:
            return
    if any(lines[i].box.right >= lines[j].box.left for row in rows for i, j in zip(row, row[1:])):
        return
    return TableBlock("table", source, cells=cells)


def recover_structure(page, block, index):
    source = block.source
    if block.kind != "image" or block.role not in ("columns", "code"):
        return RecoveryResult((block,))
    if any(item.overlaps(source.box) for item in page.graphics) or any(
        link.box.overlaps(source.box) for link in page.links
    ):
        return RecoveryResult((block,))
    lines = [page.lines[i] for i in source.lines]
    recover = code_block if block.role == "code" else table_block
    candidate = recover(source, lines)
    if not candidate:
        return RecoveryResult((block,))
    record = RecoveryRecord(source, block.kind, candidate.kind, f"b{page.number}-{index}",
                            block.role, recover.__name__)
    return RecoveryResult((candidate,), (record,))
