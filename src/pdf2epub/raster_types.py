"""Public image values. Only raw scanline statistics use a raster grid."""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Literal, Protocol

from .domain import Page, Rect
from .publication import Resource, identifier


@dataclass(frozen=True)
class Crop:
    page: int
    key: str
    box: Rect
    rotate: bool = False
    format: Literal["auto", "jpeg", "png"] = "auto"

    def __post_init__(self):
        identifier(self.key)
        if type(self.page) is not int or self.page < 1 or self.format not in ("auto", "jpeg", "png"):
            raise ValueError(f"Invalid crop {self.key}")
        if self.box.left == self.box.right or self.box.top == self.box.bottom:
            raise ValueError(f"Empty crop {self.key}")


@dataclass(frozen=True)
class Raster:
    resource: Resource
    width: int
    height: int


@dataclass(frozen=True)
class ScanRows:
    page: int
    dpi: int
    # Left and inclusive right indices, ink count. Ignore edges on empty rows.
    rows: tuple[tuple[int, int, int], ...]

    def points(self, pixel: int) -> float:
        return pixel * 72 / self.dpi


class Renderer(Protocol):
    def __call__(self, page: int, box: Rect | None = None, dpi: int = 216) -> bytes:
        """Render a visible PDF region (pt) as PNG. Physical pages start at one."""
        ...


class Images(Protocol):
    def detect_graphics(self, page: Page) -> tuple[Rect, ...]: ...
    def is_pure_white(self, page: int) -> bool: ...
    def scan_rows(self, pages: dict[int, Path], dpi: int) -> Iterator[ScanRows]: ...
    def read_scan(self, page: int) -> ScanRows: ...
    def crop_many(self, requests: Iterable[Crop]) -> Iterator[Raster]:
        """Reuse the rasters supplied for scan_rows at their original DPI."""
        ...
    def crop(self, request: Crop, dpi: int) -> Raster: ...
