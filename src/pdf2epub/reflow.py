"""Immutable choices for one compilation, shared by generic and external editions."""

from dataclasses import dataclass, replace
from typing import Callable

from .domain import Page, Rect

Shaft = tuple[Rect, str]


@dataclass(frozen=True, kw_only=True)
class ReflowProfile:
    math: bool = True
    diagrams: bool = True
    prepare_page: Callable[[Page, "ReflowProfile"], Page] | None = None

    # Extra evidence must be requested explicitly for this compilation.
    pair_symbol: Callable[[Shaft, Shaft, float], str | None] | None = None
    allow_detached: Callable[[Page, Rect, float], bool] | None = None
    figure_regions: Callable[[Page], tuple[Rect, ...]] | None = None

    def __post_init__(self):
        if type(self.math) is not bool or type(self.diagrams) is not bool:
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
