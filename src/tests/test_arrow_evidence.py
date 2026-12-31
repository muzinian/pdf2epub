"""Arrow structure needs matching geometry and unambiguous labels."""

from dataclasses import replace
import unittest

from pdf2epub.domain import ConversionReport, Link, Rect
from pdf2epub.reconstruction import reconstruct_page
from test_print_layout import build, page
from test_reconstruction import line, piece


def recover(sheet, **options):
    from pdf2epub.api import ReflowProfile
    return reconstruct_page(sheet, 10, ConversionReport(), ReflowProfile(**options))


class ArrowTests(unittest.TestCase):
    def test_unknown_node_and_separate_arrow_subscript(self):
        box = Rect(28,20,74,28)
        center = replace(piece("?",48,19), styles=())
        nodes = [line(piece("U",20,19)), line(center), line(piece("W",77,19))]
        axes = ((Rect(30,24,45,24),"←"), (Rect(56,24,72,24),"→"))
        labels = [line(piece("p",34,15,6,4)), line(piece("3",38,18,4,3))]
        sheet = replace(page(nodes+labels, graphics=(box,)), arrows=axes)
        body, _, _ = build(recover(sheet))
        self.assertEqual("".join(body.find(".//{*}math").itertext()).rstrip("."), "U←p3?→W")
        self.assertIsNotNone(body.find(".//{*}mover//{*}msub"))
        for other in (replace(sheet, arrows=axes[:1]),
                      replace(sheet, links=(Link(labels[1].box,"#p1"),))):
            self.assertFalse(any(w.expression for l in recover(other).lines for w in l.fragments))

    def test_parallel_pair_needs_two_distinct_labels_and_matching_shafts(self):
        box = Rect(28, 19, 74, 30)
        nodes = [line(piece("U",20)), line(piece("V",48)), line(piece("W",77))]
        labels = [line(piece("p",35,15,6)), line(piece("r",62,14,6)), line(piece("s",62,28,6))]
        axes = ((Rect(30,25,45,25),"→"), (Rect(56,23,72,23),"→"), (Rect(56,27,72,27),"→"))
        sheet = replace(page(nodes + labels, graphics=(box,)), arrows=axes)
        def recognize(a, b, scale):
            if a[0].left == b[0].left and a[1] == b[1]:
                return "⇉"

        self.assertEqual(recover(sheet).graphics, (box,))
        body, _, _ = build(recover(sheet, pair_symbol=recognize))
        pair = body.find(".//{*}munderover")
        self.assertEqual([e.text for e in pair], ["⇉","s","r"])
        self.assertEqual("".join(body.find(".//{*}math").itertext()), "U→pV⇉srW")
        for other in (replace(sheet, lines=sheet.lines[:-1]),
                      replace(sheet, arrows=axes[:-1]+((axes[-1][0],"←"),)),
                      replace(sheet, links=(Link(labels[-1].box, "#p1"),)),
                      replace(sheet, arrows=axes[:-1]+((Rect(57,27,72,27),"→"),))):
            self.assertEqual(recover(other, pair_symbol=recognize).graphics, (box,))

    def test_prefix_vector_requires_math_style_and_an_unambiguous_base(self):
        from pdf2epub.api import render_inline
        def markup(word):
            return render_inline([("", word, "")])
        self.assertIn('<mover accent="true"><mi>u</mi><mo>→</mo>', markup(piece("⃗u")))
        self.assertNotIn("mover", markup(replace(piece("⃗u"), styles=())))
        self.assertNotIn("mover", markup(piece("⃗uv")))
        self.assertIn("<mi>v</mi><mo>→</mo>", markup(piece("v⃗")))

    def test_over_arrow_requires_a_shaft_and_matching_ink(self):
        bar = line(piece("−",30,13,9,8))
        head = line(piece("→",32,13,9,9))
        body = line(piece("Thus",3,width=23), piece("q",30,20), piece("p",36,20), piece(".",43))
        original = page([bar, head, body])
        shaft = Rect(30,17,41,17)
        sheet = replace(original, arrows=((shaft,"→"),))
        result = recover(sheet)
        self.assertEqual([l.absorbed_by for l in result.lines], [2,2,None])
        expr = result.lines[2].fragments[1].expression[0]
        self.assertEqual([t.value for t in expr.children], ["q","p"])
        self.assertEqual(expr.accent, "⃗")
        for other in (original, replace(sheet, arrows=((shaft,"←"),)),
                      replace(sheet, links=(Link(head.box,"#p1"),)),
                      replace(sheet, lines=(bar, head, replace(body, group=3)))):
            self.assertFalse(any(w.expression for l in recover(other).lines for w in l.fragments))
