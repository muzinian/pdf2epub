"""Synthetic font, source and annotation evidence. No production book fixtures."""

from dataclasses import replace
from unittest import TestCase
from xml.etree import ElementTree as ET

from pdf2epub.api import CheckContext, GlyphStyle, Token, mathml, render_inline
from pdf2epub.domain import Block, ConversionReport, Line, Link, Page, RawDocument, Rect, Source, TextFragment
from pdf2epub.strokes import apply_strokes
from pdf2epub.typography import italic_fragments
from pdf2epub.visual import regions, script


def single(text, x=5, y=50, w=10, h=10):
    word = TextFragment(text, Rect(x, y, x+w, y+h), 0)
    return Line(word.box, text, 0, fragments=(word,))


def sheet(*lines, **kw):
    return Page(1, "1", Rect(0, 0, 200, 300), 0, lines, **kw)


class TypographyTests(TestCase):
    def test_style_aligned_within_word_and_font_registry_across_pages(self):
        fonts = {}
        empty = ET.fromstring('<page><fontspec id="4" size="10" family="ABC+MSBM10"/></page>')
        italic_fragments(sheet(links=()), empty, fonts)
        xml = ET.fromstring('<page width="200" height="300">'
                            '<text left="10" top="50" width="5" height="10" font="4">R</text></page>')
        word = italic_fragments(sheet(single("(R)", w=15), links=()), xml, fonts).lines[0].fragments[0]
        self.assertEqual(render_inline([("", word, "")]), '(<span class="math">ℝ</span>)')
        self.assertEqual(word.text, "(R)")
        self.assertEqual(render_inline([("", replace(word, styles=()), "")]), "(R)")

    def test_script_is_not_inferred_from_a_double_struck_baseline(self):
        word = TextFragment("R", Rect(12,55,18,60), 1, styles=(GlyphStyle("MSBM10",10,"ams"),))
        self.assertFalse(script(word, single("word")))

    def test_mathml_escapes_preserves_operators_and_rejects_orphan_scripts(self):
        self.assertIsNone(mathml([Token("2", script="sup")]))
        root = ET.fromstring(mathml([Token("u"),Token("3",script="sub"),Token("<"),Token("v")]))
        self.assertIsNotNone(root.find(".//{*}msub"))
        self.assertEqual("".join(root.itertext()), "u3<v")

    def test_short_rule_above_one_digit_recovers_only_that_digit(self):
        page = sheet(single("(6,", w=15), links=(), strokes=(Rect(10,51,15,51),))
        word = apply_strokes(page, ConversionReport()).lines[0].fragments[0]
        self.assertEqual(word.overlines, (1,))
        markup = render_inline([("", word, "")])
        self.assertIn("overline", markup)
        alone = replace(word, text="6", overlines=(0,))
        self.assertIn("<mover", render_inline([("", alone, "")]))
        plain = replace(page, strokes=(Rect(5,50,81,50),))
        self.assertFalse(apply_strokes(plain, ConversionReport()).lines[0].fragments[0].overlines)


class FlowTests(TestCase):
    def test_end_symbol_is_not_a_second_column(self):
        a = single("Done.", w=90)
        b = single("△", x=170)
        doc = sheet(a,b,links=())
        block, = regions(doc, (), ())
        self.assertEqual(block.end_mark, "△")
        self.assertEqual(regions(sheet(a,single("42",x=170),links=()), (), ())[0].kind,"image")

    def test_vector_box_requires_four_sides_and_a_prose_ending(self):
        strokes = (Rect(170,51,170,58),Rect(177,51,177,58),Rect(170,51,177,51),Rect(170,58,177,58))
        for text, paths, valid in (("Done.",strokes,True),("Text",strokes,False),
                                   ("Done.",strokes[:-1],False)):
            doc = sheet(single(text,w=120), strokes=paths, links=(), graphics=(Rect(168,49,179,60),))
            blocks = regions(apply_strokes(doc,ConversionReport()), (), ())
            self.assertEqual(any(b.kind=="image" for b in blocks), not valid)
            self.assertEqual(blocks[0].end_mark, "□" if valid else "")

    def test_small_double_struck_subscript_remains_a_subscript(self):
        word = TextFragment("R", Rect(12,55,18,60), 1, size=7, styles=(GlyphStyle("MSBM7",7,"ams"),))
        other = TextFragment("a", Rect(5,50,11,60), 0, size=10)
        self.assertEqual(script(word, replace(single("a"), fragments=(other,word))),"sub")
