"""CLI assembly. External code runs only via a trusted explicit path."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if sys.version_info < (3, 11):
    sys.exit("pdf2epub requires Python 3.11 or newer")

from . import passes, pdf, pipeline
from .api import CheckContext
from .domain import ConversionReport
from .loader import load
from .plugins import generic
from .processing import analyze
from .recognition import PRESETS, Request
from .verify import compare, verify
from .workspace import OutputExists, clean_book, digest, published_report


def confirm(path):
    try:
        return sys.stdin.isatty() and input(f"覆盖已有文件 {path}？[y/N] ").strip().lower() in (
            "y",
            "yes",
            "是",
        )
    except EOFError:
        return False


def verify_existing(args, plugin, source, checks):
    path = args.verify.resolve(strict=True)
    report = ConversionReport()
    root = (source or path).parent / ".pdf2epub"
    original_digest = digest(path)
    history = published_report(root)
    if history.get("output_sha256") != original_digest:
        history = {}
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        inspection = verify(path)
        raw = None
        extra_needs = {
            n
            for item in passes.plugin_checks(plugin)
            if item.mandatory or item.id in args.extra
            for n in item.needs
        }
        if source:
            sha = digest(source)
            if history.get("source_sha256", sha) != sha or not getattr(
                plugin, "accepts", lambda _: True
            )(sha):
                raise ValueError("Mismatched source PDF")
            if (
                args.check >= 2
                or "source" in args.extra
                or "crop" in args.extra
                or extra_needs.intersection({"raw_document", "analysis", "render"})
            ):
                raw = pdf.extract(source, folder, args.jobs, report)
                if len(raw.pages) != len(inspection[2]):
                    raise ValueError("Page count mismatch")
        if history.get("effective_plugin") != plugin.id:
            history = {}
        checks(
            CheckContext(
                epub=path,
                inspection=inspection,
                raw_document=raw,
                records=tuple(history.get("records", ())),
                analysis=analyze(raw) if raw and "analysis" in extra_needs else None,
                render=pipeline.renderer(source, raw, folder) if raw else None,
            ),
            plugin,
            report,
            folder,
        )
        if digest(path) != original_digest:
            raise ValueError("EPUB changed during verification")
        if args.reference:
            compare(path, args.reference)


def main():
    cli = argparse.ArgumentParser(description="Convert a PDF to EPUB 3")
    cli.add_argument("--doctor", action="store_true", help="Check local dependencies without a PDF")
    cli.add_argument("source", nargs="?", type=Path)
    cli.add_argument("--pdf", type=Path)
    cli.add_argument("--work", type=Path)
    cli.add_argument("--output", "-o", type=Path)
    cli.add_argument("--jobs", type=int, choices=range(1, 9), default=4)
    cli.add_argument("--reference", type=Path)
    cli.add_argument("--plugin", help="generic (default) or trusted Python entry/package")
    cli.add_argument("--bind", action="store_true")
    cli.add_argument("--overwrite", action="store_true")
    cli.add_argument("--calibre-check", action="store_true")
    cli.add_argument("-C", "--check", type=int, choices=range(4), default=1)
    cli.add_argument("--pass", dest="extra", action="append", default=[])
    cli.add_argument("--profile", choices=PRESETS, help="Recognition preset for this conversion")
    cli.add_argument("--recognize", action="append", default=[], metavar="PASS=MODE",
                     help="Override math, math_diagrams, code or tables (on, auto, off)")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--clean", action="store_true")
    args = cli.parse_args()
    if args.doctor:
        if len(sys.argv) != 2:
            cli.error("Use --doctor alone")
        from .doctor import diagnose

        sys.exit(0 if diagnose() else 1)
    try:
        recognition = Request.parse(args.profile, args.recognize)
    except ValueError as exc:
        cli.error(str(exc))
    if recognition.explicit and (args.verify or args.clean):
        cli.error("Recognition options require conversion or --prepare-only")
    if args.source and args.pdf:
        cli.error("Specify either PDF or --pdf")
    source = args.source or args.pdf
    if not source and not args.verify:
        cli.error("Provide the PDF path")
    if source:
        source = source.resolve()
    if (args.verify or args.clean or args.prepare_only) and (
        args.bind or args.output or args.overwrite
    ):
        cli.error("Publication options require conversion")
    if args.clean:
        if args.plugin or args.work or args.reference or args.extra or args.calibre_check:
            cli.error("Use --clean with just the PDF")
        clean_book(source)
        return
    if args.calibre_check:
        args.extra.append("calibre")

    def checks(ctx, compiler, report, folder):
        passes.run(ctx, compiler, report, folder, args.check, args.extra)

    plugin = load(args.plugin, generic)
    if args.verify:
        return verify_existing(args, plugin, source, checks)
    if args.bind and plugin is generic:
        cli.error("--bind requires an external plugin")
    target = args.output or source.with_suffix(".epub")
    target = target.parent.resolve() / target.name
    pipeline.run(
        source,
        target,
        plugin,
        generic=generic,
        checks=checks,
        jobs=args.jobs,
        work=args.work.resolve() if args.work else None,
        reference=args.reference,
        prepare_only=args.prepare_only,
        recognition=recognition,
        bind=args.bind,
        overwrite=args.overwrite,
        ask=confirm,
    )
    if not args.prepare_only:
        print("Saved", target)


if __name__ == "__main__":
    try:
        main()
    except OutputExists as exc:
        print(exc, file=sys.stderr)
        sys.exit(3)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
