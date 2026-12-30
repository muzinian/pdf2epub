"""Synthetic checks at the PDF evidence, layout and EPUB resource boundaries."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from pdf2epub.api import Resource
from pdf2epub.domain import ConversionReport, GlyphStyle, Line, Link, RawDocument, Rect, TextFragment
from pdf2epub.epub.writer import link, write
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import STYLE, compile_document
from pdf2epub.print_layout import rule
from pdf2epub.processing import analyze, compose
from pdf2epub.verify import verify
from pdf2epub.visual import envelope
from test_paragraphs import paragraphs, row
from test_print_layout import build, page


def piece(text, x=10, y=20, size=10, width=5):
    face = GlyphStyle("Symbols", size, "math")
    return TextFragment(text, Rect(x, y, x+width, y+size), 0, size=size, styles=(face,)*len(text))


def line(*words):
    return Line(envelope(w.box for w in words), " ".join(w.text for w in words), 1, fragments=words)


def compilation(sheet):
    raw = RawDocument("Sample", "", (sheet,), ())
    report = ConversionReport()
    rules = prepare(raw, analyze(raw), b"schema=1")
    doc = compose(raw, rules, report)
    rules.match_crops(doc)
    return compile_document(doc, raw, lambda *args: b"crop", rules.resolution, report), report


class RecoveryTests(unittest.TestCase):
    def test_first_note_line_may_be_indented_but_a_new_note_is_not_a_continuation(self):
        ref = line(piece("See", 20, 60, width=25), piece("3", 48, 60, 4))
        first = line(piece("3", 32, 400, 4), piece("Explanation", 39, 400, width=235))
        second = line(piece("continued", 20, 410))
        third = line(piece("4", 32, 420, 4), piece("Next", 39, 420))
        target = Link(ref.fragments[1].box, "#p1", position=(35,400))
        body, _, _ = build(page([ref, first, replace(second, group=2), third], links=(target,)))
        note = body.find("{*}aside")
        self.assertIn("continued", "".join(note.itertext()))
        self.assertNotIn("Next", "".join(note.itertext()))

    def test_rule_requires_note_evidence_and_clear_center(self):
        bar = Rect(20,300,150,304)
        for top, allowed in [(303.6,True),(301,False)]:
            sheet = page([],links=(Link(Rect(21,top,40,310),"#p1"),))
            self.assertFalse(rule(bar,sheet,10))
            self.assertEqual(rule(bar,sheet,10,above_note=True),allowed)

    def test_reference_before_an_inset_does_not_start_a_list(self):
        markup, _ = paragraphs([row(10, "Apply condition"), row(22, "(2) here."),
                                row(42, "Diagram", group=2, left=45)])
        self.assertIn("condition (2) here.", markup[0])
        self.assertNotIn("marker", markup[0])
        markup, _ = paragraphs([row(10, "(1) Alpha."), row(22, "(2) Beta.")])
        self.assertIn("</span> Alpha.", markup[0])

    def test_styles_isolate_math_and_align_all_real_markers(self):
        self.assertNotIn(b"text-indent:-", STYLE)
        self.assertIn(b"p.item,p.hanging", STYLE)
        self.assertIn(b"math,.math,.operator{text-indent:0", STYLE)

    def test_font_is_an_explicit_css_resource_only(self):
        book, report = compilation(page([row(20,"A sentence.")]))
        self.assertFalse(book.resources)
        uri = book.add_resource(Resource("face", b"synthetic font bytes", "font/otf"))
        book.style += f'@font-face{{font-family:Demo;src:url({uri})}}'.encode()
        files = link(book, report)
        self.assertIn(b"url(fonts/face.otf)", files["style.css"])
        self.assertIn(b'media-type="font/otf"',files["package.opf"])
        with TemporaryDirectory() as directory:
            output = Path(directory)/"sample.epub"
            write(files,output)
            verify(output)
        book.cover = "face"
        with self.assertRaises(ValueError):
            link(book, report)
