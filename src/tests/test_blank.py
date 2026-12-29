import unittest
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from pdf2epub import passes
from pdf2epub.domain import ConversionReport, Page, Rect
from pdf2epub.processing import layout


class BlankTests(unittest.TestCase):
    def test_only_confirmed_white_noninteractive_pages_are_empty(self):
        for white, interactive, expected in [(True, False, []), (False, False, ["image"]),
                                               (True, True, ["image"]), (None, False, ["image"])]:
            page = Page(1, "i", Rect(0, 0, 80, 80), 0, (), (), white=white, interactive=interactive)
            report = ConversionReport()
            self.assertEqual([b.kind for b in layout(page, report)], expected)
            self.assertEqual(bool(report.records), not expected)

    def test_standalone_check_requires_blank_evidence_and_label(self):
        doc = ET.fromstring('<html xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                            '<span epub:type="pagebreak" id="p1" title="i" role="doc-pagebreak" aria-label="i"/>'
                            '</body></html>')
        ctx = SimpleNamespace(inspection=({"p":doc}, ["p"], [1]), records=())
        self.assertTrue(list(passes.text(ctx)))
        ctx.records = (dict(kind="blank_page", page=1, label="i", proof="white"),)
        self.assertFalse(list(passes.text(ctx)))
        doc.find("body/span").set("title", "ii")
        self.assertTrue(list(passes.text(ctx)))
