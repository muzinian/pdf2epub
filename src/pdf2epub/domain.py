"""Page coordinates in points. Document blocks never contain output markup."""

from dataclasses import dataclass, field
from math import ceil, floor, isfinite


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
        d = dpi / 72
        return (
            floor(self.left * d),
            floor(self.top * d),
            ceil(self.right * d),
            ceil(self.bottom * d),
        )


@dataclass(frozen=True)
class Line:
    box: Rect
    text: str
    group: int
    mono: bool = False


@dataclass(frozen=True)
class Link:
    box: Rect
    target: str
    label: str = ""
    position: tuple | None = None


@dataclass(frozen=True)
class Page:
    number: int
    label: str
    bounds: Rect
    rotation: int
    lines: tuple[Line, ...]
    links: tuple[Link, ...]
    graphics: tuple[Rect, ...] = ()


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
class Document:
    title: str
    author: str
    language: str
    pages: dict[int, list[Block]]
    outline: list[tuple[int, int, str]]
    labels: dict[int, str]


@dataclass
class ConversionReport:
    findings: list[dict] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)

    def warn(self, page, reason, **details):
        self.findings.append(dict(page=page, reason=reason, **details))
