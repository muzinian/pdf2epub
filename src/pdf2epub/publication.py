"""Logical XML documents. File allocation and reference resolution happen later."""

import re
from dataclasses import dataclass, field, replace
from html import escape
from xml.dom import Node, minidom

from .domain import Diagnostic
from .ownership import before_correction, after_correction

XHTML = "http://www.w3.org/1999/xhtml"
EPUB = "http://www.idpf.org/2007/ops"


@dataclass(frozen=True)
class Symbol:
    name: str
    document: str
    anchor: str
    aliases: tuple[str, ...] = ()
    # Physical page, x, y in visible PDF points.
    location: tuple | None = None


@dataclass(frozen=True)
class Reference:
    target: str = ""
    alias: str = ""
    pdf: str = ""
    manual: str = ""
    fallback: str = ""
    required: bool = False
    position: tuple | None = None
    source_page: int | None = None


@dataclass(frozen=True)
class Resource:
    id: str
    data: bytes
    mime: str = "image/png"


def identifier(key):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise ValueError(f"Invalid logical ID: {key}")
    return key


@dataclass
class LogicalDocument:
    id: str
    root: minidom.Element

    @classmethod
    def parse(cls, key, markup):
        if re.search(r"<!ENTITY|<!DOCTYPE(?! html>)", markup, re.I):
            raise ValueError("Unsupported XML declarations")
        return cls(identifier(key), minidom.parseString(markup).documentElement)

    @classmethod
    def from_body(cls, key, body, title="", language="und"):
        lang = escape(language)
        return cls.parse(
            key,
            f'<html xmlns="{XHTML}" xmlns:epub="{EPUB}" lang="{lang}" xml:lang="{lang}">'
            f'<head><title>{escape(title)}</title><link rel="stylesheet" type="text/css" '
            f'href="sheet:main"/></head><body>{body}</body></html>',
        )


@dataclass
class Compilation:
    title: str
    uid: str
    language: str = "und"
    authors: tuple = ()
    publisher: str = ""
    documents: list = field(default_factory=list)
    navigation: list = field(default_factory=list)
    resources: dict = field(default_factory=dict)
    symbols: dict = field(default_factory=dict)
    references: dict = field(default_factory=dict)
    style: bytes = b""
    cover: str = ""
    records: list = field(default_factory=list)
    diagnostics: list = field(default_factory=list)
    redirects: dict[str, str] = field(default_factory=dict)

    def add_document(self, document):
        if any(d.id == document.id for d in self.documents):
            raise ValueError("Duplicate document: " + document.id)
        self.documents.append(document)
        return document

    def register_symbol(self, symbol):
        if symbol.name in self.symbols:
            raise ValueError("Duplicate symbol: " + symbol.name)
        self.symbols[symbol.name] = symbol

    def rebind(self, name: str, document: str, anchor: str):
        """Move a logical destination. Retain its old local fragment until linking."""
        symbol = self.symbols[name]
        old = f"{symbol.document}#{symbol.anchor}"
        new = f"{document}#{anchor}"
        if old == new:
            return
        if new in self.redirects or old in self.redirects:
            raise ValueError(f"Conflicting anchor redirection {old} -> {new}")
        self.redirects[old] = new
        for key, current in self.symbols.items():
            if (current.document, current.anchor) == (symbol.document, symbol.anchor):
                self.symbols[key] = replace(current, document=document, anchor=anchor)

    def add_resource(self, resource):
        key = identifier(resource.id)
        if key in self.resources and self.resources[key] != resource:
            raise ValueError("Conflicting resource: " + key)
        self.resources[key] = resource
        return "resource:" + key

    def add_reference(self, node, ref):
        self.references[node] = ref
        node.setAttribute("href", "ref:")

    def find(self, *, page=None, text=None, anchor=None, image=None):
        """Return exactly one match. Never use reading-order guessing for edits."""
        hits = []
        current = None
        for doc in self.documents:
            for el in doc.root.getElementsByTagName("body")[0].getElementsByTagName("*"):
                key = el.getAttribute("id")
                if re.fullmatch(r"p[0-9]+", key):
                    current = int(key[1:])
                if page is not None and current != page:
                    continue
                if anchor is not None and key != anchor:
                    continue
                if image is not None and el.getAttribute("src") != "resource:" + image:
                    continue
                if text is not None:
                    hits.extend(
                        c for c in el.childNodes if c.nodeType == Node.TEXT_NODE and c.data == text
                    )
                else:
                    hits.append(el)
        if len(hits) != 1:
            self.diagnostics.append(
                Diagnostic("edit.target_count", "Expected one correction target", page,
                           degraded=True, action="keep original",
                           details={"matches": len(hits), "anchor": anchor, "image": image}).record()
            )
            return None
        if getattr(self, "_coverage", None):
            self.__dict__.setdefault("_matched", set()).add(hits[0])
        return hits[0]

    def replace(self, node, value):
        if node is None:
            return
        if node is value:
            return
        before_correction(self, node)
        if node.nodeType == Node.TEXT_NODE:
            if not isinstance(value, str) or not value:
                raise ValueError("Expected replacement text")
            node.data = value
        elif node.localName == "img" and isinstance(value, Resource):
            node.setAttribute("src", self.add_resource(value))
        else:
            if node.hasAttribute("id") and node.getAttribute("id") != value.getAttribute("id"):
                document = next(doc for doc in self.documents + self.navigation
                                if doc.root.ownerDocument is node.ownerDocument)
                old = document.id + "#" + node.getAttribute("id")
                if old not in self.redirects:
                    raise ValueError("Preserve or explicitly remap the target ID")
            node.parentNode.replaceChild(value, node)
            self._forget_outgoing(node)
        after_correction(self)

    def insert(self, before, node):
        before.parentNode.insertBefore(node, before)

    def remove(self, node):
        node.parentNode.removeChild(node)
        self._forget_outgoing(node)

    def _forget_outgoing(self, node):
        self.references.pop(node, None)
        if node.nodeType == Node.ELEMENT_NODE:
            for child in node.getElementsByTagName("*"):
                self.references.pop(child, None)
