import unittest

from pdf2epub.domain import ConversionReport, Line, Link, Page, Rect, RawDocument
from pdf2epub.epub.writer import link
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import compile_document
from pdf2epub.processing import compose, analyze


class DestinationTests(unittest.TestCase):
    def setUp(self):
        def lines(y):
            return (Line(Rect(10,y,80,y+10), f"Unit {y}", 0),
                    Line(Rect(160,y,175,y+10), "ii", 1))
        bounds = Rect(0,0,200,300)
        links = tuple(Link(lines(y)[0].box, "#p2", position=(10,y-4)) for y in (50,90))
        first = Page(1,"i",bounds,0,lines(50)+lines(90),links)
        second = Page(2,"ii",bounds,0,(lines(50)[0],lines(90)[0]),())
        self.raw = RawDocument("Example","",(first,second),((1,2,"Unit 50"),(2,2,"Unit 90")))
        self.report = ConversionReport()
        self.doc = compose(self.raw, prepare(self.raw, analyze(self.raw), b"schema=1"), self.report)

    def render(self):
        return link(compile_document(self.doc,self.raw,None,None,self.report),self.report)

    def test_two_bookmarks_and_body_entries_share_precise_destinations(self):
        files = self.render()
        for anchor in (b"b2-1", b"b2-2"):
            self.assertIn(b"p2.xhtml#"+anchor,files["nav.xhtml"])
            self.assertIn(b"p2.xhtml#"+anchor,files["p1.xhtml"])
        self.assertEqual(files["p1.xhtml"].count(b'>ii</span>'),2)
        self.assertNotIn(b">2</a>",files["p1.xhtml"])

    def test_omitted_or_duplicated_source_stops_compilation(self):
        blocks = self.doc.pages[1]
        blocks.append(blocks[0])
        with self.assertRaises(ValueError):
            self.render()
        del blocks[-2:]
        with self.assertRaises(ValueError):
            self.render()

    def test_damaged_text_even_with_complete_line_ids_is_rejected(self):
        self.doc.pages[1][0].text = "Missing source text"
        with self.assertRaisesRegex(ValueError, "fragment coverage"):
            self.render()

    def test_missing_bookmark_needs_matching_link_and_heading(self):
        from dataclasses import replace
        from pdf2epub.processing import navigation
        raw = replace(self.raw, outline=self.raw.outline[:1])
        self.assertEqual(navigation(raw, self.doc.pages), list(self.raw.outline[:1])+[(1,2,"Unit 90")])
        self.assertEqual(navigation(self.raw, self.doc.pages), list(self.raw.outline))

    def test_wrapped_contents_entry_needs_independent_outline_evidence(self):
        from dataclasses import replace
        head = Line(Rect(10, 36, 95, 46), "Extended", 0)
        page = replace(self.raw.pages[0], lines=(head,)+self.raw.pages[0].lines)
        raw = replace(self.raw, pages=(page,self.raw.pages[1]),
                      outline=((1,2,"Extended Unit 50"),self.raw.outline[1]))
        doc = compose(raw, prepare(raw, analyze(raw), b"schema=1"), self.report)
        self.assertEqual(doc.pages[1][0].text, "Extended Unit 50 ii")
        self.assertEqual(doc.pages[1][0].source.lines,(0,1,2))
