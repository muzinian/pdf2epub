"""Synthetic evidence for atomic math, residual ink and labelled derivations."""

from dataclasses import replace
from unittest import TestCase
from xml.etree import ElementTree as ET

from pdf2epub.api import LogicalDocument, Token, mathml
from pdf2epub.domain import ConversionReport, Link, Rect
from pdf2epub.formula_rows import overlay
from pdf2epub.math_spans import whole_crops
from pdf2epub.mathematics import render_inline
from pdf2epub.plugins.generic.markup import align_derivations
from pdf2epub.reconstruction import reconstruct_page
from pdf2epub.reflow import has_arrow_label
from pdf2epub.strokes import apply_strokes
from test_reconstruction import line, piece, page


class ExpressionTests(TestCase):
    def test_array_preserves_scripts_fractions_and_arrow_direction(self):
        base = Token("r")
        lower = Token("i", children=(Token("i"),), script="sub", explicit=True)
        upper = replace(lower, value="m", children=(Token("m"),), script="sup")
        ratio = Token("p/q", fraction=((Token("p"),), (Token("q"),)))
        arrow = Token("←", below=(Token("s"),))
        rows = (((base, lower, upper), (arrow,)), ((), (ratio,)))
        table = Token("table", rows=rows)
        root = ET.fromstring(mathml((table,)))
        self.assertEqual(len(root.findall(".//{*}mtd")), 4)
        self.assertIsNotNone(root.find(".//{*}msubsup"))
        self.assertIsNotNone(root.find(".//{*}mfrac"))
        self.assertEqual(root.find(".//{*}munder/{*}mo").text, "←")
        self.assertIn("←[s]", root.get("alttext"))
        self.assertTrue(has_arrow_label((table,)))
        with self.assertRaises(ValueError):
            mathml((replace(table, rows=(rows[0], ((),))),))

    def test_distinct_prose_and_one_fallback_for_all_operands(self):
        sign = replace(piece("?", 16), inline_crop=Rect(16, 19, 21, 30))
        source = line(piece("a"), sign, piece("z", 22), replace(piece("done", 33), styles=()))
        out = whole_crops(source, page([source]), ConversionReport())
        self.assertEqual([w.text for w in out.fragments], ["a ? z", "done"])
        self.assertEqual(out.fragments[0].inline_crop, Rect(10, 19, 27, 30))
        link = Link(source.fragments[0].box, "#p2")
        protected = replace(page([source]), links=(link,))
        self.assertTrue(whole_crops(source, protected, ConversionReport()).math_crop)

    def test_matching_operator_position_in_a_joined_token(self):
        sign = piece("∼", 5, 18)
        self.assertEqual(overlay(sign, piece("=1", 5, 20, width=11), 10), "≅1")
        self.assertIsNone(overlay(sign, piece("=1", 15, 20, width=11), 10))

    def test_slash_inside_membership_must_overlap(self):
        base = line(piece("R", 2), piece("∈", 12, width=8))
        for x, expected in ((13, True), (21, False)):
            rhs = line(piece("/", x, width=6), piece("S", 30))
            result = reconstruct_page(page([base, rhs]), 10, ConversionReport())
            self.assertEqual(any("∉" in l.text for l in result.lines), expected)

    def test_nested_bars_and_underline(self):
        row = line(piece("b", 10), piece("z", 16), piece("c", 25))
        source = replace(page([row]), strokes=(Rect(10, 19, 21, 19), Rect(10, 20, 15, 20),
                                               Rect(25, 30, 30, 30)))
        rebuilt = apply_strokes(source, ConversionReport())
        result = render_inline([("", w, "") for w in rebuilt.lines[0].fragments])
        self.assertEqual(result.count("<mover"), 2)
        self.assertIn("<munder", result)
        self.assertIn("<mrow><mover", result)

    def test_derivation_preserves_linked_reason_and_skips_unrelated_break(self):
        first = mathml(tuple(map(Token, "q=r")))
        rest = mathml(tuple(map(Token, "=s")))
        doc = LogicalDocument.from_body("p", '<p class="item"><span class="marker">(a)</span>'
            + first + ' (see <a href="#rule">rule)</a></p><p>' + rest + ' (again)</p><p>'
            + rest + ' unrelated</p>')
        anchor = doc.root.getElementsByTagName("a")[0]
        align_derivations(doc)
        self.assertEqual(len(doc.root.getElementsByTagName("mphantom")), 1)
        self.assertIs(doc.root.getElementsByTagName("a")[0], anchor)
        self.assertEqual(doc.root.getElementsByTagName("p")[-1].parentNode.nodeName, "body")
