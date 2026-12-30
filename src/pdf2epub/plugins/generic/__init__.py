"""Default plugin. Only this module interprets the generic TOML schema."""

import re

from ...configuration import ignore_unknown, read_config, setting_warning

from .rules import Settings, valid_dpi


config_schema = 1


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
    settings = Settings(analysis["body_height_pt"], language, default, warn)
    for index, entry in enumerate(rows, 1):
        settings.add(entry, f"render.overrides[{index}]", raw.pages)
    return settings


id = "generic"
api_version = 2


def compile(context):
    from ...domain import ConversionReport
    from ...processing import compose
    from ...reconstruction import reconstruct
    from .markup import compile_document

    report = ConversionReport()
    raw = context.raw_document
    rules = prepare(raw, context.analysis, context.config, context.warn)
    raw = reconstruct(raw, rules.body_height, report)
    doc = compose(raw, rules, report)
    rules.match_crops(doc, raw)
    result = compile_document(doc, raw, context.render, rules.resolution, report, context.jobs)
    rules.report_unused()
    result.records.extend(report.records)
    result.diagnostics.extend(report.findings)
    return result


def validation_passes():
    from ...api import ValidationPass
    from .render_check import check_layout

    return (ValidationPass("render-layout", check_layout),)
