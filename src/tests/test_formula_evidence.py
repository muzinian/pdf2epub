"""Symbol shapes and numeric stacks from synthetic page evidence."""

from dataclasses import replace
import unittest

from pdf2epub.domain import ConversionReport, GlyphStyle, Rect
from pdf2epub.mathematics import render_inline
from pdf2epub.strokes import apply_strokes
from pdf2epub.typography import aligned
from test_print_layout import page
from test_reconstruction import piece, line


def markup(*parts):
    return render_inline([(" " if i else "", p, "") for i, p in enumerate(parts)])


class EvidenceTests(unittest.TestCase):
    def test_digit_is_not_an_arrow_stem_even_in_symbol_fonts(self):
        for name in ("Example Math Symbols", "CMSY10", "Digits"):
            face = GlyphStyle(name, 10, "math" if name != "Digits" else "serif")
            for text in ("7→8", "7−→8", "17→3"):
                for segments in ((text,), tuple(text)):
                    parts = [replace(piece(v, 10+6*i), styles=(face,)*len(v))
                             for i,v in enumerate(segments)]
                    result = markup(*parts)
                    self.assertNotIn("↦", result)
                    self.assertNotIn("⟼", result)
                    self.assertIn("7", result)

    def test_negation_requires_overlaid_glyphs(self):
        for op, result in (("=", "≠"), ("≡", "≢"), ("≅", "≇")):
            parts = (piece("p"), piece("̸", 18, width=0), piece(op, 18), piece("q", 25))
            self.assertIn(result, markup(*parts))
            self.assertNotIn(result, markup(parts[0], piece("̸", 12), *parts[2:]))

    def test_single_hat_and_sans_identifier(self):
        self.assertIn('stretchy="true" style="font-size:65%">^', markup(piece("û")))
        face = GlyphStyle("Sans", 10, "sans")
        name = replace(piece("K"), styles=(face,))
        result = markup(name, piece("=", 20), piece("K", 30))
        self.assertIn('mathvariant="sans-serif"', result)
        self.assertIn('<mi>K</mi>', result)

    def test_numeric_stack_needs_both_order_and_stroke(self):
        face = GlyphStyle("Digits", 6, "serif")
        top, bottom = piece("3", 20, 24, 6), piece("8", 20, 32, 6)
        joined = line(piece("38", 20, 24, 14))
        stack = aligned(joined, [(top.box, "3", face), (bottom.box, "8", face)])
        bar = Rect(20, 31, 25, 31)
        for original in (line(bottom, top), stack):
            for strokes in ((), (bar,)):
                sheet = apply_strokes(replace(page([original]), strokes=strokes), ConversionReport())
                result = markup(*sheet.lines[0].fragments)
                self.assertEqual("<mfrac><mn>3</mn><mn>8</mn></mfrac>" in result, bool(strokes))
        ambiguous = apply_strokes(replace(page([joined]), strokes=(bar,)), ConversionReport())
        self.assertNotIn("mfrac", markup(*ambiguous.lines[0].fragments))

    def test_label_not_absorbed_by_equation(self):
        result = markup(piece("14."), piece("u", 25), piece("=", 35), piece("v", 45))
        self.assertNotIn('alttext="14.', result)
        self.assertIn('alttext="u = v"', result)

    def test_flat_delimiters_do_not_reserve_stretch_width(self):
        from pdf2epub.api import Token, mathml
        for a, b in ["⟨⟩", "()", "[]"]:
            row = [Token(a), Token("q"), Token(b)]
            self.assertEqual(mathml(row).count('stretchy="false"'), 2)
            for script in ("sup", "sub"):
                indexed = row + [Token("p", script=script)]
                self.assertEqual(mathml(indexed).count('stretchy="false"'), 2)
            for tall in (Token("u", accent="̂"),
                         Token("r", fraction=("3", "5"))):
                self.assertNotIn('stretchy="false"', mathml(row[:2]+[tall, row[2]]))

    def test_lowered_relation_label_must_touch_the_operator(self):
        for x, expected in ((25, True), (30, False)):
            word = replace(piece("def", x, 25, 6), styles=())
            result = render_inline([("",piece("q"),""), (" ",piece("=",20),""),
                                    ("",word,"sub"), (" ",piece("p",40),"")])
            self.assertEqual("<msub><mo>=</mo>" in result, expected)
