"""Page coordinates in points. Document blocks never contain output markup."""

from dataclasses import dataclass, field
from enum import StrEnum
from math import ceil, floor, isfinite, ulp


@dataclass(frozen=True)
class Rect:
    left: float
    top: float
    right: float
    bottom: float

    def __post_init__(self):
        if not all(map(isfinite, (self.left, self.top, self.right, self.bottom))) or (
            self.left > self.right or self.top > self.bottom
        ):
            raise ValueError("Invalid rectangle coordinates")

    def overlaps(self, other):
        return (
            self.left < other.right
            and self.right > other.left
            and self.top < other.bottom
            and self.bottom > other.top
        )

    def pixels(self, dpi):
        if not isfinite(dpi) or dpi <= 0:
            raise ValueError("Invalid DPI")

        def scaled(value):
            # Dividing an integer edge by scale and multiplying back can miss
            # the original pixel by one floating-point step.
            pixel = value * (dpi / 72)
            nearest = round(pixel)
            return nearest if abs(pixel - nearest) <= ulp(pixel) else pixel

        def interval(start, end):
            lo = floor(scaled(start))
            if start == end:
                return lo, lo
            hi = ceil(scaled(end))
            if lo == hi:
                return floor(start * (dpi / 72)), ceil(end * (dpi / 72))
            return lo, hi

        left, right = interval(self.left, self.right)
        top, bottom = interval(self.top, self.bottom)
        return left, top, right, bottom


@dataclass(frozen=True, slots=True)
class GlyphStyle:
    font: str
    size: float
    family: str = ""
    bold: bool = False
    italic: bool = False


OPERATORS = "⁝∆⋄⋆∗∼≡≤≥≠≢≇↠↣⇉⇇↦⟼⊂⊃∈∉∩∪→⟶←⇒⟹↔×÷⊥⊤¬∘⊕⊗∧∨∣≅◦⟨⟩"
PRIMES = "′″‴"


@dataclass(frozen=True)
class Token:
    value: str
    gap: str = ""
    style: GlyphStyle | None = None
    script: str = ""
    accent: bool | str = False
    box: Rect | None = None
    gap_em: float = 0
    fraction: tuple[str, str] | tuple[tuple["Token", ...], tuple["Token", ...]] | None = None
    above: str | tuple["Token", ...] = ""
    below: str | tuple["Token", ...] = ""
    children: tuple["Token", ...] = ()
    explicit: bool = False
    # Rows of cells, each containing a complete list of math tokens.
    rows: tuple[tuple[tuple["Token", ...], ...], ...] = ()

    @property
    def special(self):
        return (self.rows or self.children or self.explicit or self.fraction or self.accent or self.above or self.below
                or (self.style and self.style.family in ("math", "ams"))
                or self.value in OPERATORS + PRIMES)

    @property
    def eligible(self):
        return (self.special or self.value.isdecimal() or self.value in "():+−-=[]{},<>/."
                or (len(self.value) == 1 and self.value.isupper()))


@dataclass(frozen=True, slots=True)
class TextFragment:
    text: str
    box: Rect
    order: int
    font: str | None = None
    size: float | None = None
    color: str | None = None
    italic: bool = False
    styles: tuple[GlyphStyle | None, ...] = ()
    overlines: tuple[int, ...] = ()
    join_hyphen: bool = False
    inline_crop: Rect | None = None
    digit_stack: tuple[Rect, Rect] | None = None
    fraction: tuple[str, str] | tuple[tuple["Token", ...], tuple["Token", ...]] | None = None
    above: str = ""
    expression: tuple[Token, ...] = ()
    crop_alt: str = ""


@dataclass(frozen=True)
class Line:
    box: Rect
    text: str
    group: int
    mono: bool = False
    fragments: tuple[TextFragment, ...] = ()
    terminal: Rect | None = None
    math_crop: bool = False
    absorbed_by: int | None = None


@dataclass(frozen=True)
class Link:
    box: Rect
    target: str
    label: str = ""
    position: tuple | None = None
    ordinal: int | None = None


@dataclass(frozen=True)
class Page:
    number: int
    label: str
    bounds: Rect
    rotation: int
    lines: tuple[Line, ...]
    links: tuple[Link, ...]
    graphics: tuple[Rect, ...] = ()
    interactive: bool = False
    white: bool | None = None
    strokes: tuple[Rect, ...] = ()
    side_figures: tuple["Source", ...] = ()
    arrows: tuple[tuple[Rect, str], ...] = ()


@dataclass(frozen=True)
class RawDocument:
    title: str
    author: str
    pages: tuple[Page, ...]
    outline: tuple[tuple[int, int, str], ...]
    digest: str = ""


@dataclass(frozen=True)
class Source:
    page: int
    box: Rect
    lines: tuple[int, ...] = ()


@dataclass
class Block:
    kind: str
    source: Source
    text: str = ""
    target: str = ""
    children: list["Block"] = field(default_factory=list)
    role: str = ""
    crop_bounds: Rect | None = None
    end_mark: str = ""

    @property
    def crop_source(self):
        if self.crop_bounds is None:
            return self.source
        return Source(self.source.page, self.crop_bounds, self.source.lines)

    def leaves(self):
        if not self.children:
            yield self
        for child in self.children:
            yield from child.leaves()


@dataclass(frozen=True)
class CodeFragment:
    source: Source
    text: str
    origin: str = "text"


@dataclass
class CodeBlock(Block):
    fragments: tuple[CodeFragment, ...] = ()
    language: str = ""


@dataclass
class TableBlock(Block):
    cells: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class RecoveryRecord:
    source: Source
    original: str
    result: str
    block: str
    reason: str
    rule: str


@dataclass(frozen=True)
class RecoveryResult:
    blocks: tuple[Block, ...]
    records: tuple[RecoveryRecord, ...] = ()


@dataclass
class Document:
    title: str
    author: str
    language: str
    pages: dict[int, list[Block]]
    outline: list[tuple[int, int, str]]
    labels: dict[int, str]
    omitted_lines: dict[int, tuple[int, ...]] = field(default_factory=dict)


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Diagnostic:
    code: str
    reason: str
    page: int | None = None
    severity: Severity = Severity.WARNING
    degraded: bool = False
    action: str = ""
    details: dict = field(default_factory=dict)

    def record(self):
        return dict(self.details, code=self.code, reason=self.reason, page=self.page,
                    severity=Severity(self.severity).value, degraded=self.degraded,
                    action=self.action)


@dataclass
class ConversionReport:
    findings: list[dict] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)

    def warn(self, page, reason, *, code="plugin.warning", severity=Severity.WARNING,
             degraded=False, action="", **details):
        issue = Diagnostic(code, reason, page, Severity(severity), degraded, action, details)
        self.findings.append(issue.record())

    @property
    def warnings(self):
        return [f for f in self.findings if f["severity"] == Severity.WARNING]


@dataclass(frozen=True)
class Claim:
    page: int
    lines: tuple[int, ...]
    # Original (line, fragment, start, stop), only when independently known.
    spans: tuple[tuple[int, int, int, int], ...] = ()
    graphics: tuple[int, ...] = ()
    strokes: tuple[int, ...] = ()
    arrows: tuple[int, ...] = ()


@dataclass(frozen=True)
class Candidate:
    name: str
    claim: Claim
    rule: str
    structure: object
    fallback: Source


@dataclass(frozen=True)
class Decision:
    name: str
    claim: Claim
    decision: str
    rule: str
    owner: str
    block: int | None = None

    def record(self, requested):
        return {"kind": "recognition_decision", "pass": self.name, "page": self.claim.page,
                "lines": self.claim.lines, "requested": requested, "decision": self.decision,
                **{key: getattr(self.claim, key) for key in ("spans", "arrows", "graphics", "strokes")
                   if getattr(self.claim, key)},
                "rule": self.rule, "owner": self.owner, "block": self.block,
                "reason": ("owned_by_" + self.owner if self.decision == "rejected"
                           else "insufficient_evidence" if self.decision == "fallback" else self.rule)}
