"""Default plugin. Only this module interprets the generic TOML schema."""

import re

from ...configuration import ignore_unknown, read_config, setting_warning

from .rules import Settings


config_schema = 1


def valid_dpi(value):
    return type(value) is int and 36 <= value <= 1200


def generate_config(context):
    analysis = context.analysis
    return (
        f'schema = 1\nlanguage = "und"\n\n[render]\n'
        f"output_dpi = {analysis['recommended_output_dpi']}\n"
    ).encode()


def prepare(raw, analysis, config, warn=None):
    from ...domain import ConversionReport

    warn = warn or ConversionReport().warn
    data = read_config(config, config_schema)
    ignore_unknown(data, {"schema", "language", "render"}, "", warn)
    language = data.get("language", "und")
    if not isinstance(language, str) or not re.fullmatch("[a-zA-Z]{2,8}(-[a-zA-Z0-9]+)*", language):
        setting_warning(warn, "language", language, "Invalid language tag", "use und")
        language = "und"
    render = data.get("render", {})
    if not isinstance(render, dict):
        setting_warning(warn, "render", render, "Expected table", "use recommended DPI")
        render = {}
    ignore_unknown(render, {"output_dpi", "overrides"}, "render.", warn)
    default = render.get("output_dpi", analysis["recommended_output_dpi"])
    if not valid_dpi(default):
        setting_warning(
            warn, "render.output_dpi", default, "Expected integer 36..1200", "use recommended DPI"
        )
        default = analysis["recommended_output_dpi"]
    rows = render.get("overrides", [])
    if not isinstance(rows, list):
        setting_warning(warn, "render.overrides", rows, "Expected array", "ignore overrides")
        rows = []
    overrides = {}
    for i, entry in enumerate(rows, 1):
        path = f"render.overrides[{i}]"
        if not isinstance(entry, dict):
            setting_warning(warn, path, entry, "Expected table", "skip override")
            continue
        ignore_unknown(entry, {"page", "region", "dpi"}, path + ".", warn)
        n, region, dpi = entry.get("page"), entry.get("region"), entry.get("dpi")
        if type(n) is not int or not 1 <= n <= len(raw.pages):
            setting_warning(warn, path + ".page", n, "Invalid physical page", "skip override")
        elif region is not None and (
            type(region) is not int or not 1 <= region <= len(raw.pages[n - 1].graphics)
        ):
            setting_warning(warn, path + ".region", region, "Unknown region", "skip override")
        elif not valid_dpi(dpi):
            setting_warning(warn, path + ".dpi", dpi, "Expected integer 36..1200", "skip override")
        elif (n, region) in overrides:
            setting_warning(warn, path, entry, "Duplicate override", "keep first valid rule")
        else:
            overrides[n, region] = dpi, path

    used = set()

    def validate_overrides(document, inspection, report):
        for key, (dpi, path) in overrides.items():
            if key not in used:
                setting_warning(
                    warn, path, dpi, "No matching crop or superseded by region", "skip override"
                )

    def resolution(source):
        page = raw.pages[source.page - 1]
        region = next((i for i, box in enumerate(page.graphics, 1) if source.box == box), None)
        for key in ((page.number, region), (page.number, None)):
            if key in overrides:
                used.add(key)
                return overrides[key][0]
        return default

    return Settings(analysis["body_height_pt"], language, resolution, validate_overrides)


id = "generic"
api_version = 2


def compile(context):
    from ...domain import ConversionReport
    from ...processing import compose
    from .markup import compile_document

    report = ConversionReport()
    raw = context.raw_document
    rules = prepare(raw, context.analysis, context.config, context.warn)
    doc = compose(raw, rules, report)
    result = compile_document(doc, raw, context.render, rules.output_dpi, report)
    rules.validation(doc, None, report)
    result.records.extend(report.records)
    result.diagnostics.extend(report.findings)
    return result
