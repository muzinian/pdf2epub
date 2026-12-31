"""Source decisions and the final, independent check of generic carriers."""

from collections import Counter
from hashlib import sha256
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .domain import Claim, Decision


def decisions(plan, raw, records):
    """Relate local decisions to original physical rows, including absorbed rows."""
    result = []
    modes = {c.name: c.mode for c in plan.selection.choices}
    requested = {c.name: c.requested for c in plan.selection.choices}
    pages = {p.number: p for p in raw.pages}
    evidence = {e.page: e for e in plan.evidence}
    for row in records:
        kind, page = row.get("kind"), row.get("page")
        if kind == "claim_conflict" and row["owner"] in modes:
            result.append(Decision(row["owner"], Claim(page, row["lines"]), "fallback",
                                   row["rule"], "conflict"))
            continue
        if kind == "layout":
            for index, block in enumerate(row["coverage"]):
                owner = block["kind"]
                ids = block["lines"]
                reason = block["reason"]
                if owner in ("table", "code") or reason in ("code", "columns"):
                    name = "code" if owner == "code" or reason == "code" else "tables"
                    if modes[name] != "off":
                        result.append(Decision(name, Claim(page, ids), "fallback" if owner == "image"
                                               else "accepted", "grid", owner, index))
                    operators = any(any(c in pages[page].lines[i].text for c in "=+*/≠") for i in ids)
                    if modes["math"] != "off" and (operators or set(ids).intersection(evidence[page].math)):
                        result.append(Decision("math", Claim(page, ids), "rejected", "container",
                                               owner, index))
                elif owner == "image" and reason in ("overprint", "formula") and modes["math"] != "off":
                    result.append(Decision("math", Claim(page, ids), "fallback", reason, owner, index))
            continue
        if kind in ("arrow_chain", "arrow_label", "indexed_arrow", "primed_arrow", "inline_diagram"):
            name = "math_diagrams"
        elif kind in ("inline_math", "fraction", "overline", "vector_accent", "reassembled"):
            if row.get("changes") == ["note_reference"]:
                continue
            name = "math"
        else:
            continue
        if modes[name] == "off":
            continue
        ids = row["lines"] if "lines" in row else (row["line"],)
        if "base" in row:
            ids = (*ids, row["base"])
        fallback = "inline_crop" in row.get("changes", ()) or kind == "inline_diagram"
        claim = Claim(page, tuple(ids), row.get("spans", ()) if kind != "inline_math" else (),
                      graphics=row.get("graphics", ()), arrows=row.get("arrows", ()))
        result.append(Decision(name, claim, "fallback" if fallback else "accepted",
                               kind, "inline_crop" if fallback else "expression", row.get("block")))
    return [d.record(requested[d.name]) for d in result]


def fingerprint(root, image):
    """Hash reading order, text, math structure and actual image payloads.

    The linker may unwrap optional links and relocate resources. Neither
    operation creates a second carrier for the link's text.
    """
    digest = sha256()

    def emit(text):
        digest.update(text.encode("utf-8"))

    def visit(node):
        name = node.tag.split("}")[-1]
        if name != "a":
            emit("\0" + node.tag + "\0")
            for key in ("id", "role", "display", "data-source-page"):
                if key in node.attrib:
                    emit(key + "=" + node.attrib[key] + "\0")
            if name == "img":
                emit(sha256(image(node.attrib["src"])).hexdigest())
        if node.text:
            emit(node.text)
        for child in node:
            visit(child)
            if child.tail:
                emit(child.tail)
        if name != "a":
            emit("\0/")

    visit(root.find("{*}body"))
    return digest.hexdigest()


def expected(book):
    def image(src):
        return book.resources[src.removeprefix("resource:")].data
    return tuple(fingerprint(ET.fromstring(doc.root.toxml()), image) for doc in book.documents)


def seal(book):
    # This happens before returning a delegated result to its edition.
    book._coverage = expected(book)
    book._source_pages = tuple((row["page"], row["source_lines"]) for row in book.records
                               if row.get("kind") == "layout")
    return book


def before_correction(book, node):
    if not getattr(book, "_coverage", None):
        return
    if node not in getattr(book, "_matched", set()):
        raise ValueError("Generic correction needs a unique source match")
    if expected(book) != book._coverage:
        raise ValueError("Source carriers changed before correction")
    book._matched.remove(node)


def after_correction(book):
    if getattr(book, "_coverage", None):
        book._coverage = expected(book)
        book.records.append(dict(kind="manual_correction", rule="unique_replacement"))


def verify_archive(path, inspection, signatures):
    docs, spine, _ = inspection
    with ZipFile(path) as archive:
        if len(signatures) != len(spine):
            raise ValueError("Source carrier document count changed")
        for name, signature in zip(spine, signatures, strict=True):
            if fingerprint(docs[name], archive.read) != signature:
                raise ValueError(f"Source carrier lost, duplicated or modified in {name}")


def verify_carriers(book, draft, inspection, report):
    signatures = getattr(book, "_coverage", None)
    if not signatures:
        report.records.append(dict(kind="source_coverage", status="unknown", reason="independent"))
        return
    layouts = [r for r in report.records if r.get("kind") == "layout"]
    if tuple((r["page"], r["source_lines"]) for r in layouts) != book._source_pages:
        raise ValueError("Source ownership records changed after compilation")
    for row in layouts:
        ids = [i for block in row["coverage"] for i in block["lines"]]
        if Counter(ids + list(row["omitted"])) != Counter(range(row["source_lines"])):
            raise ValueError(f"Invalid source ownership on page {row['page']}")
    verify_archive(draft, inspection, signatures)
    report.records.append(dict(kind="source_coverage", status="verified", version=1,
                               scope="line_partition_and_final_carriers", signatures=signatures))


def overlaps(a, b):
    if a.page != b.page:
        return False
    if any(set(getattr(a, key)).intersection(getattr(b, key))
           for key in ("arrows", "graphics", "strokes")):
        return True
    for line in set(a.lines).intersection(b.lines):
        left = [s for s in a.spans if s[0] == line]
        right = [s for s in b.spans if s[0] == line]
        if not left or not right or any(i == j and x < v and u < y
                                       for _, i, x, y in left for _, j, u, v in right):
            return True
    return False


def resolve_candidates(proposals, report, *, protect=None):
    """Reject both sides of an unresolved collision, independent of iteration order."""
    unique = []
    for proposal in proposals:
        if proposal not in unique:
            unique.append(proposal)
    for proposal in unique:
        if any(p is not proposal and overlaps(proposal.claim, p.claim) for p in unique):
            if protect is not None:
                protect.update(proposal.fallback.lines)
            report.records.append(dict(kind="claim_conflict", page=proposal.claim.page,
                                       lines=proposal.claim.lines, rule=proposal.rule,
                                       owner=proposal.name, action="preserve_region"))
        else:
            yield proposal
