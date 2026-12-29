import unittest
from xml.etree.ElementTree import fromstring

from pdf2epub.pdf import lines


class FragmentTests(unittest.TestCase):
    def test_word_bounds_and_source_order_survive_line_extraction(self):
        node = fromstring("""<page><block><line xMin="0" yMin="0" xMax="110" yMax="12">
            <word xMin="0" yMin="0" xMax="30" yMax="12">Topic</word>
            <word xMin="90" yMin="0" xMax="110" yMax="12">12</word></line></block></page>""")
        line, = lines(node, [])
        self.assertEqual(line.text, "Topic 12")
        self.assertEqual([(t.order, t.text, t.box.left) for t in line.fragments],
                         [(0, "Topic", 0), (1, "12", 90)])
