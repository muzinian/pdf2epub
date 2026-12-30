"""Overlay style evidence on the original words without changing link geometry."""

from collections import Counter
from dataclasses import replace
import re
import subprocess
from tempfile import TemporaryFile
import xml.etree.ElementTree as ET

from .domain import GlyphStyle, Rect
from .tools import TOOLS


def family(font):
    name = font.lower().split("+")[-1]
    if re.fullmatch(r"msbm\d+", name):
        return "ams"
    if "math" in name or name.startswith(("cmmi", "cmsy", "msam")):
        return "math"
    if any(s in name for s in ("sans", "arial", "helvetica", "cmss")):
        return "sans"
    if any(s in name for s in ("roman", "serif", "times", "cmr")):
        return "serif"
    if "mono" in name or "courier" in name:
        return "mono"
    return ""


def span_style(node, fonts):
    font, size = fonts.get(node.get("font"), ("", 0))
    text = "".join(node.itertext()).strip()

    def entire(tag):
        return text == "".join(s for el in node.iter(tag) for s in el.itertext()).strip()

    return GlyphStyle(font, size, family(font), entire("b") or "bold" in font.lower(),
                      entire("i") or "italic" in font.lower())


def aligned(line, spans):
    """Match substrings including punctuation within a single bbox word."""
    text = "".join(f.text for f in line.fragments)
    if not text:
        return line
    coords = [(w.box.left + (i+.5)*(w.box.right-w.box.left)/len(w.text))
              for w in line.fragments for i in range(len(w.text))]
    styles = [None] * len(text)
    for bounds, token, style in spans:
        start = text.find(token)
        hits = []
        while start >= 0:
            last = start + len(token) - 1
            if bounds.left-1 <= coords[start] and coords[last] <= bounds.right+1:
                hits.append(start)
            start = text.find(token, start+1)
        if len(hits) == 1:
            start, = hits
            styles[start:start+len(token)] = [style]*len(token)
    fragments = []
    offset = 0
    for piece in line.fragments:
        end = offset + len(piece.text)
        values = tuple(styles[offset:end])
        offset = end
        if any(values):
            uniform = values[0] if len(set(values)) == 1 else None
            piece = replace(piece, styles=values, italic=all(v and v.italic for v in values),
                            font=uniform.font if uniform else None, size=uniform.size if uniform else None)
        # A bbox word may concatenate two vertically stacked digits. Keep
        # independent span geometry so a real fraction bar can confirm it.
        if len(piece.text) == 2 and piece.text.isdecimal() and not line.mono:
            hits = sorted(((b, t) for b, t, _ in spans if len(t) == 1 and t.isdecimal()
                           and abs(b.left-piece.box.left) < 1 and abs(b.right-piece.box.right) < 1),
                          key=lambda hit: hit[0].top)
            if (len(hits) == 2 and hits[0][0].bottom <= hits[1][0].top
                    and hits[0][1]+hits[1][1] == piece.text):
                piece = replace(piece, digit_stack=(hits[0][0], hits[1][0]))
        fragments.append(piece)
    return replace(line, fragments=tuple(fragments))


def italic_fragments(page, node, fonts=None):
    # Poppler assigns font ids across the whole document, including skipped pages.
    if fonts is None:
        fonts = {}
    for font in node.findall("fontspec"):
        fonts[font.get("id")] = (font.get("family", ""), float(font.get("size", 0)))
    if page.rotation or not page.lines:
        return page
    if (abs(float(node.attrib["width"]) - page.bounds.right) > 1
            or abs(float(node.attrib["height"]) - page.bounds.bottom) > 1):
        return page
    evidence = [[] for _ in page.lines]
    for span in node.findall("text"):
        token = "".join("".join(span.itertext()).split())
        if not token:
            continue
        x, y, w, h = (float(span.attrib[k]) for k in ("left", "top", "width", "height"))
        box = Rect(x, y, x+w, y+h)
        style = span_style(span, fonts)
        for line, matches in zip(page.lines, evidence):
            if line.box.top <= y+h/2 <= line.box.bottom and line.box.overlaps(box):
                matches.append((box, token, style))
    return replace(page, lines=tuple(aligned(line, matches) for line, matches in zip(page.lines, evidence)))


def with_typography(raw, source, work, report):
    if not any(p.lines and not p.rotation for p in raw.pages):
        return raw
    try:
        with TemporaryFile(dir=work) as xml:
            subprocess.run([TOOLS / "pdftohtml", "-q", "-xml", "-nomerge", "-i", "-zoom", "1",
                            "-stdout", source.resolve()], cwd=work, stdout=xml,
                           stderr=subprocess.DEVNULL, check=True)
            xml.seek(0)
            pages, fonts = [], {}
            for _, node in ET.iterparse(xml):
                if node.tag != "page":
                    continue
                if len(pages) >= len(raw.pages) or int(node.attrib["number"]) != len(pages)+1:
                    raise ValueError("Style page order mismatch")
                pages.append(italic_fragments(raw.pages[len(pages)], node, fonts))
                node.clear()
            if len(pages) != len(raw.pages):
                raise ValueError("Style page count mismatch")
        return replace(raw, pages=tuple(pages))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, ET.ParseError) as exc:
        report.warn(None, str(exc), code="style.unavailable", action="keep original text")
        return raw


def body_family(pages):
    counts = Counter(style.family for p in pages for line in p.lines for w in line.fragments
                     for style in w.styles if style and style.family in ("sans", "serif"))
    return counts.most_common(1)[0][0] if counts else "serif"
