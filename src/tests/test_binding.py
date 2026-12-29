import unittest
from pdf2epub.api import Compilation, LogicalDocument, Reference, Symbol
from pdf2epub.domain import ConversionReport
from pdf2epub.epub.writer import link, resolve


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.book = Compilation("Book", "id")
        self.report = ConversionReport()
        self.doc = self.book.add_document(LogicalDocument.from_body(
            "main", '<h2 id="a">Item</h2><p><a href="#a">Local</a></p>'
                    '<p><a href="ref:">Body</a></p><p id="next">Next</p>'
        ))
        self.book.navigation.append(LogicalDocument.from_body("nav", '<a href="symbol:item">Nav</a>'))
        self.book.register_symbol(Symbol("item", "main", "a"))
        self.anchor = self.doc.root.getElementsByTagName("a")[1]
        self.book.add_reference(self.anchor, Reference(target="item"))

    def test_deleting_outgoing_link_unregisters_declaration(self):
        self.book.remove(self.anchor.parentNode)
        self.assertNotIn(self.anchor, self.book.references)
        link(self.book, self.report)

    def test_deleting_explicit_destination_stops_publication(self):
        self.book.remove(self.book.find(anchor="a"))
        with self.assertRaisesRegex(ValueError, "item"):
            link(self.book, self.report)

    def test_rebinding_updates_local_and_symbol_links_across_split(self):
        self.book.rebind("item", "main", "next")
        self.book.remove(self.book.find(anchor="a"))
        files = link(self.book, self.report, split_before={"main": {"next"}})
        self.assertEqual(files["main.xhtml"].count(b'main_2.xhtml#next'), 2)
        self.assertIn(b'main_2.xhtml#next', files["nav.xhtml"])

    def test_ambiguous_position_keeps_pdf_page(self):
        symbols = {name: Symbol(name, "doc", name, location=(2, 10, y))
                   for name, y in [("a", 10), ("b", 30)]}
        targets = {"page": "p", "a": "first", "b": "second"}
        def destination(y, manual=""):
            ref = Reference(manual=manual, pdf="page", position=(2,10,y), target="a")
            return resolve(ref, targets, {}, symbols, self.report)
        self.assertEqual(destination(20), "p")
        self.assertEqual(self.report.findings[0]["code"], "link.page_only")
        self.assertEqual(destination(30), "second")
        self.assertEqual(destination(30, "a"), "first")
