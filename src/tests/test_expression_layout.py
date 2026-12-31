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
from pdf2epub.strokes import apply_strokes, terminal_box
from pdf2epub.visual import contents_rows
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

    def test_note_after_stacked_relation_uses_local_baseline(self):
        from pdf2epub.visual import script
        marker = piece("2", 20, 21, 5)
        source = line(piece("∼", 4, 18), piece("=", 4), piece(".", 15), marker)
        self.assertEqual(script(marker, source), "sup")
        baseline = piece("2", 20, 20, 10)
        self.assertEqual(script(baseline, line(*source.fragments[:-1], baseline)), "")

    def test_square_uses_ink_not_padding_to_check_link_collisions(self):
        text = line(piece("end.", 10))
        source = page([text])
        x = source.bounds.right - 15
        box = Rect(x-2, 19, x+8, 29)
        strokes = (Rect(x,21,x+6,21), Rect(x,27,x+6,27), Rect(x,21,x,27), Rect(x+6,21,x+6,27))
        for y, expected in ((20, 0), (24, None)):
            source = replace(source, strokes=strokes, links=(Link(Rect(x,17,x+3,y), "#p2"),))
            self.assertEqual(terminal_box(source, box), expected)

    def test_linked_index_numbers_do_not_create_a_contents_section(self):
        rows = [line(piece("name,", 10, y), piece("10", 80, y)) for y in (20, 40)]
        links = tuple(Link(l.fragments[-1].box, "#p10") for l in rows)
        self.assertFalse(contents_rows(replace(page(rows), links=links), [(0,), (1,)], set()))
