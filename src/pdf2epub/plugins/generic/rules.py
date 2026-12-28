"""Generic settings. These do not form part of the public plugin interface."""

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Settings:
    body_height: float
    language: str
    output_dpi: Callable
    validation: Callable
