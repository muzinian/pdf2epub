"""The only supported import surface for external compilers (version 2)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, NamedTuple, Protocol, TypedDict
from xml.etree.ElementTree import Element

from .mathematics import Token, mathml, render_inline
from .checks import CheckResult, CheckStatus
from .configuration import read_config, setting_warning, ignore_unknown
from .reflow import ReflowProfile, parallel_symbol
from .domain import Page, Diagnostic, GlyphStyle, Severity, RawDocument, Rect, Source, TextFragment
from .raster_types import Crop, Images, Raster, Renderer, ScanRows
from .recognition import Request
from .publication import Compilation, LogicalDocument, Reference, Resource, Symbol


class Analysis(TypedDict):
    title: str
    author: str
    page_count: int
    outline: tuple[tuple[int, int, str], ...]
    line_heights_pt: dict[int, int]
    body_height_pt: int
    body_left_pt: int | None
    repeated_margin_text: list[str]
    recommended_output_dpi: int
    reason: str
    uncertainty: str
    pages: list[dict]


class Inspection(NamedTuple):
    documents: dict[str, Element]
    spine: list[str]
    pages: list[int]


class GenericCompiler(Protocol):
    def __call__(self, *, profile: ReflowProfile | None = None) -> Compilation: ...


class WarningHandler(Protocol):
    def __call__(self, page: int | None, reason: str, **details: object) -> None: ...


@dataclass(frozen=True, kw_only=True)
class ConfigContext:
    raw_document: RawDocument
    analysis: Analysis
    render: Renderer


@dataclass(frozen=True, kw_only=True)
class CompileContext:
    raw_document: RawDocument
    analysis: Analysis
    config: bytes
    render: Renderer
    compile_generic: GenericCompiler | None
    # Optional batch processing for compilers with native PDF algorithms.
    source: Path
    scratch: Path
    jobs: int
    images: Images
    warn: WarningHandler
    recognition: Request = Request()
    unavailable: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class CheckContext:
    epub: Path
    inspection: Inspection
    raw_document: RawDocument | None = None
    analysis: Analysis | None = None
    config: bytes | None = None
    records: tuple = ()
    compilation: Compilation | None = None
    render: Renderer | None = None


@dataclass(frozen=True)
class ValidationPass:
    id: str
    run: Callable[[CheckContext], CheckResult]
    needs: tuple[str, ...] = ()
    mandatory: bool = False


class UnsupportedLayout(Exception):
    """Only explicit whole-book capability limits allow a generic retry."""


__all__ = [
    "GlyphStyle", "Token", "mathml", "render_inline",
    "read_config",
    "setting_warning",
    "ignore_unknown",
    "ConfigContext",
    "CompileContext",
    "CheckContext",
    "CheckResult",
    "CheckStatus",
    "ValidationPass",
    "UnsupportedLayout",
    "RawDocument", "Page", "ReflowProfile", "GenericCompiler", "parallel_symbol",
    "TextFragment",
    "Diagnostic",
    "Severity",
    "Analysis", "Inspection", "WarningHandler", "Renderer",
    "Crop", "Images", "Raster", "ScanRows",
    "Rect",
    "Source",
    "Compilation",
    "LogicalDocument",
    "Reference",
    "Resource",
    "Symbol",
]
