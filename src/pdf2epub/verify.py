"""Structural checks and a reference comparison independent of ZIP timestamps."""

import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .api import Inspection


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path):
    with ZipFile(path) as z:
        require(z.testzip() is None, "ZIP integrity error")
        require(z.infolist(), "Empty archive")
        first = z.infolist()[0]
        require(
            first.filename == "mimetype" and first.compress_type == 0, "Invalid mimetype placement"
        )
        require(z.read("mimetype") == b"application/epub+zip", "Not an EPUB")
        files = set(z.namelist())
        require(len(files) == len(z.namelist()), "Duplicate archive paths")
        docs = {
            f: ET.fromstring(z.read(f))
            for f in files
            if f.endswith((".opf", ".ncx", ".xml", ".xhtml"))
        }
    ns = "{http://www.idpf.org/2007/opf}"
    require("package.opf" in docs and "nav.xhtml" in docs, "Missing package or navigation")
    container = docs.get("META-INF/container.xml")
    rootfile = container.find(".//{*}rootfile") if container is not None else None
    require(
        rootfile is not None and rootfile.get("full-path") == "package.opf",
        "Unexpected package path",
    )
    items = {i.attrib["id"]: i.attrib["href"] for i in docs["package.opf"].iter(ns + "item")}
    require(
        set(items.values()) == files - {"mimetype", "META-INF/container.xml", "package.opf"},
        "Files differ from manifest",
    )
    require(len(items) == len(list(docs["package.opf"].iter(ns + "item"))), "Duplicate manifest id")
    ids = {}
    used = set()
    count = 0
    for f, d in docs.items():
        identifiers = [i.attrib["id"] for i in d.iter() if "id" in i.attrib]
        require(len(identifiers) == len(set(identifiers)), "Duplicate ID in " + f)
        ids[f] = set(identifiers)
    for f, d in docs.items():
        for i in d.iter():
            for attr in ("src", "href", "{http://www.w3.org/1999/xlink}href"):
                s = i.get(attr)
                if not s:
                    continue
                if s.startswith(("https://", "http://", "mailto:")):
                    require(
                        attr == "href" and i.tag.endswith("}a") and not re.search(r"\s", s),
                        "Unsafe or malformed external link " + s,
                    )
                    continue
                fn, _, frag = s.partition("#")
                fn = fn or f
                require(
                    fn in files and (not frag or frag in ids.get(fn, ())), f"Broken link {f} -> {s}"
                )
                if fn.startswith("img/") and f != "package.opf":
                    used.add(fn)
                count += 1
    for root in docs.values():
        for node in root.iter():
            used.update(re.findall(r"url\(((?:img|fonts)/[^)]+)\)", node.get("style", "")))
    with ZipFile(path) as z:
        if "style.css" in files:
            used.update(re.findall(r"url\(((?:img|fonts)/[^)]+)\)", z.read("style.css").decode()))
    used.update(
        i.get("href")
        for i in docs["package.opf"].iter(ns + "item")
        if "cover-image" in i.get("properties", "").split()
    )
    require(used == {f for f in files if f.startswith(("img/", "fonts/"))}, "Unused or missing resource")
    spine = [items[x.get("idref")] for x in docs["package.opf"].iter(ns + "itemref")]
    pages = [
        int(i.get("id")[1:])
        for f in spine
        for i in docs[f].iter()
        if re.fullmatch(r"p[0-9]+", i.get("id", ""))
    ]
    require(spine and len(spine) == len(set(spine)), "Missing or duplicate spine entries")
    require(
        pages and pages == list(range(1, len(pages) + 1)), "Missing or out-of-order page anchors"
    )
    navs = docs["nav.xhtml"].findall(".//{*}nav")
    require(navs and navs[0].findall(".//{*}a"), "Empty table of contents")
    require("�" not in "".join("".join(docs[f].itertext()) for f in spine), "Unresolved glyph")
    print(f"Checked {len(files)} files, {len(pages)} page anchors, {count} local references")

    return Inspection(docs, spine, pages)


def compare(actual, reference):
    def payload(z, name):
        data = z.read(name)
        if name == "package.opf":
            data = re.sub(rb'<meta property="dcterms:modified">[^<]*</meta>', b"", data)
        return data

    with ZipFile(actual) as a, ZipFile(reference) as b:
        names = set(a.namelist()) | set(b.namelist())
        changed = sorted(
            n
            for n in names
            if n not in a.NameToInfo or n not in b.NameToInfo or payload(a, n) != payload(b, n)
        )
    print(f"Compared {len(names)} entries, {len(changed)} differences")
    if changed:
        raise ValueError("Reference mismatch: " + ", ".join(changed[:15]))
