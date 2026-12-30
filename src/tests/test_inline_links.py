import unittest

from pdf2epub.domain import Block, ConversionReport, Line, Link, Page, Rect, Source, TextFragment
from pdf2epub.plugins.generic.binding import bind


class BindingTests(unittest.TestCase):
    def arrange(self, targets, kind="paragraph"):
        boxes = [Rect(i*20, 10, i*20+18, 20) for i in range(3)]
        pieces = tuple(TextFragment(word, box, i) for i, (word, box) in enumerate(zip("ABC", boxes)))
        line = Line(Rect(0, 10, 58, 20), "A B C", 1, fragments=pieces)
        links = tuple(Link(boxes[i], target) for i, target in targets)
        page = Page(1, "i", Rect(0, 0, 80, 90), 0, (line,), links)
        report = ConversionReport()
        block = Block(kind, Source(1, line.box, (0,)), line.text)
        runs, = bind(page, [block], report)
        return runs, [r["status"] for r in report.records if r.get("kind") == "annotation"]

    def test_adjacent_links_and_duplicate_sources(self):
        runs, states = self.arrange([(0, "#p2"), (1, "#p2"), (2, "#p3")])
        self.assertEqual([(r.text, r.link.target) for r in runs], [("A B", "#p2"), ("C", "#p3")])
        self.assertEqual(states, ["bound", "merged", "bound"])

    def test_conflicting_or_missing_carrier_preserves_visible_source(self):
        runs, states = self.arrange([(0, "#p1"), (0, "#p2")])
        self.assertTrue(all(not r.link for r in runs))
        self.assertEqual(states, ["unrecovered"]*2)
        runs, states = self.arrange([(1, "#p2")], "image")
        self.assertFalse(runs)
        self.assertEqual(states, ["unrecovered"])

    def test_small_raised_fragment_is_not_flattened(self):
        pieces = (TextFragment("base", Rect(0,10,20,20),0), TextFragment("2", Rect(20,8,24,13),1))
        line = Line(Rect(0,8,24,20), "base 2", 1, fragments=pieces)
        page = Page(1,"i",Rect(0,0,30,30),0,(line,),())
        block = Block("paragraph",Source(1,line.box,(0,)),line.text)
        runs, = bind(page,[block],ConversionReport())
        self.assertEqual([(r.text, r.script) for r in runs],[("base",""),("2","sup")])

    def test_two_distinct_destinations_inside_one_word_cannot_claim_its_center(self):
        line = Line(Rect(0,10,40,20),"one–two",0)
        links = (Link(Rect(0,10,14,20),"#p1"),Link(Rect(14,10,40,20),"#p2"))
        page = Page(1,"i",Rect(0,0,80,90),0,(line,),links)
        report = ConversionReport()
        runs, = bind(page,[Block("line",Source(1,line.box,(0,)),line.text)],report)
        self.assertIsNone(runs[0].link)
        self.assertEqual([r["status"] for r in report.records],["unrecovered"]*2)

    def test_two_separate_numeric_hits_leave_the_dash_and_punctuation_unlinked(self):
        line = Line(Rect(10, 20, 40, 30), "12–15)", 0)
        links = (Link(Rect(25, 20, 37, 30), "#p9"), Link(Rect(9, 20, 21, 30), "#p6"))
        page = Page(1, "i", Rect(0, 0, 100, 200), 0, (line,), links)
        report = ConversionReport()
        runs, = bind(page, [Block("paragraph", Source(1, line.box, (0,)), line.text)], report)
        self.assertEqual([(r.text, r.link and r.link.target) for r in runs],
                         [("12", "#p6"), ("–", None), ("15", "#p9"), (")", None)])
        self.assertEqual([r["carriers"] for r in report.records], [[(0, 2)], [(0, 0)]])
