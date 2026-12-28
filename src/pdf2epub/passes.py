"""Read-only checks over available inputs. Missing historical evidence stays unknown."""

import os
import re
import subprocess
from collections import Counter
from pathlib import Path

from .api import ValidationPass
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
    return []


def text(ctx):
    docs, spine, _ = ctx.inspection
    for name in spine:
        body = docs[name].find("{*}body")
        if body is None:
            raise ValueError(f"Missing body in {name}")
        if not "".join(body.itertext()).strip() and not body.findall(".//{*}img"):
            yield "Review blank content in " + name
        if re.search("[\ue000-\uf8ff]", "".join(body.itertext())):
            yield "Review private glyphs in " + name


def source(ctx):
    docs, spine, _ = ctx.inspection

    def words(text):
        return Counter(re.findall(r"\w+", text.casefold()))

    for name in spine:
        pages = [
            int(el.get("id")[1:])
            for el in docs[name].iter()
            if re.fullmatch("p[0-9]+", el.get("id", ""))
        ]
        if any(n > len(ctx.raw_document.pages) for n in pages):
            raise ValueError("Original page number outside PDF")
        lines = [line.text for n in pages for line in ctx.raw_document.pages[n - 1].lines]
        expected = words(" ".join(lines))
        missing = expected - words(" ".join(docs[name].itertext()))
        if missing.total() > expected.total() * 0.25:
            yield f"{name}: review {missing.total()} unmatched source words (may be images)"


def layout(ctx):
    docs, spine, _ = ctx.inspection
    for name in spine:
        paragraphs = ["".join(p.itertext()).strip() for p in docs[name].findall(".//{*}p")]
        if any(a == b and len(a) > 30 for a, b in zip(paragraphs, paragraphs[1:])):
            yield "Review duplicate paragraphs in " + name
        if any(el.find(".//{*}a") is not None for el in docs[name].findall(".//{*}a")):
            raise ValueError("Nested link in " + name)


def crop(ctx):
    if not any(r.get("kind") == "image" for r in ctx.records):
        yield "SKIP: no crop records available"
        return
    for record in ctx.records:
        if record.get("kind") == "image":
            bounds = record["bounds"]
            page = ctx.raw_document.pages[record["page"] - 1].bounds
            if (
                bounds["left"] < 0
                or bounds["top"] < 0
                or bounds["right"] > page.right
                or bounds["bottom"] > page.bottom
            ):
                yield f"Review crop on page {record['page']}"


def plugin_checks(plugin):
    return tuple(getattr(plugin, "validation_passes", lambda: ())())


def run(ctx, plugin, report, folder, level, extra):
    passes = [
        ValidationPass("text", text),
        ValidationPass("image", lambda c: images(c, folder, False)),
        ValidationPass("source", source, ("raw_document",)),
        ValidationPass("layout", layout),
        ValidationPass("crop", crop, ("raw_document", "records")),
        ValidationPass("calibre", lambda c: images(c, folder, True)),
    ]
    selected = set(extra) | {p.id for p in passes[: level * 2]}
    passes.extend(plugin_checks(plugin))
    ids = [p.id for p in passes]
    if len(ids) != len(set(ids)) or selected.difference(ids):
        raise ValueError(f"Duplicate or unknown check: {selected.difference(ids)}")
    for item in passes:
        if not item.mandatory and item.id not in selected:
            continue
        missing = [
            key
            for key in item.needs
            if getattr(ctx, key, None) is None or (key == "records" and not ctx.records)
        ]
        row = dict(check=item.id, status="FAIL")
        report.records.append(row)
        if missing:
            if item.mandatory and ctx.compilation:
                raise ValueError(f"Missing required check inputs: {missing}")
            row.update(status="SKIP", missing=missing)
        else:
            messages = list(item.run(ctx) or ())
            if item.mandatory and ctx.compilation and any(m.startswith("SKIP:") for m in messages):
                raise ValueError(f"Missing mandatory check: {item.id}")
            for msg in messages:
                report.warn(None, msg, check=item.id)
            row.update(
                status="SKIP"
                if any(m.startswith("SKIP:") for m in messages)
                else "WARNING"
                if messages
                else "PASS",
                messages=messages,
            )
        print(item.id, row["status"], row.get("missing", row.get("messages", []))[:3])
