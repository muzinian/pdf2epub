"""Default plugin. Only this module interprets the generic TOML schema."""

import re

from ...recognition import PASSES, Request, plan, resolve
from ...configuration import ignore_unknown, read_config, setting_warning

from .rules import Settings, valid_dpi


config_schema = 1


def generate_config(context):
    analysis = context.analysis
    return (
        f'schema = 1\nlanguage = "und"\n\n[render]\n'
        f"output_dpi = {analysis['recommended_output_dpi']}\n"
    ).encode()


def prepare(raw, analysis, config, warn=None, *, request=Request(), limits=None):
    from ...domain import ConversionReport

    warn = warn or ConversionReport().warn
    data = read_config(config, config_schema)
    ignore_unknown(data, {"schema", "language", "render", "recognition"}, "", warn)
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
    recognition = data.get("recognition", {})
    if not isinstance(recognition, dict):
        raise ValueError("recognition must be a table")
    ignore_unknown(recognition, {"profile", "diagrams", *PASSES}, "recognition.", warn)
    settings.selection = resolve(recognition, request, limits)
    settings.profile = settings.selection.profile
    for index, entry in enumerate(rows, 1):
        settings.add(entry, f"render.overrides[{index}]", raw.pages)
    return settings


id = "generic"
api_version = 2


def preview(context):
    rules = prepare(context.raw_document, context.analysis, context.config, context.warn,
                    request=context.recognition)
    frozen = plan(context.raw_document, rules.selection, context.unavailable)
    return dict(context.analysis, recognition=dict(frozen.analysis(), plan=frozen.record()))


def compile(context, *, profile=None):
    from ...domain import ConversionReport
    from ...processing import compose
    from ...reconstruction import reconstruct
    from .markup import compile_document

    report = ConversionReport()
    raw = context.raw_document
    rules = prepare(raw, context.analysis, context.config, context.warn,
                    request=context.recognition, limits=profile)
    frozen = plan(raw, rules.selection, context.unavailable)
    choices = {e.page: frozen.flags(e) for e in frozen.evidence}
    rebuilt = reconstruct(raw, rules.body_height, report, rules.profile, choices=choices)
    doc = compose(rebuilt, rules, report, choices=choices,
                  grids={e.page: e.grids for e in frozen.evidence})
    rules.match_crops(doc, rebuilt)
    result = compile_document(doc, rebuilt, context.render, rules.resolution, report,
                              context.jobs, choices=choices, math_regions=frozen.math_regions())
    result._scan_analysis = frozen.analysis()
    from ...ownership import decisions
    outcomes = decisions(frozen, raw, report.records)
    report.records.insert(0, frozen.record(outcomes))
    report.records.extend(outcomes)
    rules.report_unused()
    result.records.extend(report.records)
    result.diagnostics.extend(report.findings)
    return result


def validation_passes():
    from ...api import ValidationPass
    from .render_check import check_layout

    return (ValidationPass("render-layout", check_layout),)
