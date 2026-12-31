"""Read-only checks over available inputs. Missing historical evidence stays unknown."""

import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from unicodedata import normalize

from .api import CheckResult, CheckStatus, Diagnostic, ValidationPass
from .tools import CALIBRE


def images(ctx, folder, full):
    env = dict(
        os.environ,
        CALIBRE_CONFIG_DIRECTORY=str(folder / "config"),
        CALIBRE_CACHE_DIRECTORY=str(folder / "cache"),
    )
    args = [
        CALIBRE / "MacOS/calibre-debug",
        "-e",
        Path(__file__).with_name("calibrecheck.py"),
        ctx.epub,
    ]
    subprocess.run(args + ([] if full else ["images-only"]), env=env, check=True)
    return CheckResult()


def confirmed_blank(body, records):
    if len(body) != 1:
        return False
    marker = body[0]
    label = marker.get("title")
    if (len(marker) or marker.tag.split("}")[-1] != "span"
            or marker.get("{http://www.idpf.org/2007/ops}type") != "pagebreak"
            or marker.get("role") != "doc-pagebreak" or marker.get("aria-label") != label):
        return False
    return any(
        row.get("kind") == "blank_page" and row.get("proof") == "white"
        and marker.get("id") == f"p{row['page']}" and label == row["label"]
        for row in records
    )


def text(ctx):
    docs, spine, _ = ctx.inspection
    for name in spine:
        body = docs[name].find("{*}body")
        if body is None:
            raise ValueError(f"Missing body in {name}")
        if not "".join(body.itertext()).strip() and not body.findall(".//{*}img"):
            if not confirmed_blank(body, ctx.records):
                yield Diagnostic("text.empty", "Review blank content in " + name)
        if re.search("[\ue000-\uf8ff]", "".join(body.itertext())):
            yield Diagnostic("text.glyph", "Review private glyphs in " + name)


def physical_text(body):
    """Track page breaks even inside a continued paragraph, including element tails."""
    pages = defaultdict(list)
    current = None

    def visit(node):
        nonlocal current
        prior = current
        note_page = node.get("data-source-page")
        if note_page:
            current = int(note_page)
        if re.fullmatch("p[0-9]+", node.get("id", "")):
            current = int(node.get("id")[1:])
        if node.text and current:
            pages[current].append(node.text)
        for child in node:
            visit(child)
            if child.tail and current:
                pages[current].append(child.tail)
        if note_page:
            current = prior

    visit(body)
    return pages


def source(ctx):
    docs, spine, _ = ctx.inspection

    def words(text):
        return Counter(re.findall(r"\w+", normalize("NFKC", text).casefold()))

    folios = defaultdict(Counter)
    omitted = set()
    for row in ctx.records:
        if row.get("kind") in ("running_head", "printed_footer"):
            omitted.add((row["page"], row["line"]))
        if row.get("kind") == "contents":
            folios[row["page"]].update(words(row["printed_label"]))

    reflow = any(r.get("kind") == "page_owner" for r in ctx.records)
    for name in spine:
        if reflow:
            groups = [([n], parts) for n, parts in physical_text(docs[name].find("{*}body")).items()]
        else:
            pages = [int(el.get("id")[1:]) for el in docs[name].iter()
                     if re.fullmatch("p[0-9]+", el.get("id", ""))]
            groups = [(pages, docs[name].itertext())]
        for pages, parts in groups:
            if any(not 1 <= n <= len(ctx.raw_document.pages) for n in pages):
                raise ValueError("Original page number outside PDF")
            lines = [line.text for n in pages for i, line in enumerate(ctx.raw_document.pages[n-1].lines)
                     if (n, i) not in omitted]
            expected = words(" ".join(lines))
            for n in pages:
                expected -= folios[n]
            missing = expected - words(" ".join(parts))
            if missing.total() > expected.total() * 0.25:
                yield Diagnostic(
                    "source.unmatched",
                    f"{name} pages {pages}: review {missing.total()} unmatched source words (may be images)",
                    page=pages[0] if pages else None, details={"pages": pages, "missing": missing.total()},
                )


def layout(ctx):
    docs, spine, _ = ctx.inspection
    for name in spine:
        paragraphs = ["".join(p.itertext()).strip() for p in docs[name].findall(".//{*}p")]
        if any(a == b and len(a) > 30 for a, b in zip(paragraphs, paragraphs[1:])):
            yield Diagnostic("layout.duplicate", "Review duplicate paragraphs in " + name)
        if any(el.find(".//{*}a") is not None for el in docs[name].findall(".//{*}a")):
            raise ValueError("Nested link in " + name)


def crop(ctx):
    images = [row for row in ctx.records if row.get("kind") == "image"]
    if not images:
        return CheckResult.skip("No crop records available")
    issues = []
    for record in images:
        bounds = record["bounds"]
        number = record["page"]
        page = ctx.raw_document.pages[number - 1].bounds
        if not (0 <= bounds["left"] < bounds["right"] <= page.right
                and 0 <= bounds["top"] < bounds["bottom"] <= page.bottom):
            issues.append(Diagnostic("crop.bounds", f"Review crop on page {number}", number))
    return CheckResult.review(issues)


def ownership(ctx):
    from .ownership import verify_archive

    record = next((r for r in ctx.records if r.get("kind") == "source_coverage"), None)
    if not record or record.get("version") != 1 or not record.get("signatures"):
        return CheckResult.skip("Unknown source ownership: no verified carrier records")
    verify_archive(ctx.epub, ctx.inspection, record["signatures"])
    return CheckResult()


def plugin_checks(plugin):
    return tuple(getattr(plugin, "validation_passes", lambda: ())())


def run(ctx, plugin, report, folder, level, extra):
    passes = [
        ValidationPass("text", lambda c: CheckResult.review(text(c))),
        ValidationPass("image", lambda c: images(c, folder, False)),
        ValidationPass("source", lambda c: CheckResult.review(source(c)), ("raw_document",)),
        ValidationPass("layout", lambda c: CheckResult.review(layout(c))),
        ValidationPass("crop", crop, ("raw_document", "records")),
        ValidationPass("calibre", lambda c: images(c, folder, True)),
    ]
    selected = set(extra) | {p.id for p in passes[: level * 2]}
    passes.append(ValidationPass("ownership", ownership))
    passes.extend(plugin_checks(plugin))
    ids = [p.id for p in passes]
    if len(ids) != len(set(ids)) or selected.difference(ids):
        raise ValueError(f"Duplicate or unknown check: {selected.difference(ids)}")
    for item in passes:
        if not item.mandatory and item.id not in selected:
            continue
        execute(item, ctx, report)


def evaluate(item, ctx):
    missing = [key for key in item.needs if getattr(ctx, key, None) is None
               or (key == "records" and not ctx.records)]
    if missing:
        return CheckResult.skip("Missing inputs: " + ", ".join(missing))
    result = item.run(ctx)
    if not isinstance(result, CheckResult):
        raise ValueError(f"Check {item.id} must return CheckResult")
    return result


def execute(item, ctx, report):
    row = dict(check=item.id, status="FAIL")
    report.records.append(row)
    result = evaluate(item, ctx)
    messages = [issue.reason for issue in result.diagnostics]
    row["messages"] = messages
    report.findings.extend(dict(issue.record(), check=item.id) for issue in result.diagnostics)
    if result.status == CheckStatus.FAIL:
        raise ValueError(f"Check {item.id} failed: {messages}")
    if result.status == CheckStatus.SKIP and item.mandatory and ctx.compilation is not None:
        raise ValueError(f"Missing mandatory check {item.id}: {messages}")
    row["status"] = result.status.value
    print(item.id, row["status"], messages[:3])
