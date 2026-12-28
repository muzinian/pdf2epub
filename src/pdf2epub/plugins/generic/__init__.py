"""Default plugin. Only this module interprets the generic TOML schema."""

import re

import tomllib

from .rules import Settings


def _dpi(value):
    if type(value) is not int or not 36 <= value <= 1200:
        raise ValueError("output_dpi must be an integer between 36 and 1200")
    return value


def generate_config(context):
    analysis = context.analysis
    return (
        f'schema = 1\nlanguage = "und"\n\n[render]\n'
        f"output_dpi = {analysis['recommended_output_dpi']}\n"
    ).encode()


def prepare(raw, analysis, config):
    data = tomllib.loads(config.decode())
    if data.pop("schema", None) != 1:
        raise ValueError("Expected generic configuration schema 1")
    language = data.pop("language", "und")
    if not isinstance(language, str) or not re.fullmatch("[a-zA-Z]{2,8}(-[a-zA-Z0-9]+)*", language):
        raise ValueError("Invalid language tag")
    render = data.pop("render", {})
    if not isinstance(render, dict) or not isinstance(render.get("overrides", []), list):
        raise ValueError("Expected [render] and optional [[render.overrides]]")
    default = _dpi(render.pop("output_dpi", analysis["recommended_output_dpi"]))
    overrides = {}
    for entry in render.pop("overrides", []):
        if not isinstance(entry, dict) or not {"page", "dpi"} <= entry.keys():
            raise ValueError("Each render.overrides entry requires page and dpi")
        n = entry.pop("page")
        region = entry.pop("region", None)
        dpi = _dpi(entry.pop("dpi"))
        if type(n) is not int or not 1 <= n <= len(raw.pages) or entry:
            raise ValueError(f"Invalid render override for page {n}")
        if region is not None and (
            type(region) is not int or not 1 <= region <= len(raw.pages[n - 1].graphics)
        ):
            raise ValueError(f"Unknown region on page {n}")
        if (n, region) in overrides:
            raise ValueError(f"Duplicate render override for page {n}")
        overrides[n, region] = dpi
    if render or data:
        raise ValueError(f"Unknown generic settings: {list(render) + list(data)}")

    used = set()

    def validate_overrides(document, inspection, report):
        if missing := overrides.keys() - used:
            raise ValueError(f"Unused render overrides (page, region): {list(missing)}")

    def resolution(source):
        page = raw.pages[source.page - 1]
        used.add((page.number, None))
        for i, box in enumerate(page.graphics, 1):
            if source.box == box:
                used.add((page.number, i))
                return overrides.get((page.number, i), overrides.get((page.number, None), default))
        return overrides.get((page.number, None), default)

    return Settings(analysis["body_height_pt"], language, resolution, validate_overrides)


id = "generic"
api_version = 2


def compile(context):
    from ...domain import ConversionReport
    from ...processing import compose
    from .markup import compile_document

    report = ConversionReport()
    raw = context.raw_document
    try:
        rules = prepare(raw, context.analysis, context.config)
    except (ValueError, UnicodeError) as exc:
        context.warn(None, f"Invalid generic configuration, using defaults: {exc}")
        rules = prepare(raw, context.analysis, generate_config(context))
    doc = compose(raw, rules, report)
    result = compile_document(doc, raw, context.render, rules.output_dpi, report)
    rules.validation(doc, None, report)
    result.records.extend(report.records)
    result.diagnostics.extend(report.findings)
    return result
