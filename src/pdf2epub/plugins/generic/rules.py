"""Resolve a rule only against actual output crops, independent of their order."""

from collections import defaultdict
from dataclasses import dataclass, field

from ...recognition import Selection
from ...api import ReflowProfile, Rect, Source, WarningHandler, setting_warning

# Less than one analysis pixel. Never choose a nearest neighbour among several hits.
EDGE_TOLERANCE_PT = 0.25


def valid_dpi(value):
    return type(value) is int and 36 <= value <= 1200


def rectangle(values, page):
    if not isinstance(values, list) or len(values) != 4:
        raise ValueError("Expected four coordinates")
    if any(type(value) not in (float, int) for value in values):
        raise ValueError("Expected numeric coordinates")
    box = Rect(*values)
    if not (0 <= box.left < box.right <= page.right and 0 <= box.top < box.bottom <= page.bottom):
        raise ValueError("Expected a non-empty rectangle inside the page")
    return box


def candidates(box, areas):
    exact = [area for area in areas if area == box]
    if exact:
        return exact
    return [area for area in areas if all(
        abs(getattr(area, edge) - getattr(box, edge)) <= EDGE_TOLERANCE_PT
        for edge in ("left", "top", "right", "bottom")
    )]


@dataclass
class Settings:
    body_height: float
    language: str
    default: int
    warn: WarningHandler
    overrides: dict = field(default_factory=dict)
    matched: dict = field(default_factory=dict)
    used: set = field(default_factory=set)

    profile: ReflowProfile = ReflowProfile()
    selection: Selection | None = None

    def add(self, entry, path, pages):
        def reject(field, value, reason):
            setting_warning(self.warn, path + field, value, reason, "skip override")

        if not isinstance(entry, dict):
            return reject("", entry, "Expected table")
        unknown = entry.keys() - {"page", "bounds", "dpi"}
        if unknown:
            for key in sorted(unknown):
                reject("." + key, entry[key], "Unknown override field")
            return
        page, dpi = entry.get("page"), entry.get("dpi")
        if type(page) is not int or not 1 <= page <= len(pages):
            return reject(".page", page, "Invalid physical page")
        if not valid_dpi(dpi):
            return reject(".dpi", dpi, "Expected integer 36..1200")
        try:
            box = rectangle(entry["bounds"], pages[page - 1].bounds) if "bounds" in entry else None
        except ValueError as exc:
            return reject(".bounds", entry["bounds"], str(exc))
        if (page, box) in self.overrides:
            return reject("", entry, "Duplicate override, keeping first valid rule")
        self.overrides[page, box] = dpi, path

    def match_crops(self, document, raw=None):
        for page, blocks in document.pages.items():
            areas = [b.crop_source.box for group in blocks for b in group.leaves() if b.kind == "image"]
            if raw:
                areas.extend(f.inline_crop for b in blocks if b.kind == "paragraph"
                             for i in b.source.lines for f in raw.pages[page-1].lines[i].fragments
                             if f.inline_crop)
            self.match_page(page, areas)

    def match_page(self, page, areas):
        hits = defaultdict(list)
        for (number, box), rule in self.overrides.items():
            if number != page or box is None:
                continue
            found = candidates(box, areas)
            if len(found) == 1:
                hits[found[0]].append(rule)
            else:
                self.skip(rule, f"Expected one crop, found {len(found)}")
        for area, rules in hits.items():
            if len(rules) == 1:
                self.matched[page, area] = rules[0]
            else:
                for rule in rules:
                    self.skip(rule, "Conflicting crop selectors")

    def skip(self, rule, reason):
        dpi, path = rule
        self.used.add(path)
        setting_warning(self.warn, path, dpi, reason, "skip override")

    def resolution(self, source: Source):
        dpi, path = self.matched.get(
            (source.page, source.box),
            self.overrides.get((source.page, None), (self.default, "render.output_dpi")),
        )
        self.used.add(path)
        return dpi, path

    def output_dpi(self, source):
        return self.resolution(source)[0]

    def report_unused(self):
        for rule in self.overrides.values():
            if rule[1] not in self.used:
                self.skip(rule, "No matching crop or superseded by a more specific rule")
