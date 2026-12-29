"""The only supported import surface for external compilers (version 2)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .checks import CheckResult, CheckStatus
from .configuration import read_config, setting_warning, ignore_unknown
from .domain import Diagnostic, Severity, RawDocument, Rect, Source
from .publication import Compilation, LogicalDocument, Reference, Resource, Symbol


@dataclass(frozen=True, kw_only=True)
class ConfigContext:
    raw_document: RawDocument
    analysis: dict
    render: Callable


@dataclass(frozen=True, kw_only=True)
class CompileContext:
    raw_document: RawDocument
    analysis: dict
    config: bytes
    render: Callable
    compile_generic: Callable
    # Optional batch processing for compilers with native PDF algorithms.
    source: Path
    scratch: Path
    jobs: int
    prepare_region_tool: Callable
    warn: Callable


@dataclass(frozen=True, kw_only=True)
class CheckContext:
    epub: Path
    inspection: tuple
    raw_document: RawDocument | None = None
    analysis: dict | None = None
    config: bytes | None = None
    records: tuple = ()
    compilation: Compilation | None = None
    render: Callable | None = None


@dataclass(frozen=True)
class ValidationPass:
    id: str
    run: Callable[[CheckContext], CheckResult]
    needs: tuple[str, ...] = ()
    mandatory: bool = False


class UnsupportedLayout(Exception):
    """Only explicit whole-book capability limits allow a generic retry."""


__all__ = [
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
    "RawDocument",
    "Diagnostic",
    "Severity",
    "Rect",
    "Source",
    "Compilation",
    "LogicalDocument",
    "Reference",
    "Resource",
    "Symbol",
]
