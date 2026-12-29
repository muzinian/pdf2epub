"""Adapters for PDFKit metadata/annotations and Poppler physical text lines."""

import json
import os
import subprocess
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.parse import urlsplit

from .domain import Line, Link, Page, RawDocument, Rect
from .imaging import compile_helper, font_environment, graphics, pure_white
from .tools import ROOT, TOOLS


def safe_url(url):
    try:
        parsed = urlsplit(url)
        return not any(c.isspace() or ord(c) < 32 for c in url) and (
            (parsed.scheme in ("https", "http") and bool(parsed.hostname))
            or (parsed.scheme == "mailto" and bool(parsed.path))
        )
    except ValueError:
        return False


def lines(node, fixed):
    for group, block in enumerate(node.findall(".//{*}block")):
        for line in block.findall("{*}line"):
            box = Rect(*(float(line.get(key)) for key in ("xMin", "yMin", "xMax", "yMax")))
            words = [w.text or "" for w in line.findall("{*}word")]
            if words:
                yield Line(box, " ".join(words), group, any(box.overlaps(r) for r in fixed))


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
    nodes = ET.fromstring(xml).findall(".//{*}page")
    if not nodes or len(nodes) != len(info["pages"]):
        raise ValueError("Page count differs between PDFKit and Poppler")
    pages = []
    for n, (node, data) in enumerate(zip(nodes, info["pages"]), 1):
        links = []
        for a in data["links"]:
            if 1 <= a.get("page", 0) <= len(nodes):
                target = "#p" + str(a["page"])
            elif safe_url(a.get("url", "")):
                target = a["url"]
            else:
                report.warn(n, "Unsupported link destination", code="link.unsupported", bounds=a["box"], degraded=True)
                continue
            links.append(
                Link(Rect(*a["box"]), target, position=tuple(a.get("position", ())) or None)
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


def scan_graphics(raw, source, work, jobs):
    compile_helper(work)
    (work / "pages").mkdir(exist_ok=True)

    def scan(page):
        if not page.lines and not page.interactive and not page.links:
            return replace(page, white=pure_white(work, source, page.number))
        if not page.lines or page.rotation:
            return page
        return replace(page, graphics=tuple(graphics(work, source, page)))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return replace(raw, pages=tuple(pool.map(scan, raw.pages)))
