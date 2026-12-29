"""One compiler per book. Only the host validates and publishes output."""

import os
import tempfile
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

from .configuration import config_warnings, validate_config

from . import imaging, pdf
from .api import (
    CheckContext,
    Compilation,
    CompileContext,
    ConfigContext,
    UnsupportedLayout,
)
from .domain import ConversionReport
from .epub.writer import check_payload, link, write
from .processing import analyze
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


def config_for(root, state, plugin, context, report):
    configs = root / "configs"
    configs.mkdir(exist_ok=True)
    path = configs / (plugin.id + ".toml")
    if path.is_symlink() or any(
        p.name != path.name and p.name.casefold() == path.name.casefold() for p in configs.iterdir()
    ):
        raise ValueError("Unsafe or conflicting plugin configuration path")
    if path.exists():
        data = path.read_bytes()
        validate_config(data, plugin, path, report)
        return path, data
    old = root / "book.toml"
    if (
        old.exists()
        and state.get("legacy_owner") == plugin.id
        and plugin.id not in state.get("configs", {})
    ):
        data = old.read_bytes()
        validate_config(data, plugin, old, report)
    elif context is None:
        return None  # First use requires analysis to generate a configuration.
    else:
        if plugin.id in state.get("configs", {}) or state.get("plugin") == plugin.id:
            report.warn(
                None, "Missing configuration; defaults cannot recover corrections", code="config.missing", path=str(path)
            )
        if old.exists() and not state.get("plugin"):
            report.warn(None, "Ignoring unassigned legacy settings", code="config.legacy", path=str(old))
        data = plugin.generate_config(context)
        if not isinstance(data, bytes):
            raise ValueError("generate_config must return TOML bytes")
        validate_config(data, plugin, path, report)
    with tempfile.NamedTemporaryFile(dir=configs) as f:
        f.write(data)
        f.flush()
        os.link(f.name, path)
    return path, data


def renderer(source, raw, folder):
    def render(page, box=None, dpi=216):
        if type(page) is not int or not 1 <= page <= len(raw.pages):
            raise ValueError("Page out of range")
        if type(dpi) is not int or dpi <= 0:
            raise ValueError("Expected a positive integer DPI")
        if box:
            bounds = raw.pages[page - 1].bounds
            if not box.overlaps(bounds):
                raise ValueError("Crop outside page")
            box = type(box)(
                max(0, box.left),
                max(0, box.top),
                min(box.right, bounds.right),
                min(box.bottom, bounds.bottom),
            )
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            output = Path(tmp) / "region.png"
            imaging.render(source, page, dpi, output, folder, box)
            return output.read_bytes()

    return render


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
        # Migrate the legacy owner before another plugin can replace its binding.
        legacy = root / "book.toml"
        if legacy.exists() and "legacy_owner" not in state:
            state["legacy_owner"] = state.get("plugin")
        try:
            configs = {}
            existing = config_for(root, state, plugin, None, report)
            if existing is not None:
                configs[plugin.id] = existing
            stage = "extraction"
            resources = inputs(plugin)
            with build_folder(root / "cache", work, state) as folder:
                raw = replace(extract(source, folder, jobs, report), digest=state["sha256"])
                scanned = None

                def scan():
                    nonlocal scanned
                    if scanned is None:
                        with tempfile.TemporaryDirectory(dir=folder) as temp:
                            scanned = pdf.scan_graphics(raw, source, Path(temp), jobs)
                    return scanned

                analysis = analyze(scan() if plugin is generic else raw)
                save_json(root / "analysis.json", analysis)
                render = renderer(source, raw, folder)
                stage = "configuration"

                def settings(compiler, data, stats):
                    if compiler.id not in configs:
                        ctx = ConfigContext(raw_document=data, analysis=stats, render=render)
                        configs[compiler.id] = config_for(root, state, compiler, ctx, report)
                    return configs[compiler.id][1]

                config = settings(plugin, scanned or raw, analysis)
                if prepare_only:
                    save_json(
                        root / "report.json", outcome(info, report, "prepared")
                    )
                    return
                stage = "compile"

                def base():
                    data = scan()
                    stats = analyze(data)
                    return generic.compile(
                        CompileContext(
                            raw_document=data,
                            analysis=stats,
                            config=settings(generic, data, stats),
                            render=render,
                            compile_generic=None,
                            jobs=jobs,
                            source=source,
                            scratch=folder,
                            prepare_region_tool=None,
                            warn=config_warnings(generic, configs[generic.id][0], report),
                        )
                    )

                effective = plugin
                if plugin is generic:
                    book = base()
                else:
                    try:
                        book = plugin.compile(
                            CompileContext(
                                raw_document=raw,
                                analysis=analysis,
                                config=config,
                                render=render,
                                compile_generic=base,
                                source=source,
                                scratch=folder,
                                jobs=jobs,
                                prepare_region_tool=lambda: imaging.compile_helper(folder),
                                warn=config_warnings(plugin, configs[plugin.id][0], report),
                            )
                        )
                    except UnsupportedLayout as exc:
                        report.warn(None, str(exc), code="plugin.unsupported", action="generic", degraded=True)
                        info.update(reason="unsupported_layout")
                        effective = generic
                        book = base()
                        config = configs[generic.id][1]
                if not isinstance(book, Compilation):
                    raise ValueError("Compiler must return Compilation")
                report.records.extend(book.records)
                report.findings.extend(book.diagnostics)
                info.update(effective_plugin=effective.id)
                stage = "link"
                files = link(book, report)
                with draft_for(
                    output, source, root, state, original=original, reference=reference
                ) as draft:
                    stage = "package"
                    write(files, draft)
                    check_payload(files, draft)
                    inspection = verify(draft)
                    if len(inspection[2]) != len(raw.pages):
                        raise ValueError("Missing physical pages")
                    stage = "validation"
                    fingerprint = digest(draft)
                    ctx = CheckContext(
                        epub=draft,
                        inspection=inspection,
                        raw_document=raw,
                        analysis=analysis,
                        config=config,
                        records=tuple(report.records),
                        compilation=book,
                        render=render,
                    )
                    checks(ctx, effective, report, folder)
                    if reference:
                        compare(draft, reference)
                    if digest(draft) != fingerprint:
                        raise ValueError("Pass modified EPUB")
                    if resources != inputs(plugin):
                        raise ValueError("Plugin or book resources changed during conversion")
                    for key, (path, data) in configs.items():
                        if (
                            path.parent.is_symlink()
                            or path.is_symlink()
                            or path.read_bytes() != data
                        ):
                            raise ValueError(f"Configuration changed: {path}")
                    stage = "publication"
                    if state.get("plugin") == generic.id:
                        state.pop("plugin")
                        state.pop("api", None)
                    if effective is not generic and (
                        not state.get("plugin") or bind or state.get("plugin") == effective.id
                    ):
                        state.update(plugin=effective.id, api=effective.api_version)
                    state.setdefault("configs", {}).update(
                        {k: sha256(v).hexdigest() for k, (_, v) in configs.items()}
                    )
                    for legacy in ("resources", "config_sha256", "configured"):
                        state.pop(legacy, None)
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
