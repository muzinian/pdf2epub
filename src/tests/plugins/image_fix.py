"""Change only the first occurrence of a shared resource."""

from pdf2epub.api import Resource

id = "image_fix"
api_version = 2


def generate_config(context):
    return b"[illustration]\n"


def compile(context):
    book = context.compile_generic()
    image = book.find(page=1, image="i1")
    if image is not None:
        book.replace(image, Resource("replacement", context.render(1, dpi=144)))
    return book
