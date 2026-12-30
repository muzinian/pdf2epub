"""Adapters for PDFKit metadata/annotations and Poppler physical text lines."""

import json
import os
import subprocess
from io import BytesIO
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.parse import urlsplit

from .domain import Line, Link, Page, RawDocument, Rect, TextFragment
from .imaging import compile_helper, font_environment, graphics, pure_white
from .tools import ROOT, TOOLS
from .strokes import apply_strokes, with_strokes
from .typography import with_typography


def safe_url(url):
    try:
        parsed = urlsplit(url)
        return not any(c.isspace() or ord(c) < 32 for c in url) and (
            (parsed.scheme in ("https", "http") and bool(parsed.hostname))
            or (parsed.scheme == "mailto" and bool(parsed.path))
        )
    except ValueError:
        return False


def bounds_of(node):
    return Rect(*(float(node.get(key)) for key in ("xMin", "yMin", "xMax", "yMax")))


def lines(node, fixed):
    order = 0
    for group, block in enumerate(node.findall(".//{*}block")):
        for line in block.findall("{*}line"):
            box = bounds_of(line)
            fragments = tuple(
                TextFragment(word.text or "", bounds_of(word), index)
                for index, word in enumerate(line.findall("{*}word"), order)
            )
            order += len(fragments)
            if fragments:
                text = " ".join(piece.text for piece in fragments)
                yield Line(box, text, group, any(box.overlaps(r) for r in fixed), fragments)


def page_nodes(xml):
    # Release XML nodes as soon as their coordinates have been captured.
    for _, node in ET.iterparse(BytesIO(xml)):
        if node.tag.split("}")[-1] == "page":
            yield node
            node.clear()


def extract(source, work, jobs, report):
    env = dict(os.environ, CLANG_MODULE_CACHE_PATH=str(work / "modules"))
    probe = subprocess.run(
        ["swift", ROOT / "native/probe.swift", source], env=env, capture_output=True
    )
    if probe.returncode:
        raise ValueError("PDFKit probe failed: " + probe.stderr.decode(errors="replace")[:1500])
    info = json.loads(probe.stdout)
    xml = subprocess.check_output(
        [TOOLS / "pdftotext", "-q", "-cropbox", "-bbox-layout", source, "-"],
        env=font_environment(work),
    )
    nodes = page_nodes(xml)
    if not info["pages"]:
        raise ValueError("Page count differs between PDFKit and Poppler")
    pages = []
    for n, (node, data) in enumerate(zip(nodes, info["pages"], strict=True), 1):
        links = []
        for ordinal, a in enumerate(data["links"], 1):
            if 1 <= a.get("page", 0) <= len(info["pages"]):
                target = "#p" + str(a["page"])
            elif safe_url(a.get("url", "")):
                target = a["url"]
            else:
                report.warn(n, "Unsupported link destination", code="link.unsupported",
                            ordinal=ordinal, bounds=a["box"], action="keep content", degraded=True)
                report.records.append(dict(kind="annotation", page=n, ordinal=ordinal,
                                           bounds=a["box"], status="filtered"))
                continue
            links.append(
                Link(Rect(*a["box"]), target, position=tuple(a.get("position", ())) or None,
                     ordinal=ordinal)
            )
        bounds = Rect(0, 0, data["width"], data["height"])
        pages.append(
            Page(
                n,
                data["label"],
                bounds,
                data["rotation"],
                tuple(lines(node, [Rect(*r) for r in data["fixed"]])),
                tuple(links),
                interactive=data["interactive"],
            )
        )
    outline = tuple(
        (b["level"], b["page"], b["title"])
        for b in info["outline"]
        if 1 <= b["page"] <= len(pages) and b["title"].strip()
    )
    return RawDocument(info["title"].strip() or source.stem, info["author"], tuple(pages), outline)


def scan_graphics(raw, source, work, jobs, report):
    raw = with_typography(raw, source, work, report)
    raw = with_strokes(raw, source, work, report)
    compile_helper(work)
    (work / "pages").mkdir(exist_ok=True)

    def scan(page):
        if not page.lines and not page.interactive and not page.links:
            return replace(page, white=pure_white(work, source, page.number))
        if not page.lines or page.rotation:
            return page
        arrows = []
        regions = tuple(graphics(work, source, page, arrows))
        return replace(page, graphics=regions, arrows=tuple(arrows))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return replace(raw, pages=tuple(apply_strokes(p, report) for p in pool.map(scan, raw.pages)))
