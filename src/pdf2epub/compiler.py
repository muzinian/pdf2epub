"""Bind every book to the exact inputs used by its effective compiler."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from . import pdf
from .raster import ImageProcessor
from .api import Compilation, CompileContext, ConfigContext, UnsupportedLayout
from .configuration import config_warnings
from .processing import analyze


@dataclass(frozen=True)
class CompileResult:
    plugin: ModuleType
    inputs: CompileContext
    book: Compilation
    fallback: bool = False


class Compiler:
    def __init__(self, generic, configs, source, folder, jobs, raw, render):
        self.generic = generic
        self.configs = configs
        self.source = source
        self.folder = folder
        self.jobs = jobs
        self.raw = raw
        self.render = render

    @cached_property
    def generic_inputs(self):
        with TemporaryDirectory(dir=self.folder) as temp:
            scanned = pdf.scan_graphics(self.raw, self.source, Path(temp), self.jobs, self.configs.report)
        return self.context(self.generic, scanned)

    def prepare(self, plugin):
        if plugin is self.generic:
            return self.generic_inputs
        return self.context(plugin, self.raw)

    def context(self, plugin, document):
        stats = analyze(document)
        settings = ConfigContext(raw_document=document, analysis=stats, render=self.render)
        path, data = self.configs.load(plugin, settings)
        external = plugin is not self.generic
        return CompileContext(
            raw_document=document, analysis=stats, config=data, render=self.render,
            source=self.source, scratch=self.folder, jobs=self.jobs,
            compile_generic=self.compile_generic if external else None,
            images=ImageProcessor(self.folder, self.render, self.source),
            warn=config_warnings(plugin, path, self.configs.report),
        )

    def compile_generic(self):
        return self.generic.compile(self.generic_inputs)

    def compile(self, plugin, context):
        try:
            book = plugin.compile(context)
        except UnsupportedLayout as exc:
            if plugin is self.generic:
                raise
            self.configs.report.warn(None, str(exc), code="plugin.unsupported",
                                     action="generic", degraded=True)
            return CompileResult(self.generic, self.generic_inputs, self.compile_generic(), True)
        return CompileResult(plugin, context, book)
