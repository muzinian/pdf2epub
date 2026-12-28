"""Two logical sections, independent of the generic compiler."""

from pdf2epub.api import Compilation, LogicalDocument, Symbol

id = "independent"
api_version = 2


def generate_config(context):
    return b"schema=1\n"


def compile(context):
    book = Compilation("Example", "urn:example:two", "en")
    book.add_document(
        LogicalDocument.from_body("intro", '<p id="p1"><a href="symbol:end">Next</a></p>')
    )
    book.add_document(LogicalDocument.from_body("end", '<p id="p2">Second</p><p id="p3">Last</p>'))
    book.register_symbol(Symbol("end", "end", "p3"))
    book.navigation.append(
        LogicalDocument.from_body(
            "nav",
            '<nav epub:type="toc"><ol><li><a href="symbol:intro#p1">Start</a></li></ol></nav>',
        )
    )
    return book
