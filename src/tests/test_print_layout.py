"""Synthetic page furniture and typography, without rendering an EPUB."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from pdf2epub.domain import ConversionReport, Line, Link, Page, RawDocument, Rect, TextFragment
from pdf2epub.epub.writer import link
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import compile_document
from pdf2epub.processing import analyze, compose
from pdf2epub.typography import italic_fragments, with_typography


def line(y, text, group=0, left=20, right=280, size=10, italic=False):
    box = Rect(left, y, right, y+size)
    return Line(box, text, group, fragments=(TextFragment(text, box, y, italic=italic),))


def page(lines, n=1, graphics=(), links=()):
    return Page(n, str(n), Rect(0, 0, 300, 500), 0, tuple(lines), links, graphics)


def build(*pages):
    raw = RawDocument("Example", "", pages, ())
    report = ConversionReport()
    doc = compose(raw, prepare(raw, analyze(raw), b"schema=1"), report)
    book = compile_document(doc, raw, lambda *args: b"image", lambda _: (144, "default"), report)
    files = link(book, report)
    body = ET.fromstring(files["p1.xhtml"]).find("{*}body")
    return body, report, files


class PrintLayoutTests(unittest.TestCase):
    def test_repeated_head_and_rule_removed_without_changing_page_targets(self):
        def sample(n):
            return page([line(20, f"Section {n}", left=25, right=95, size=8),
                         line(49, "Start", 1), line(60, "of text", 1),
                         line(95, "Body", 2), line(475, str(n), 3, right=30, size=8)],
                        n, graphics=(Rect(20, 28, 280, 32),))
        body, report, files = build(sample(1), sample(2), sample(3))
        self.assertEqual(body[0].get("title"), "1")
        self.assertEqual("".join(body.itertext()), "Start of textBody")
        self.assertEqual(len([r for r in report.records if r.get("kind") == "running_head"]), 3)
        self.assertIn(b'p3.xhtml#p3', files["nav.xhtml"])
        self.assertFalse(any(key.startswith("img/") for key in files))
        single, _, _ = build(sample(1))
        self.assertIsNotNone(single.find("{*}figure"))

    def test_linked_or_different_footer_is_not_removed(self):
        lines = [line(50, "Text"), line(62, "here"), line(475, "1", 1, right=30, size=8)]
        body, _, _ = build(page(lines, links=(Link(lines[-1].box, "#p1"),)))
        self.assertEqual(body.find(".//{*}a").text, "1")
        lines[-1] = replace(lines[-1], text="9", fragments=())
        self.assertEqual(build(page(lines))[0][-1].text, "9")

    def test_note_requires_matching_number_and_real_pdf_jump(self):
        def marked(y, text, note):
            mark = TextFragment("3", Rect(20 if note else 180, y, 24 if note else 184, y+4), 1)
            word = TextFragment(text, Rect(28, y, 175, y+(8 if note else 10)), 2)
            pieces = (mark, word) if note else (word, mark)
            return Line(Rect(20, y, 190, word.box.bottom), " ".join(f.text for f in pieces),
                        int(note), fragments=pieces)
        text = marked(61, "example", False)
        note = marked(421, "Explanation", True)
        jump = Link(text.fragments[-1].box, "#p1", position=(24, 420))
        original = page([line(50, "See"), text, line(72, "below."), note],
                        graphics=(Rect(18, 414, 130, 418),), links=(jump,))
        body, _, _ = build(original)
        ref = body.find('.//{*}a[@role="doc-noteref"]')
        aside = body.find('{*}aside')
        self.assertEqual(ref.get("href"), "p1.xhtml#" + aside.get("id"))
        self.assertEqual(aside.find('.//{*}a').get("href"), "p1.xhtml#" + ref.get("id"))
        self.assertIsNone(body.find("{*}figure"))
        self.assertEqual("".join(body[1].itertext()), "See example3 below.")
        tail = line(430, "continued", group=2, size=9.5)
        glyph = replace(tail.fragments[0], inline_crop=tail.box, size=8)
        extra = replace(tail, fragments=(glyph,))
        body, _, _ = build(replace(original, lines=(*original.lines, extra)))
        self.assertIsNotNone(body.find("{*}aside//{*}img"))
        body, _, _ = build(replace(original, lines=(*original.lines, tail)))
        self.assertNotIn("continued", "".join(body.find("{*}aside").itertext()))
        for links in ((), (replace(jump, position=(24, 390)),)):
            body, _, _ = build(replace(original, links=links))
            self.assertIsNotNone(body.find("{*}figure"))
            self.assertIsNone(body.find("{*}aside"))

    def test_italic_epigraph_and_attribution_are_separate(self):
        lines = [line(65, "A quotation", left=48, right=250, italic=True),
                 line(77, "with a last line.", left=110, right=250, italic=True),
                 line(89, "(Author)", left=170, right=250),
                 line(120, "A paragraph", 1), line(132, "continues", 1), line(144, "here.", 1)]
        body, _, _ = build(page(lines))
        self.assertEqual(body.find("{*}blockquote/{*}p/{*}em").text, "A quotation with a last line.")
        self.assertEqual(body.find('{*}p[@class="attribution"]').text, "(Author)")

    def test_indentation_distinguishes_a_new_paragraph_from_hanging_text(self):
        lines = [line(60, "Opening"), line(71, "sentence.", right=105),
                 line(82, "New", left=29), line(93, "paragraph."), line(104, "(a) Subsection"),
                 line(115, "continued"), line(126, "(1) Numbered", left=26),
                 line(137, "example.", left=42)]
        body, _, _ = build(page(lines))
        self.assertEqual([p.get("class") for p in body[1:]], [None, "indent", "item", "hanging"])
        self.assertEqual(body[-1].text, "(1) Numbered example.")

    def test_italic_evidence_requires_the_same_text_and_location(self):
        source = page([line(50, "Word"), line(62, "Other")])
        xml = ET.fromstring('<page width="300" height="500">'
                            '<text left="20" top="50" width="260" height="10"><i>Word</i></text>'
                            '<text left="20" top="62" width="260" height="10"><i>Wrong</i></text></page>')
        styled = italic_fragments(source, xml)
        self.assertEqual([l.fragments[0].italic for l in styled.lines], [True, False])
        self.assertEqual([l.text for l in styled.lines], ["Word", "Other"])
        self.assertEqual(build(styled)[0].find(".//{*}em").text, "Word")

    def test_missing_style_tool_keeps_raw_text(self):
        raw = RawDocument("Example", "", (page([line(50, "Word")]),), ())
        report = ConversionReport()
        with TemporaryDirectory() as folder, patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertIs(with_typography(raw, Path("sample.pdf"), Path(folder), report), raw)
        self.assertEqual(report.findings[0]["code"], "style.unavailable")


class ListBoundaryTests(unittest.TestCase):
    def test_aligned_derivation_steps_remain_separate(self):
        body, _, _ = build(page([line(40, "= x + y"), line(52, "= z")]))
        self.assertEqual(len(body.findall("{*}p")), 2)

    def test_conjunction_and_outdent_do_not_swallow_list_boundaries(self):
        from pdf2epub.print_layout import list_starts
        from test_reconstruction import line as row, piece
        lines = [row(piece("(i)",25),piece("first;",40)),
                 row(piece("(ii)",25,32),piece("second",40,32)),
                 row(piece("and",40,44)),row(piece("(iii)",25,56),piece("third",40,56)),
                 row(piece("done.",40,68)),row(piece("After",20,80))]
        self.assertEqual(list_starts(page(lines)), {0,1,3})
        body, _, _ = build(page(lines))
        self.assertEqual("".join(body.findall("{*}p")[-1].itertext()), "After")
        lines[2] = row(piece("see",40,44))
        self.assertNotIn(3, list_starts(page(lines)))

    def test_consecutive_markers_across_notes_require_matching_columns(self):
        from pdf2epub.domain import Block, Source
        from pdf2epub.print_layout import join_page_lists
        from test_reconstruction import line as row, piece

        def paragraph(sheet, i, role=""):
            return Block("paragraph", Source(sheet.number, sheet.lines[i].box, (i,)),
                         sheet.lines[i].text, role=role)

        first = page([row(piece("(iv)", 20), piece("one", 37))])
        for mark, x, expected in (("(v)", 37, True), ("(v)", 60, False), ("(vi)", 37, False)):
            second = page([row(piece(mark, 22), piece("two", x))], 2)
            before = paragraph(first, 0, "indent")
            after = paragraph(second, 0, "item")
            note = Block("footnote", before.source)
            join_page_lists(first, [before, note], second, [after])
            self.assertEqual(before.role == "item", expected)
            self.assertEqual(note.kind, "footnote")

        second = page([row(piece("(v)", 22), piece("two", 37))], 2)
        after = paragraph(second, 0, "item")
        before = paragraph(first, 0)
        join_page_lists(first, [before], second, [Block("heading", after.source), after])
        self.assertEqual(before.role, "")
