import unittest
from dataclasses import replace
from xml.etree import ElementTree as ET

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
        rows = ET.fromstring(files["p1.xhtml"]).findall('.//{*}p[@class="contents"]')
        self.assertEqual(["".join(row.itertext()) for row in rows], ["Unit 50", "Unit 90"])
        self.assertEqual([r["printed_label"] for r in self.report.records
                          if r.get("kind") == "contents"], ["ii", "ii"])
        nav = ET.fromstring(files["nav.xhtml"])
        pages = nav.find('.//{*}nav[@{http://www.idpf.org/2007/ops}type="page-list"]')
        self.assertEqual(pages.get("hidden"), "hidden")
        self.assertEqual([(a.text, a.get("href")) for a in pages.findall(".//{*}a")],
                         [("i", "p1.xhtml#p1"), ("ii", "p2.xhtml#p2")])

    def change_contents(self, **changes):
        first, second = self.raw.pages
        self.raw = replace(self.raw, pages=(replace(first, **changes), second))
        self.doc = compose(self.raw, prepare(self.raw, analyze(self.raw), b"schema=1"), self.report)
        return ET.fromstring(self.render()["p1.xhtml"]).findall('.//{*}p[@class="contents"]')

    def test_folio_links_move_to_titles_and_keep_annotation_sources(self):
        page = self.raw.pages[0]
        links = tuple(replace(link, box=page.lines[2*i+1].box) for i, link in enumerate(page.links))
        rows = self.change_contents(links=(page.links[0], *links))
        self.assertEqual([(a.text, a.get("href")) for row in rows for a in row.findall("{*}a")],
                         [("Unit 50", "p2.xhtml#b2-1"), ("Unit 90", "p2.xhtml#b2-2")])
        records = [r for r in self.report.records if r.get("kind") == "annotation"]
        self.assertEqual([r["status"] for r in records], ["bound", "merged", "bound"])
        self.assertEqual([r["carriers"] for r in records], [[(0, 0)], [(0, 0)], [(1, 0)]])

    def test_matching_bookmark_and_page_label_can_fill_missing_links(self):
        rows = self.change_contents(links=())
        self.assertEqual([row.find("{*}a").get("href") for row in rows],
                         ["p2.xhtml#b2-1", "p2.xhtml#b2-2"])
        self.assertFalse(any(r.get("kind") == "annotation" for r in self.report.records))

    def test_ambiguous_page_labels_and_titles_keep_the_original_text(self):
        first, second = self.raw.pages
        third = replace(second, number=3)
        self.raw = replace(self.raw, pages=(replace(first, links=()), second, third),
                           outline=(*self.raw.outline, (1, 3, "Unit 50")))
        self.doc = compose(self.raw, prepare(self.raw, analyze(self.raw), b"schema=1"), self.report)
        rows = ET.fromstring(self.render()["p1.xhtml"]).findall('.//{*}p[@class="contents"]')
        self.assertEqual(rows[0].text, "Unit 50 ii")
        self.assertIsNone(rows[0].find("{*}a"))
        self.assertEqual(rows[1].find("{*}a").text, "Unit 90")

    def test_conflicting_label_destination_preserves_both_links(self):
        page = self.raw.pages[0]
        conflict = replace(page.links[1], box=page.lines[1].box)
        rows = self.change_contents(links=(*page.links, conflict))
        self.assertEqual([(a.text, a.get("href")) for a in rows[0].findall("{*}a")],
                         [("Unit 50", "p2.xhtml#b2-1"), ("ii", "p2.xhtml#b2-2")])

    def test_title_ending_in_a_number_is_not_truncated(self):
        lines = tuple(replace(line, text="Unit" if i % 2 == 0 else str(50+40*(i//2)))
                      for i, line in enumerate(self.raw.pages[0].lines))
        rows = self.change_contents(lines=lines)
        self.assertEqual(["".join(row.itertext()) for row in rows], ["Unit 50", "Unit 90"])
        self.assertFalse(any(r.get("kind") == "contents" for r in self.report.records))

    def test_separate_arabic_folios_without_bookmarks_keep_pdf_destinations(self):
        first, second = self.raw.pages
        self.raw = replace(self.raw, pages=(first, replace(second, label="7")), outline=())
        lines = tuple(replace(line, text="7") if i % 2 else line
                      for i, line in enumerate(first.lines))
        links = tuple(replace(link, position=(12, line.box.top + 2))
                      for link, line in zip(first.links, second.lines, strict=True))
        rows = self.change_contents(lines=lines, links=links)
        self.assertEqual(["".join(row.itertext()) for row in rows], ["Unit 50", "Unit 90"])
        self.assertEqual([row.find("{*}a").get("href") for row in rows],
                         ["p2.xhtml#b2-1", "p2.xhtml#b2-2"])

    def test_index_numbers_survive_even_if_they_align_and_link_to_matching_labels(self):
        first, second = self.raw.pages
        self.raw = replace(self.raw, pages=(first, replace(second, label="7")), outline=())
        lines = tuple(replace(line, text="7" if i % 2 else line.text + ",")
                      for i, line in enumerate(first.lines))
        links = tuple(replace(link, box=lines[i*2+1].box) for i, link in enumerate(first.links))
        rows = self.change_contents(lines=lines, links=links)
        self.assertEqual(["".join(row.itertext()) for row in rows], ["Unit 50, 7", "Unit 90, 7"])
        self.assertTrue(all(row.find("{*}a").text == "7" for row in rows))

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
        from pdf2epub.processing import navigation
        raw = replace(self.raw, outline=self.raw.outline[:1])
        self.assertEqual(navigation(raw, self.doc.pages), list(self.raw.outline[:1])+[(1,2,"Unit 90")])
        self.assertEqual(navigation(self.raw, self.doc.pages), list(self.raw.outline))

    def test_wrapped_contents_entry_needs_independent_outline_evidence(self):
        head = Line(Rect(10, 36, 95, 46), "Extended", 0)
        page = replace(self.raw.pages[0], lines=(head,)+self.raw.pages[0].lines)
        raw = replace(self.raw, pages=(page,self.raw.pages[1]),
                      outline=((1,2,"Extended Unit 50"),self.raw.outline[1]))
        doc = compose(raw, prepare(raw, analyze(raw), b"schema=1"), self.report)
        self.assertEqual(doc.pages[1][0].text, "Extended Unit 50 ii")
        self.assertEqual(doc.pages[1][0].source.lines,(0,1,2))
