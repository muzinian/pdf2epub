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
    def test_mapping_stem_requires_symbol_face_and_arrow_in_same_run(self):
        for arrow, value in (("7→", "↦"), ("7−→", "⟼")):
            self.assertIn(value, markup(piece("u"), piece(arrow, 17), piece("v", 25)))
            ordinary = GlyphStyle("Digits", 10, "serif")
            number = replace(piece(arrow, 17), styles=(ordinary,)*len(arrow))
            self.assertIn("<mn>7</mn>", markup(piece("u"), number, piece("v", 25)))
        self.assertIn("<mn>7</mn>", markup(piece("7"), piece("→", 20), piece("w", 30)))

    def test_negation_requires_overlaid_glyphs(self):
        for op, result in (("=", "≠"), ("≡", "≢"), ("≅", "≇")):
            parts = (piece("p"), piece("̸", 18, width=0), piece(op, 18), piece("q", 25))
            self.assertIn(result, markup(*parts))
            self.assertNotIn(result, markup(parts[0], piece("̸", 12), *parts[2:]))

    def test_single_hat_and_sans_identifier(self):
        self.assertIn('stretchy="false">ˆ', markup(piece("û")))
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
