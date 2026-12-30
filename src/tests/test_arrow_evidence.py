"""Arrow structure needs matching geometry and unambiguous labels."""

from dataclasses import replace
import unittest

from pdf2epub.domain import ConversionReport, Link, Rect
from pdf2epub.reconstruction import reconstruct_page
from test_print_layout import build, page
from test_reconstruction import line, piece


def recover(sheet):
    return reconstruct_page(sheet, 10, ConversionReport())


class ArrowTests(unittest.TestCase):
    def test_parallel_pair_needs_two_distinct_labels_and_matching_shafts(self):
        box = Rect(28, 19, 74, 30)
        nodes = [line(piece("U",20)), line(piece("V",48)), line(piece("W",77))]
        labels = [line(piece("p",35,15,6)), line(piece("r",62,14,6)), line(piece("s",62,28,6))]
        axes = ((Rect(30,25,45,25),"→"), (Rect(56,23,72,23),"→"), (Rect(56,27,72,27),"→"))
        sheet = replace(page(nodes + labels, graphics=(box,)), arrows=axes)
        body, _, _ = build(recover(sheet))
        pair = body.find(".//{*}munderover")
        self.assertEqual([e.text for e in pair], ["⇉","s","r"])
        self.assertEqual("".join(body.find(".//{*}math").itertext()), "U→pV⇉srW")
        for other in (replace(sheet, lines=sheet.lines[:-1]),
                      replace(sheet, arrows=axes[:-1]+((axes[-1][0],"←"),)),
                      replace(sheet, links=(Link(labels[-1].box, "#p1"),)),
                      replace(sheet, arrows=axes[:-1]+((Rect(57,27,72,27),"→"),))):
            self.assertEqual(recover(other).graphics, (box,))
