"""Synthetic font, source and annotation evidence. No production book fixtures."""

from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from xml.etree import ElementTree as ET

from pdf2epub.api import CheckContext, GlyphStyle, Token, mathml, render_inline
from pdf2epub.domain import Block, ConversionReport, Line, Link, Page, RawDocument, Rect, Source, TextFragment
from pdf2epub.passes import source
from pdf2epub.plugins.generic.binding import bind
from pdf2epub.plugins.generic.continuations import discretionary, vocabulary
from pdf2epub.plugins.generic.markup import block_markup
from pdf2epub.strokes import apply_strokes
from pdf2epub.typography import italic_fragments
from pdf2epub.visual import regions, script
from test_paragraphs import paragraphs, row
from test_page_flow import build, page


def single(text, x=5, y=50, w=10, h=10):
    word = TextFragment(text, Rect(x, y, x+w, y+h), 0)
    return Line(word.box, text, 0, fragments=(word,))


def sheet(*lines, **kw):
    return Page(1, "1", Rect(0, 0, 200, 300), 0, lines, **kw)


class TypographyTests(TestCase):
    def test_style_aligned_within_word_and_font_registry_across_pages(self):
        fonts = {}
        empty = ET.fromstring('<page><fontspec id="4" size="10" family="ABC+MSBM10"/></page>')
        italic_fragments(sheet(links=()), empty, fonts)
        xml = ET.fromstring('<page width="200" height="300">'
                            '<text left="10" top="50" width="5" height="10" font="4">R</text></page>')
        word = italic_fragments(sheet(single("(R)", w=15), links=()), xml, fonts).lines[0].fragments[0]
        self.assertEqual(render_inline([("", word, "")]), '(<span class="math">ℝ</span>)')
        self.assertEqual(word.text, "(R)")
        self.assertEqual(render_inline([("", replace(word, styles=()), "")]), "(R)")

    def test_bold_and_family_survive_under_one_link(self):
        line = single("Term", w=28)
        xml = ET.fromstring('<page width="200" height="300">'
                            '<fontspec id="1" family="Sans" size="10"/>'
                            '<text left="5" top="50" width="28" height="10" font="1">'
                            '<b>Term</b></text></page>')
        doc = italic_fragments(sheet(line, links=(Link(line.box, "#p1"),)), xml)
        blocks = regions(doc, (), ())
        runs, = bind(doc, blocks, ConversionReport())
        markup = block_markup(blocks[0], "", runs, [], {}, doc)
        self.assertIn('<a href="ref:"><span class="sans"><strong>Term</strong></span></a>', markup)

    def test_prime_is_not_a_second_superscript_and_keeps_close_bracket(self):
        line = single("x")
        pieces = (line.fragments[0], TextFragment("′", Rect(16,49,18,53),1),
                  TextFragment("]", Rect(19,50,22,60),2))
        line = replace(line, fragments=pieces, text="x ′ ]")
        doc = sheet(line, links=())
        runs, = bind(doc, regions(doc, (), ()), ConversionReport())
        self.assertEqual(runs[0].text, "x′]")
        self.assertFalse(script(pieces[1], line))
        self.assertEqual(script(replace(pieces[1], text="4"), line), "sup")

    def test_script_is_not_inferred_from_a_double_struck_baseline(self):
        word = TextFragment("R", Rect(12,55,18,60), 1, styles=(GlyphStyle("MSBM10",10,"ams"),))
        self.assertFalse(script(word, single("word")))

    def test_mathml_escapes_preserves_operators_and_rejects_orphan_scripts(self):
        self.assertIsNone(mathml([Token("2", script="sup")]))
        root = ET.fromstring(mathml([Token("u"),Token("3",script="sub"),Token("<"),Token("v")]))
        self.assertIsNotNone(root.find(".//{*}msub"))
        self.assertEqual("".join(root.itertext()), "u3<v")

    def test_short_rule_above_one_digit_recovers_only_that_digit(self):
        page = sheet(single("(6,", w=15), links=(), strokes=(Rect(10,51,15,51),))
        word = apply_strokes(page, ConversionReport()).lines[0].fragments[0]
        self.assertEqual(word.overlines, (1,))
        markup = render_inline([("", word, "")])
        self.assertIn("overline", markup)
        alone = replace(word, text="6", overlines=(0,))
        self.assertIn("<mover", render_inline([("", alone, "")]))
        plain = replace(page, strokes=(Rect(5,50,81,50),))
        self.assertFalse(apply_strokes(plain, ConversionReport()).lines[0].fragments[0].overlines)


class FlowTests(TestCase):
    def test_roman_sequence_and_inline_references(self):
        items, _ = paragraphs([row(10,"Conditions:"), row(22,"(i) alpha;"),
                               row(34,"(ii) beta;"), row(46,"(iii) gamma.")])
        self.assertEqual(len(items), 4)
        self.assertEqual(sum('class="marker"' in item for item in items), 3)
        for text in ("Use (i) foo and (ii) bar.", "Refer to stages (i) and (ii)."):
            inline, _ = paragraphs([row(10, text)])
            self.assertEqual(inline, ["<p>"+text+"</p>"])
        wrapped, _ = paragraphs([row(10, "Refer to parts"), row(22, "(i) and (ii) below.")])
        self.assertEqual(len(wrapped), 1)

    def test_mid_sentence_continuation_keeps_anchor_and_distinct_chapters(self):
        files = build((page(1,"A paragraph continues",180),page(2,"on another page."),
                       page(3,"Chapter",10)), ((1,3,"Chapter"),))
        self.assertIn(b'continues <span', files['p1.xhtml'])
        self.assertIn(b'</span>on another page.', files['p1.xhtml'])
        self.assertIn(b'p1.xhtml#p2', files['nav.xhtml'])
        self.assertIn('p3.xhtml', files)

    def test_only_independently_attested_wrap_is_repaired(self):
        raw = RawDocument("", "", (page(1,"regular regular regu-"), page(2,"lar words")), ())
        words = vocabulary(raw)
        self.assertTrue(discretionary("regu-", "lar", words))
        self.assertFalse(discretionary("eco-", "friendly", words))

    def test_per_page_check_is_not_diluted_by_long_chapter(self):
        root = ET.fromstring('<html><body><span id="p1"/><p>one two three four'
                             '<span id="p2"/>five</p></body></html>')
        raw = RawDocument("", "", (page(1,"one two three four"), page(2,"five six")), ())
        ctx = CheckContext(epub=Path("a.epub"), inspection=({"a": root},["a"],[]),
                           raw_document=raw, records=({"kind":"page_owner"},))
        issue, = source(ctx)
        self.assertEqual(issue.page, 2)

    def test_end_symbol_is_not_a_second_column(self):
        a = single("Done.", w=90)
        b = single("△", x=170)
        doc = sheet(a,b,links=())
        block, = regions(doc, (), ())
        self.assertEqual(block.end_mark, "△")
        self.assertEqual(regions(sheet(a,single("42",x=170),links=()), (), ())[0].kind,"image")

    def test_vector_box_requires_four_sides_and_a_prose_ending(self):
        strokes = (Rect(170,51,170,58),Rect(177,51,177,58),Rect(170,51,177,51),Rect(170,58,177,58))
        for text, paths, valid in (("Done.",strokes,True),("Text",strokes,False),
                                   ("Done.",strokes[:-1],False)):
            doc = sheet(single(text,w=120), strokes=paths, links=(), graphics=(Rect(168,49,179,60),))
            blocks = regions(apply_strokes(doc,ConversionReport()), (), ())
            self.assertEqual(any(b.kind=="image" for b in blocks), not valid)
            self.assertEqual(blocks[0].end_mark, "□" if valid else "")

    def test_real_image_annotation_is_relative_to_crop_and_conflicts_abstain(self):
        rect = Rect(20,20,120,80)
        block = Block("image",Source(1,rect),role="graphic")
        hit = Link(Rect(30,26,50,38),"#p2")
        doc = sheet(links=(hit,))
        runs, = bind(doc,[block],ConversionReport())
        refs = []
        markup = block_markup(block,"",runs,refs,{block.source:"data"},doc)
        self.assertIn("left:10.0000%;top:10.0000%",markup)
        self.assertEqual(refs[0].pdf,"p2")
        other = replace(hit,target="#p3")
        self.assertEqual(bind(sheet(links=(hit,other)),[block],ConversionReport()),[[]])

    def test_adjacent_section_hits_do_not_capture_punctuation_or_merge(self):
        line = single("§4.8(a)(ii).", w=58)
        links = tuple(Link(Rect(a,50,b,60),f"#p{i}") for i,(a,b) in
                      enumerate(((5,25),(24,41),(40,60)), 1))
        doc = sheet(line, links=links)
        block = Block("paragraph", Source(1, line.box, (0,)), line.text)
        runs, = bind(doc, [block], ConversionReport())
        self.assertEqual([(r.text, r.link.target if r.link else None) for r in runs],
                         [("§4.8","#p1"),("(a)","#p2"),("(ii)","#p3"),(".",None)])

    def test_lone_margin_destination_and_ambiguous_columns(self):
        from pdf2epub.plugins.generic.destinations import position_block
        block = Block("paragraph", Source(1,Rect(30,30,110,42),(1,)), "Body")
        other = Block("paragraph", Source(1,Rect(124,30,200,42),(2,)), "Column")
        self.assertEqual(position_block([block],10,33),0)
        self.assertIsNone(position_block([block,other],10,33))
        self.assertIsNone(position_block([block],0,33))

    def test_note_after_a_continued_paragraph_keeps_source_page(self):
        from pdf2epub.passes import physical_text
        body = ET.fromstring('<body><span id="p1"/><p>Start <span id="p2"/>end</p>'
                             '<aside data-source-page="1">Note</aside><p>Next</p></body>')
        self.assertEqual(physical_text(body), {1:["Start ","Note"],2:["end","Next"]})

    def test_small_double_struck_subscript_remains_a_subscript(self):
        word = TextFragment("R", Rect(12,55,18,60), 1, size=7, styles=(GlyphStyle("MSBM7",7,"ams"),))
        other = TextFragment("a", Rect(5,50,11,60), 0, size=10)
        self.assertEqual(script(word, replace(single("a"), fragments=(other,word))),"sub")
