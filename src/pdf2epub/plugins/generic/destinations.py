"""Align real PDF destinations to unique blocks, never to an arbitrary nearest item."""

import re
from collections import defaultdict

from ...api import Symbol
from ...domain import Link
from ...print_layout import note_link
from ...visual import contains_center, height, printed_label, title_key


def position_block(blocks, x, y):
    matches = []
    for i, block in enumerate(blocks):
        box = block.source.box
        if block.kind == "heading":
            # A destination often sits in the leading space before a heading.
            if box.top - height(box) <= y <= box.bottom and box.left - height(box) <= x <= box.right:
                matches.append(i)
    if matches:
        return matches[0] if len(matches) == 1 else None
    containing = [i for i, block in enumerate(blocks)
                  if block.source.box.left <= x <= block.source.box.right
                  and block.source.box.top <= y <= block.source.box.bottom]
    if containing:
        return containing[0] if len(containing) == 1 else None
    # Some destinations point into the left margin. Require one row at the
    # requested height, with no intervening column or whitespace jump.
    row = [(i, b) for i,b in enumerate(blocks) if b.source.box.top <= y <= b.source.box.bottom]
    if len(row) == 1:
        i, b = row[0]
        box = b.source.box
        if (b.kind in ("heading", "paragraph") and b.source.lines
                and 0 < box.left-x <= 2*height(box)/len(b.source.lines)):
            return i
    return None


class Destinations:
    def __init__(self, doc, raw):
        self.anchors = {}
        self.titles = defaultdict(list)
        self.locations = defaultdict(set)
        self.notes = {}
        self.numbered = defaultdict(list)
        self.labels = doc.labels
        self.bookmarks = defaultdict(set)
        for _, n, title in doc.outline:
            self.numbered[n, title.split()[0]].append(title_key(title))
            self.bookmarks[title_key(title)].add(n)
        self.levels = {(n, title_key(title)): level for level, n, title in doc.outline}
        pages = {n: [b for parent in blocks for b in parent.leaves()] for n, blocks in doc.pages.items()}
        for page in raw.pages:
            blocks = pages[page.number]
            for i, block in enumerate(blocks):
                if block.kind == "footnote":
                    link = note_link(page, page.lines[block.source.lines[0]])
                    self.notes[page.number, *link.position] = i
                if block.kind == "heading":
                    self.titles[page.number, title_key(block.text)].append(i)
            for _, n, title in doc.outline:
                if n == page.number and not self.titles[n, title_key(title)]:
                    self.match_source(page, blocks, title)
        for page in raw.pages:
            for a in page.links:
                if not a.position or not a.target.startswith("#p"):
                    continue
                n = int(a.target[2:])
                if n not in pages:
                    continue
                i = self.notes.get((n, *a.position))
                if i is None:
                    i = position_block(pages[n], *a.position)
                if i is not None:
                    self.locations[n, i].add((n, *a.position))
                    self.anchor(n, i)
        for number, blocks in pages.items():
            self.align_contents(blocks, raw.pages[number - 1], pages)

    def contents_target(self, block, before, last, link):
        """Confirm a separate folio. Never strip digits belonging to a known title."""
        label = last.text
        parts = block.text.rsplit(maxsplit=1)
        if len(parts) != 2 or parts[1] != label or not printed_label(label):
            return None
        title = title_key(parts[0])
        if not title or title_key(block.text) in self.bookmarks or parts[0].endswith((",", "，")):
            return None
        separate = last.box.left - before.box.right >= height(last.box)
        if link:
            if not link.target.startswith("#p"):
                return None
            n = int(link.target[2:])
            if n in self.bookmarks.get(title, ()) or (separate and self.labels.get(n) == label):
                return link
            return None
        matches = [n for n in self.bookmarks.get(title, ()) if self.labels[n] == label]
        if len(matches) == 1:
            n = matches[0]
            block.role = str(self.levels[n, title])
            return Link(block.source.box, "symbol:" + self.bookmark(n, parts[0]))
        return None

    def match_source(self, page, blocks, title):
        """Allow wrapped headings or a numbered heading with a symbolic spelling."""
        key = title_key(title)
        number = re.match(r"^\d+(?:\.\d+)*\s", title)
        candidates = []
        for i, block in enumerate(blocks):
            text = " ".join(page.lines[k].text for k in block.source.lines)
            wrapped = i+1 < len(blocks) and title_key(text + blocks[i+1].text) == key
            if title_key(text) == key or wrapped:
                self.titles[page.number, key].append(i)
            elif number and text.startswith(number.group()) and block.source.box.top > page.bounds.bottom * 0.1:
                candidates.append(i)
        if self.titles[page.number, key] or len(candidates) != 1:
            return
        i = candidates[0]
        box = blocks[i].source.box
        if i and box.top - blocks[i-1].source.box.bottom >= height(box):
            self.titles[page.number, key].append(i)
            if blocks[i].kind == "paragraph" and len(blocks[i].source.lines) == 1:
                blocks[i].kind = "heading"
                blocks[i].role = ""

    def align_contents(self, blocks, page, pages):
        for block in blocks:
            if block.kind != "contents":
                continue
            visible = block.text.rsplit(maxsplit=1)[0]
            for a in page.links:
                if not a.target.startswith("#p") or not contains_center(block.source.box, a.box):
                    continue
                n = int(a.target[2:])
                title = title_key(visible)
                prefix = visible.split()[0]
                alternatives = self.numbered[n, prefix]
                if (n, title) not in self.levels and len(alternatives) == 1 and prefix[0].isdigit():
                    title = alternatives[0]
                level = self.levels.get((n, title))
                if level:
                    block.role = str(level)
                ids = self.titles.get((n, title), ())
                if len(ids) != 1 or not a.position:
                    continue
                i = ids[0]
                # A top-of-page jump before the first title may include a large margin.
                earlier = pages[n][:i]
                box = pages[n][i].source.box
                if a.position[1] > box.top or any(
                    b.source.box.bottom > a.position[1] for b in earlier
                ):
                    continue
                self.locations[n, i].add((n, *a.position))
                self.anchor(n, i)

    def anchor(self, n, index):
        return self.anchors.setdefault((n, index), f"b{n}-{index + 1}")

    def bookmark(self, n, title):
        ids = self.titles.get((n, title_key(title)), ())
        return self.anchor(n, ids[0]) if len(ids) == 1 else f"p{n}"

    def attributes(self, result, n, index):
        name = self.anchors.get((n, index))
        if not name:
            return ""
        result.register_symbol(Symbol(name, f"p{n}", name))
        for k, point in enumerate(sorted(self.locations[n, index])):
            result.register_symbol(Symbol(f"{name}-at{k}", f"p{n}", name, location=point))
        return f' id="{name}"'
