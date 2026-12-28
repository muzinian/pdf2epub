"""Two logical sections, independent of the generic compiler."""

from pdf2epub.api import Compilation, LogicalDocument, Reference, Symbol

id = "independent"
api_version = 2


def generate_config(context):
    return b"schema=1\n"


def compile(context):
    book = Compilation("Example", "urn:example:two", "en")
    intro = book.add_document(LogicalDocument.from_body("intro", '<p id="p1"><a>Next</a></p>'))
    end = book.add_document(
        LogicalDocument.from_body("end", '<p id="p2">Second</p><p id="p3"><a>Back</a></p>')
    )
    book.register_symbol(Symbol("start", intro.id, "p1"))
    book.register_symbol(Symbol("finish", end.id, "p3"))
    for doc, target in [(intro, "finish"), (end, "start")]:
        (anchor,) = doc.root.getElementsByTagName("a")
        book.add_reference(anchor, Reference(target=target, required=True))
    book.navigation.append(
        LogicalDocument.from_body(
            "nav",
            '<nav epub:type="toc"><ol><li><a href="symbol:start">Start</a></li>'
            '<li><a href="symbol:finish">End</a></li></ol></nav>',
        )
    )
    return book
