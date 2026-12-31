"""One compiler per book. Only the host validates and publishes output."""

from dataclasses import asdict, replace
from pathlib import Path

from . import pdf
from .api import CheckContext, Compilation
from .compiler import Compiler
from .ownership import verify_carriers
from .configuration import Configurations
from .imaging import renderer
from .domain import ConversionReport
from .epub.writer import check_payload, link, write
from .verify import compare, verify
from .workspace import (
    build_folder, check_target, digest, draft_for, locked, preserve_publication, save_json,
)


def inputs(plugin):
    paths = list(getattr(plugin, "resources", lambda: ())())
    if hasattr(plugin, "__file__"):
        entry = Path(plugin.__file__)
        paths.extend(entry.parent.rglob("*.py") if entry.name == "__init__.py" else [entry])
    return {str(p): digest(p) if p.exists() else None for p in paths}


def outcome(info, report, status):
    if status == "failed":
        quality = "failed"
    elif info.get("reason") == "unsupported_layout":
        quality = "generic_fallback"
    elif any(item.get("degraded") for item in report.findings):
        quality = "partial_fallback"
    else:
        quality = "warning" if report.warnings else "ok"
    return dict(
        status=status, quality=quality, **info, **asdict(report),
        degraded=quality in ("partial_fallback", "generic_fallback"),
    )


def update_binding(state, plugin, generic, bind, configs):
    if state.get("plugin") == generic.id:
        state.pop("plugin")
        state.pop("api", None)
    if plugin is not generic and (not state.get("plugin") or bind or state["plugin"] == plugin.id):
        state.update(plugin=plugin.id, api=plugin.api_version)
    state.setdefault("configs", {}).update(configs.fingerprints())
    for key in ("resources", "config_sha256", "configured"):
        state.pop(key, None)


def validate_draft(draft, result, report, checks, reference):
    data = result.inputs
    inspection = verify(draft)
    if len(inspection[2]) != len(data.raw_document.pages):
        raise ValueError("Missing physical pages")
    verify_carriers(result.book, draft, inspection, report)
    fingerprint = digest(draft)
    ctx = CheckContext(
        epub=draft, inspection=inspection, raw_document=data.raw_document,
        analysis=data.analysis, config=data.config, records=tuple(report.records),
        compilation=result.book, render=data.render,
    )
    checks(ctx, result.plugin, report, data.scratch)
    if reference:
        compare(draft, reference)
    if digest(draft) != fingerprint:
        raise ValueError("Pass modified EPUB")


def record_compilation(result, root, info, report):
    if not isinstance(result.book, Compilation):
        raise ValueError("Compiler must return Compilation")
    if result.fallback:
        info.update(reason="unsupported_layout")
    info.update(effective_plugin=result.plugin.id)
    analysis = dict(result.inputs.analysis)
    analysis["recognition"] = getattr(result.book, "_scan_analysis", {"status": "independent"})
    save_json(root / "analysis.json", analysis)
    report.records.extend(result.book.records)
    report.findings.extend(result.book.diagnostics)


def run(
    source,
    output,
    plugin,
    *,
    generic,
    checks,
    jobs=4,
    work=None,
    reference=None,
    prepare_only=False,
    recognition=None,
    bind=False,
    overwrite=False,
    ask=None,
    extract=pdf.extract,
):
    with locked(source, local_plugin=getattr(plugin, "__file__", None)) as (root, state):
        if not prepare_only:
            original = check_target(
                output, source, root, state, reference=reference, overwrite=overwrite, ask=ask
            )
        if not getattr(plugin, "accepts", lambda _: True)(state["sha256"]):
            raise ValueError(f"Plugin {plugin.id} does not apply to this PDF")
        if work and (
            root in work.parents
            or work == root
            or any(work == p or work in p.parents for p in (source, output, reference) if p)
        ):
            raise ValueError("Use a separate dedicated --work directory")
        if not (root / "metadata.json").exists():
            save_json(root / "metadata.json", state)
        preserve_publication(root, state)
        report = ConversionReport()
        info = dict(requested_plugin=plugin.id, source_sha256=state["sha256"])
        bound = state.get("plugin")
        if plugin is generic and bound and bound != generic.id:
            message = f"当前 PDF 已绑定插件 {bound}，本次使用 generic，未应用该插件的修正。"
            report.warn(None, message, code="plugin.binding", bound_plugin=bound)
            print("WARNING:", message)
        stage = "configuration"
        try:
            configs = Configurations(root, state, report)
            configs.load(plugin)
            stage = "extraction"
            resources = inputs(plugin)
            with build_folder(root / "cache", work, state) as folder:
                raw = replace(extract(source, folder, jobs, report), digest=state["sha256"])
                compiler = Compiler(generic, configs, source, folder, jobs, raw, renderer(source, raw, folder), recognition)
                stage = "configuration"
                context = compiler.prepare(plugin)
                if prepare_only:
                    save_json(root / "analysis.json", compiler.preview(plugin, context))
                    save_json(root / "report.json", outcome(info, report, "prepared"))
                    return
                stage = "compile"
                result = compiler.compile(plugin, context)
                record_compilation(result, root, info, report)
                stage = "link"
                files = link(result.book, report)
                with draft_for(
                    output, source, root, state, original=original, reference=reference
                ) as draft:
                    stage = "package"
                    write(files, draft)
                    check_payload(files, draft)
                    stage = "validation"
                    validate_draft(draft, result, report, checks, reference)
                    if resources != inputs(plugin):
                        raise ValueError("Plugin or book resources changed during conversion")
                    configs.verify()
                    stage = "publication"
                    update_binding(state, result.plugin, generic, bind, configs)
        except Exception as exc:
            try:
                save_json(
                    root / "report.json",
                    dict(outcome(info, report, "failed"), stage=stage, error=str(exc)),
                )
            except OSError as diagnostic:
                exc.add_note(f"Cannot save diagnostic: {diagnostic}")
            raise
        try:
            published = outcome(info, report, "published")
            published.update(output=str(output), output_sha256=state["output_sha256"])
            save_json(root / "published.json", published)
            save_json(root / "report.json", published)
        except OSError as exc:
            raise RuntimeError(
                f"EPUB already published at {output}; failed to save report"
            ) from exc
        if report.warnings:
            if "bound_plugin" not in report.warnings[0]:
                print("WARNING:", report.warnings[0]["reason"])
            print(f"{len(report.warnings)} warnings; see {root / 'report.json'}")
