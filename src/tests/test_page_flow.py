import unittest

from pdf2epub.domain import ConversionReport, Line, Link, Page, Rect, RawDocument
from pdf2epub.epub.writer import link
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import compile_document
from pdf2epub.processing import analyze, compose


def page(n, text="", top=10, links=()):
    lines = (Line(Rect(10,top,180,top+10),text,1),) if text else ()
    return Page(n,str(n),Rect(0,0,200,200),0,lines,links,white=not lines)


def build(pages, outline=()):
    raw = RawDocument("Demo","",pages,outline)
    report = ConversionReport()
    doc = compose(raw,prepare(raw,analyze(raw),b"schema=1"),report)
    book = compile_document(doc,raw,None,None,report)
    return link(book,report)


class PageFlowTests(unittest.TestCase):
    def test_confirmed_word_continuation_keeps_page_marker_inside_paragraph(self):
        files = build((page(1,"An inter-",180),page(2,"esting example.")))
        self.assertIn(b'inter-<span', files['p1.xhtml'])
        self.assertIn(b'id="p2"', files['p1.xhtml'])
        self.assertIn(b'</span>esting example.', files['p1.xhtml'])
        self.assertIn(b'p1.xhtml#p2',files['nav.xhtml'])

    def test_new_chapter_does_not_join(self):
        files = build((page(1,"An inter-",180),page(2,"esting example.")),((1,2,"esting example."),))
        self.assertIn('p2.xhtml',files)

    def test_consecutive_blank_pages_retain_incoming_links_and_spine(self):
        source = page(2,"Read here",links=(Link(Rect(10,10,180,20),"#p3"),))
        files = build((page(1),source,page(3),page(4)), ((1,4,"End"),))
        self.assertIn(b'p3.xhtml#p3',files['p2.xhtml'])
        self.assertIn(b'p4.xhtml#p4',files['nav.xhtml'])
        for n in (1,3,4):
            body = files[f'p{n}.xhtml'].split(b'<body>')[1]
            self.assertEqual(body.count(b'<span '),1)
            self.assertNotIn(b'<p>',body)
            self.assertNotIn(b'<img',body)
        self.assertEqual(files["package.opf"].count(b'<itemref '),4)
