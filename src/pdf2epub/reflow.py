"""Immutable choices for one compilation, shared by generic and external editions."""

from dataclasses import dataclass, replace
from typing import Callable

from .domain import Page, Rect

Shaft = tuple[Rect, str]


def parallel_symbol(first: Shaft, second: Shaft, scale: float) -> str | None:
    x, d = first
    y, e = second
    if (d == e and abs(x.left-y.left) <= .08*scale and abs(x.right-y.right) <= .08*scale
            and .22*scale < abs(x.top-y.top) < .6*scale):
        return {"←": "⇇", "→": "⇉"}.get(d)


def has_arrow_label(items):
    if isinstance(items, str):
        return False
    return any(t.above or (t.below and not t.value.isalpha()) or has_arrow_label(t.children)
               or any(has_arrow_label(cell) for row in t.rows for cell in row)
               or any(has_arrow_label(arg) for arg in t.fraction or ()) for t in items)


@dataclass(frozen=True, kw_only=True)
class ReflowProfile:
    math: bool = True
    diagrams: bool = True
    math_diagrams: bool = True
    code: bool = True
    tables: bool = True
    recognition_aware: bool = False
    structured_labels: bool = False
    math_sources: Callable[[Page], tuple[int, ...]] | None = None
    prepare_page: Callable[[Page, "ReflowProfile"], Page] | None = None

    # Extra evidence must be requested explicitly for this compilation.
    pair_symbol: Callable[[Shaft, Shaft, float], str | None] | None = None
    allow_detached: Callable[[Page, Rect, float], bool] | None = None
    figure_regions: Callable[[Page], tuple[Rect, ...]] | None = None

    def __post_init__(self):
        if not all(type(flag) is bool for flag in (self.math, self.diagrams, self.math_diagrams,
                                                    self.code, self.tables, self.structured_labels, self.recognition_aware)):
            raise ValueError("recognition flags must be booleans")

    def prepare(self, page, report):
        """Allow edition corrections before recognition, preserving the source ledger."""
        if self.prepare_page is None:
            return page
        edited = self.prepare_page(page, self)
        if edited is page:
            return page
        if (not isinstance(edited, Page) or replace(edited, lines=page.lines, graphics=page.graphics) != page
                or edited.graphics != tuple(g for g in page.graphics if g in edited.graphics)
                or len(edited.lines) != len(page.lines)):
            raise ValueError("Edition changed source page or line count")
        for i, (old, new) in enumerate(zip(page.lines, edited.lines)):
            if old != new:
                for word in new.fragments:
                    if word in old.fragments:
                        continue
                    if not self.math and (word.expression or word.above or word.fraction or word.overlines):
                        raise ValueError("Edition created an expression with math disabled")
                    if not (self.math_diagrams and self.diagrams) and (word.above or has_arrow_label(word.expression)):
                        raise ValueError("Edition created a label with math_diagrams disabled")
                owner = new.absorbed_by
                if (old.box != new.box or old.group != new.group or old.mono or new.mono
                        or (owner is not None and (not 0 <= owner < len(edited.lines)
                            or edited.lines[owner].absorbed_by is not None or new.fragments))
                        or (owner is None and not new.fragments)
                        or any(w.styles and len(w.styles) != len(w.text) for w in new.fragments)
                        or new.text != " ".join(w.text for w in new.fragments)):
                    raise ValueError("Invalid edition correction")
                report.records.append(dict(kind="edition_line", page=page.number, line=i))
        for box in page.graphics:
            if box not in edited.graphics:
                report.records.append(dict(kind="edition_graphic", page=page.number, bounds=vars(box)))
        return edited
