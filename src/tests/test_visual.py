import unittest

from pdf2epub.domain import Line, Page, Rect
from pdf2epub.visual import regions


def row(y, text, x=10, width=100, height=10, group=1):
    return Line(Rect(x, y, x + width, y + height), text, group)


def arrange(*lines, graphics=()):
    page = Page(1, "i", Rect(0, 0, 300, 400), 0, lines, (), graphics)
    return regions(page, (), ())


class VisualTests(unittest.TestCase):
    def test_read_down_confirmed_columns_around_spanning_title(self):
        lines = [row(10, "Full title", width=270)]
        for i in range(3):
            lines.extend([row(40 + i*12, f"left text {i}"), row(40 + i*12, f"right text {i}", 165, group=2)])
        self.assertEqual([b.source.lines[0] for b in arrange(*lines)], [0, 1, 3, 5, 2, 4, 6])

    def test_table_and_overprint_stay_local(self):
        blocks = arrange(row(5, "Above"), row(30, "row", width=40), row(30, "42", 185),
                         row(42, "row", width=40), row(42, "21", 185),
                         row(90, "Below"))
        self.assertEqual([b.kind for b in blocks], ["line", "image", "line"])
        self.assertEqual(blocks[1].source.lines, (1, 2, 3, 4))
        blocks = arrange(row(5, "Before"), row(30, "arrow"), row(31, "accent", 90), row(55, "After"))
        self.assertEqual(blocks[1].source.lines, (1, 2))

    def test_graphic_claims_intersecting_text_only_once(self):
        blocks = arrange(row(10, "Before"), row(36, "Label"), row(75, "After"),
                         graphics=(Rect(5, 30, 135, 54), Rect(110, 35, 169, 68)))
        self.assertEqual([b.source.lines for b in blocks], [(0,), (1,), (2,)])
        self.assertEqual(blocks[1].source.box, Rect(5, 30, 169, 68))

    def test_linked_index_columns_keep_their_own_order(self):
        from pdf2epub.domain import Link
        lines = tuple(row(y, f"item, {y}", x, width=80) for y in (50,62,74,86) for x in (10,170))
        links = tuple(Link(l.box, "#p2") for l in lines)
        page = Page(1, "i", Rect(0, 0, 300, 400), 0, lines, links)
        blocks = regions(page, (), ())
        self.assertEqual([b.source.lines[0] for b in blocks], [0,2,4,6,1,3,5,7])

    def test_line_box_leading_does_not_pull_an_entire_column_into_a_crop(self):
        blocks = arrange(row(20, "First"), row(29.7, "∑"), row(39.4, "Last"))
        self.assertEqual([b.kind for b in blocks], ["line", "image", "line"])

    def test_crop_guards_keep_accents_and_respect_page_and_neighbour(self):
        from pdf2epub.visual import protect_ink
        text = (row(0, "∑", 0, width=40), row(10.6, "below"))
        page = Page(1,"i",Rect(0,0,300,400),0,text,())
        blocks = regions(page, (), ())
        protect_ink(page,blocks)
        box = blocks[0].crop_source.box
        self.assertEqual((box.left,box.top), (0,0))
        self.assertGreater(box.right,40)
        self.assertLess(box.bottom,10.6)

    def test_isolated_math_crop_keeps_a_guard_above_the_word_box(self):
        from pdf2epub.visual import protect_ink
        page = Page(1,"i",Rect(0,0,300,400),0,(row(30,"∑"),),())
        blocks = regions(page, (), ())
        protect_ink(page,blocks)
        self.assertEqual(blocks[0].source.box.top,30)
        self.assertLess(blocks[0].crop_source.box.top,30)
