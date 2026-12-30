"""Resolve logical targets on copies, allocate resources and package EPUB 3."""

import re
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from ..pdf import safe_url
from ..publication import XHTML, LogicalDocument, Reference, identifier

CSS = b"body{line-height:1.5;margin:5%} img{max-width:100%;height:auto} pre{white-space:pre-wrap}"
XML = '<?xml version="1.0" encoding="utf-8"?>\n'
CONTAINER = XML + (
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="package.opf" media-type="application/oebps-package+xml"/>'
    "</rootfiles></container>"
)
NAMESPACES = {
    XHTML,
    "http://www.daisy.org/z3986/2005/ncx/",
    "http://www.w3.org/1998/Math/MathML",
    "http://www.w3.org/2000/svg",
}
FONTS = {"font/otf": "otf", "font/ttf": "ttf", "font/woff": "woff", "font/woff2": "woff2"}
TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif"}


def package(book, spine, images, math_docs, svg_docs, ncx, cover):
    manifest, order = [], []

    def add(fn, ident, typ, props=""):
        extra = f' properties="{props}"' if props else ""
        manifest.append(f'<item id="{ident}" href="{fn}" media-type="{typ}"{extra}/>')

    add("nav.xhtml", "nav", "application/xhtml+xml", "nav")
    if ncx:
        add("toc.ncx", "ncx", "application/x-dtbncx+xml")
    add("style.css", "css", "text/css")
    for k, fn in enumerate(spine):
        props = " ".join(p for p, docs in [("mathml", math_docs), ("svg", svg_docs)] if fn in docs)
        add(fn, f"part{k}", "application/xhtml+xml", props)
        order.append(f'<itemref idref="part{k}"/>')
    for k, fn in enumerate(sorted(images)):
        add(
            fn,
            "cover" if fn == cover else f"im{k}",
            images[fn].mime,
            "cover-image" if fn == cover else "",
        )
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    authors = "".join(f"<dc:creator>{escape(name)}</dc:creator>" for name in book.authors)
    publisher = f"<dc:publisher>{escape(book.publisher)}</dc:publisher>" if book.publisher else ""
    lang = escape(book.language)
    meta = '<meta name="cover" content="cover"/>' if cover else ""
    toc = ' toc="ncx"' if ncx else ""
    return (
        XML
        + f"""<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" xml:lang="{lang}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">{escape(book.uid)}</dc:identifier><dc:title>{escape(book.title)}</dc:title>{authors}<dc:language>{lang}</dc:language>{publisher}<meta property="dcterms:modified">{now}</meta>{meta}</metadata>
<manifest>{"".join(manifest)}</manifest><spine{toc}>{"".join(order)}</spine></package>"""
    )


def resolve(ref, targets, aliases, symbols, report):
    if ref.manual:
        if ref.manual in targets:
            return targets[ref.manual]
        if ref.required:
            raise ValueError(
                f"Missing required manual target {ref.manual} on page {ref.source_page}"
            )
        report.warn(
            ref.source_page,
            "Invalid manual link", code="link.manual_invalid",
            target=ref.manual,
            degraded=True, action="try original destination",
        )
    if ref.pdf:
        if ref.pdf in targets:
            if ref.position:
                page, x, y = ref.position
                matches = {
                    targets[s.name] for s in symbols.values()
                    if s.location == (page, x, y) and s.name in targets
                }
                if len(matches) == 1:
                    return matches.pop()
                report.warn(ref.source_page, "No unique content anchor at PDF position",
                            code="link.page_only", action="use PDF page",
                            target=ref.pdf, position=ref.position, degraded=True)
            return targets[ref.pdf]
        report.warn(
            ref.source_page,
            "Invalid PDF destination", code="link.pdf_invalid",
            target=ref.pdf,
            degraded=True, action="try inferred destination",
        )
    if ref.target in targets:
        return targets[ref.target]
    candidates = aliases.get(ref.alias)
    if candidates:
        if len(candidates) > 1:
            report.records.append(
                dict(
                    page=ref.source_page,
                    alias=ref.alias,
                    candidates=candidates,
                    selected=candidates[0],
                )
            )
        return targets[candidates[0]]
    if ref.fallback in targets:
        return targets[ref.fallback]
    if ref.required:
        raise ValueError(f"Missing required target: {ref}")
    target = ref.alias or ref.target or ref.pdf or ref.manual
    report.records.append(dict(kind="unresolved", page=ref.source_page, target=target))
    report.warn(
        ref.source_page, "Unresolved optional reference", code="link.unresolved", target=target,
        action="keep text", degraded=True,
    )
    return None


def partitions(doc, before):
    """Split only between complete top-level body children, preserving source nodes."""
    if not before:
        return [(doc, doc)]
    (body,) = doc.root.getElementsByTagName("body")
    groups = [[]]
    seen = set()
    for child in body.childNodes:
        if child.nodeType == child.ELEMENT_NODE and child.getAttribute("id") in before:
            seen.add(child.getAttribute("id"))
            if not any(n.nodeType == n.ELEMENT_NODE for n in groups[-1]):
                raise ValueError("Empty section before split")
            groups.append([])
        groups[-1].append(child)
    if seen != set(before):
        raise ValueError("Split point must be a top-level body ID")
    result = []
    for i, children in enumerate(groups):
        copy = doc.root.cloneNode(True)
        (container,) = copy.getElementsByTagName("body")
        for old in list(container.childNodes):
            container.removeChild(old)
        for node in children:
            container.appendChild(node.cloneNode(True))
        result.append((doc, LogicalDocument(doc.id if not i else f"{doc.id}_{i + 1}", copy)))
    return result


def link(book, report, *, filenames=None, split_before=None):
    """Index in reading order. Neither nodes nor reference declarations are consumed."""
    split_before = split_before or {}
    if len({doc.id for doc in book.documents}) != len(book.documents):
        raise ValueError("Duplicate logical document")
    parts = [pair for doc in book.documents for pair in partitions(doc, split_before.get(doc.id))]
    docs = parts + [(nav, nav) for nav in book.navigation]
    # Pair each cloned anchor with its declaration in the original document.
    references = {}
    for logical in book.documents:
        if logical.id in split_before:
            nodes = (
                n
                for source, part in parts
                if source is logical
                for n in part.root.getElementsByTagName("a")
            )
            for original, copy in zip(logical.root.getElementsByTagName("a"), nodes, strict=True):
                if original in book.references:
                    references[copy] = original
    names, targets, aliases, rank = {}, {}, defaultdict(list), {}
    for logical, doc in docs:
        key = identifier(doc.id)
        if key in names or (logical in book.documents and key in ("nav", "toc")):
            raise ValueError("Duplicate or reserved document: " + key)
        base = identifier((filenames or {}).get(key, key))
        name = base + (".ncx" if key == "toc" else ".xhtml")
        if name in names.values():
            raise ValueError("Output name collision")
        names[key] = name
        for node in doc.root.getElementsByTagName("*"):
            if node.hasAttribute("id"):
                anchor = node.getAttribute("id")
                qualified = logical.id + "#" + anchor
                if qualified in rank or not anchor or re.search(r"[#\s/]", anchor):
                    raise ValueError("Invalid or duplicate anchor: " + qualified)
                rank[qualified] = len(rank)
                targets[qualified] = name + "#" + anchor
    if not book.documents or names.get("nav") != "nav.xhtml":
        raise ValueError("Missing content or navigation")
    # Old fragments are aliases for the final addresses, including across splits.
    for old, new in reversed(book.redirects.items()):
        if old in targets or new not in targets:
            raise ValueError(f"Invalid anchor redirection {old} -> {new}")
        targets[old] = targets[new]
    for key, sym in book.symbols.items():
        dest = sym.document + "#" + sym.anchor
        if key != sym.name or not key or key in targets or dest not in rank:
            raise ValueError(f"Invalid symbol {key} -> {dest}")
        targets[key] = targets[dest]
        for alias in sym.aliases:
            aliases[alias].append(key)
    for keys in aliases.values():
        keys.sort(key=lambda k: rank[book.symbols[k].document + "#" + book.symbols[k].anchor])

    images, used = {}, set()

    def resource(key, *, css=False):
        item = book.resources.get(key)
        font = css and item and item.mime in FONTS
        extensions = FONTS if font else TYPES
        folder = "fonts" if font else "img"
        if not item or item.id != key or item.mime not in extensions or not item.data:
            raise ValueError(f"Missing or invalid resource {key}")
        path = f"{folder}/{identifier(key)}.{extensions[item.mime]}"
        images[path] = item
        return path

    def stylesheet(value):
        if re.search(r"@import|expression\s*\(|javascript:|\\", value, re.I):
            raise ValueError("Unsafe CSS")

        def replace(match):
            token = match[1].strip().strip("'\"")
            if not token.startswith("resource:"):
                raise ValueError("Unmanaged CSS resource")
            return "url(" + resource(token[9:], css=True) + ")"

        return re.sub(r"url\s*\(([^)]*)\)", replace, value, flags=re.I)

    files = {"style.css": stylesheet((book.style or CSS).decode()).encode()}
    maths, svgs = set(), set()
    for logical, doc in docs:
        name = names[doc.id]
        root = doc.root.cloneNode(True)
        nodes = [root, *root.getElementsByTagName("*")]
        originals = [doc.root, *doc.root.getElementsByTagName("*")]
        for original, node in zip(originals, nodes, strict=True):
            original = references.get(original, original)
            tag = node.localName.lower()
            if node.namespaceURI not in NAMESPACES or tag in (
                "script",
                "object",
                "embed",
                "iframe",
                "base",
                "form",
                "foreignobject",
                "style",
            ):
                raise ValueError(f"{name}: unsupported element {node.tagName}")
            if tag == "math":
                maths.add(name)
            if tag == "svg":
                svgs.add(name)
            for attr, value in node.attributes.items():
                short = attr.lower().split(":")[-1]
                if short.startswith("on") or short in (
                    "srcset",
                    "action",
                    "poster",
                    "http-equiv",
                    "srcdoc",
                    "data",
                    "codebase",
                ):
                    raise ValueError(f"{name}: unsafe attribute {attr}")
                if short == "style":
                    node.setAttribute(attr, stylesheet(value))
                if short not in ("src", "href"):
                    continue
                if value == "sheet:main" and tag == "link":
                    value = "style.css"
                elif value.startswith("resource:"):
                    value = resource(value[9:])
                elif value == "ref:" and original in book.references:
                    used.add(original)
                    value = resolve(
                        book.references[original], targets, aliases, book.symbols, report
                    )
                    if value is None:
                        if tag != "a":
                            raise ValueError("Only text links may be optional")
                        while node.firstChild:
                            node.parentNode.insertBefore(node.firstChild, node)
                        node.parentNode.removeChild(node)
                        continue
                elif value.startswith("symbol:"):
                    value = resolve(
                        Reference(target=value[7:], required=True),
                        targets,
                        aliases,
                        book.symbols,
                        report,
                    )
                elif value.startswith("#") and logical.id + value in targets:
                    resolved = targets[logical.id + value]
                    value = resolved[len(name):] if resolved.startswith(name + "#") else resolved
                elif "#" in value and value in targets:
                    value = targets[value]
                elif not (short == "href" and tag == "a" and safe_url(value)):
                    raise ValueError(f"{name}: forbidden or unresolved URI {value}")
                node.setAttribute(attr, value)
        header = XML if name.endswith(".ncx") else XML + "<!DOCTYPE html>\n"
        markup = re.sub(r"<span ([^>]+)/>", r"<span \1></span>", root.toxml())
        files[name] = (header + markup).encode()
        root.unlink()
    if used != book.references.keys():
        raise ValueError("Orphaned reference declarations")
    spine = [names[d.id] for _, d in parts]
    cover = resource(book.cover) if book.cover else ""
    files["package.opf"] = package(book, spine, images, maths, svgs, "toc" in names, cover).encode()
    files.update({name: item.data for name, item in images.items()})
    font_count = sum(path.startswith("fonts/") for path in images)
    report.records.append(dict(images=len(images)-font_count, fonts=font_count, sections=len(spine)))
    return {
        "mimetype": b"application/epub+zip",
        "META-INF/container.xml": CONTAINER.encode(),
        **files,
    }


def write(files, path):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        for name, data in files.items():
            stored = name == "mimetype" or name.startswith("img/")
            z.writestr(name, data, compress_type=ZIP_STORED if stored else ZIP_DEFLATED)


def check_payload(files, path):
    with ZipFile(path) as z:
        if set(z.namelist()) != files.keys() or any(z.read(k) != v for k, v in files.items()):
            raise ValueError("Packaged content differs from linked output")
