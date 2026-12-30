"""Check paragraph boundaries and link ranges without packaging an EPUB."""

import unittest

from pdf2epub.domain import ConversionReport, Line, Link, Page, Rect, TextFragment
from pdf2epub.plugins.generic.binding import bind
from pdf2epub.plugins.generic.markup import block_markup, check_coverage
from pdf2epub.processing import layout, recover


def row(y, text, group=1, left=10):
    fragments = []
    x = left
    for i, word in enumerate(text.split()):
        box = Rect(x, y, x + 5 * len(word), y + 10)
        fragments.append(TextFragment(word, box, i))
        x = box.right + 3
    return Line(Rect(left, y, x - 3, y + 10), text, group, fragments=tuple(fragments))


def paragraphs(lines, links=()):
    page = Page(1, "i", Rect(0, 0, 300, 400), 0, lines, links)
    report = ConversionReport()
    blocks = recover(page, layout(page, report), report, body_height=10)
    check_coverage(page, blocks)
    bindings = bind(page, blocks, report)
    markup = [block_markup(b, "", runs, [], {}, page) for b, runs in zip(blocks, bindings, strict=True)]
    return markup, [r for r in report.records if r["kind"] == "annotation"]


class ParagraphTests(unittest.TestCase):
    def test_inline_link_does_not_split_a_wrapped_sentence(self):
        lines = (row(10, "Read the guide to explore"), row(19.8, "additional resources for"),
                 row(29.6, "XML."))
        link = Link(Rect(48, 9, 75, 21), "https://example.org/guide")
        markup, records = paragraphs(lines, (link,))
        self.assertEqual(markup, [
            '<p>Read the <a href="https://example.org/guide">guide</a> to explore '
            'additional resources for XML.</p>'
        ])
        self.assertEqual(records[0]["carriers"], [(0, 1)])

    def test_wrapped_link_merges_only_for_the_same_destination(self):
        lines = (row(10, "See technical"), row(22, "notes here."))
        first = Link(lines[0].fragments[-1].box, "https://example.org/a")
        for suffix, count in (("a", 1), ("b", 2)):
            second = Link(lines[1].fragments[0].box, "https://example.org/" + suffix)
            markup, records = paragraphs(lines, (first, second))
            self.assertEqual(len(markup), 1)
            self.assertEqual(markup[0].count("<a "), count)
            self.assertEqual(records[-1]["status"], "merged" if count == 1 else "bound")
            self.assertTrue(markup[0].endswith("</a> here.</p>"))

    def test_repeated_publication_records_remain_separate(self):
        for entries in (("First edition, 1991", "Second edition, 1998", "Third edition, revised 2005"),
                        ("ISBN 000-0-00-000001-0 Cloth", "ISBN 000-0-00-000002-0 Paper")):
            lines = tuple(row(10 + 11*i, entry) for i, entry in enumerate(entries))
            self.assertEqual(paragraphs(lines)[0], [f"<p>{entry}</p>" for entry in entries])

    def test_distinct_link_rows_and_index_entries_stay_separate(self):
        for texts in (("Introduction", "Appendix"), ("Alpha, 32", "Beta, 48")):
            lines = tuple(row(10 + i*12, text) for i, text in enumerate(texts))
            links = tuple(Link(line.fragments[-1].box, f"#p{i+2}") for i, line in enumerate(lines))
            self.assertEqual(len(paragraphs(lines, links)[0]), 2)

    def test_linked_sentence_and_new_paragraph_keep_their_boundary(self):
        start = row(10, "View the map.")
        link = Link(start.fragments[-1].box, "https://example.org/map")
        for following in (row(25, "Another example."), row(21, "1. First item"),
                          row(22, "different group", group=2), row(22, "indented", left=35)):
            self.assertEqual(len(paragraphs((start, following), (link,))[0]), 2)

    def test_short_sentence_with_normal_leading_is_still_prose(self):
        lines = (row(10, "This ends here."), row(20, "The next sentence is longer."))
        self.assertEqual(paragraphs(lines)[0], ["<p>This ends here. The next sentence is longer.</p>"])

    def test_links_to_distinct_positions_on_one_page_stay_distinct(self):
        lines = (row(10, "Earlier"), row(22, "Later"))
        links = tuple(Link(line.box, "#p2", position=(10, y))
                      for line, y in zip(lines, (20, 90), strict=True))
        markup, records = paragraphs(lines, links)
        self.assertEqual(len(markup), 2)
        self.assertEqual([r["status"] for r in records], ["bound", "bound"])

    def test_visible_hyphen_survives_reflow(self):
        lines = (row(10, "Open the well-"), row(22, "known file."))
        link = Link(lines[0].fragments[0].box, "https://example.org/")
        self.assertIn("well-known file.", paragraphs(lines, (link,))[0][0])
