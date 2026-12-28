"""A confirmed manual correction outranks an otherwise valid PDF destination."""

from pdf2epub.api import Reference

id = "link_fix"
api_version = 2


def generate_config(context):
    return b"schema=1\n"


def compile(context):
    book = context.compile_generic()
    label = book.find(page=1, text="See chapter")
    if label is not None:
        book.add_reference(label.parentNode, Reference(manual="p3", pdf="p2", required=True))
    return book
