"""Synthetic checks at the PDF evidence, layout and EPUB resource boundaries."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from pdf2epub.api import Resource
from pdf2epub.domain import ConversionReport, GlyphStyle, Line, Link, RawDocument, Rect, TextFragment
from pdf2epub.epub.writer import link, write
from pdf2epub.mathematics import render_inline
from pdf2epub.plugins.generic import prepare
from pdf2epub.plugins.generic.markup import STYLE, compile_document
from pdf2epub.print_layout import rule
from pdf2epub.processing import analyze, compose
from pdf2epub.reconstruction import reconstruct_page
from pdf2epub.verify import verify
from pdf2epub.visual import envelope
from test_paragraphs import paragraphs, row
from test_print_layout import build, page


def piece(text, x=10, y=20, size=10, width=5):
    face = GlyphStyle("Symbols", size, "math")
    return TextFragment(text, Rect(x, y, x+width, y+size), 0, size=size, styles=(face,)*len(text))


def line(*words):
    return Line(envelope(w.box for w in words), " ".join(w.text for w in words), 1, fragments=words)


def compilation(sheet):
    raw = RawDocument("Sample", "", (sheet,), ())
    report = ConversionReport()
    rules = prepare(raw, analyze(raw), b"schema=1")
    doc = compose(raw, rules, report)
    rules.match_crops(doc, raw)
    return compile_document(doc, raw, lambda *args: b"crop", rules.resolution, report), report


class FormulaTests(unittest.TestCase):
    def test_only_actual_punctuation_and_measured_gaps(self):
        for start, end, x, gap in [("pq", "=", 15, False), ("p", "q", 15, False),
                                   ("p", "q", 18, True), ("p,", "q", 17, False)]:
            result = render_inline([("", piece(start), ""), (" ", piece(end,x), ""),
                                    (" ", piece("=r",30), "")])
            root = ET.fromstring(result)
            self.assertEqual("".join(root.itertext()), start+end+"=r")
            self.assertEqual(root.find(".//{*}mspace") is not None, gap)
        self.assertNotIn("<math", render_inline([("",piece("pq"),"")]))

    def test_combining_mark_and_detached_hat_require_a_base(self):
        combined = replace(piece("â"), styles=(piece("a").styles[0], None))
        for parts in [[("",combined,"")], [("",piece("a"),""), (" ",piece("ˆ",12,17),"")]]:
            self.assertIn("<mover", render_inline(parts))
        self.assertNotIn("<mover", render_inline([("",piece("a"),""), (" ",piece("ˆ",18),"")]))
        self.assertNotIn("<mover", render_inline([("",piece("a^"),"")]))

    def test_script_groups_require_attachment_evidence(self):
        base = ("",piece("b"),"")
        inverse = render_inline([base, ("",piece("−1",15,19,6),"sup")])
        self.assertIn("<msup><mi>b</mi><mrow>", inverse)
        upper = ("", piece("n",15,18,5),"sup")
        lower = ("", piece("t",15,26,5),"sub")
        self.assertIn("<msubsup>", render_inline([base,upper,lower]))
        self.assertNotIn("<msubsup>",render_inline([base,upper,("",piece("t",25,26,5),"sub")]))


class RecoveryTests(unittest.TestCase):
    def test_detached_index_requires_an_adjacent_math_base_and_no_link(self):
        text = line(replace(piece("Read",10,width=20), styles=()), piece("u",35,22,7),
                    replace(piece("here",46,width=20), styles=()))
        index = line(piece("2",40,25,5))
        source = page([text,index])
        result = reconstruct_page(source,10,ConversionReport())
        self.assertEqual(result.lines[1].absorbed_by, 0)
        body, _, _ = build(result)
        self.assertEqual("".join(body.find(".//{*}msub").itertext()), "u2")
        for other in (replace(source, links=(Link(index.box, "#p1"),)),
                      page([text,line(piece("2",42,25,5))])):
            self.assertIsNone(reconstruct_page(other,10,ConversionReport()).lines[1].absorbed_by)

    def test_overlay_keeps_prose_and_reports_both_original_lines(self):
        lower = line(piece("Example",10,width=35),piece("→",50,width=12))
        upper = line(piece("∼",53,17),piece("A",65))
        original = page([lower,upper])
        report = ConversionReport()
        fixed = reconstruct_page(original,10,report)
        body, records, _ = build(fixed)
        arrow = body.find(".//{*}mover")
        self.assertIsNotNone(arrow)
        self.assertEqual([el.get("stretchy") for el in arrow], ["false", "false"])
        self.assertIn("Example", "".join(body.itertext()))
        layout = next(r for r in records.records if r["kind"]=="layout")
        self.assertEqual(layout["coverage"][0]["lines"],(0,1))
        self.assertEqual(original.lines[1].text, "∼ A")
        linked = replace(original,links=(Link(upper.fragments[0].box,"#p1"),))
        self.assertEqual(reconstruct_page(linked,10,report),linked)

    def test_unknown_overlay_retains_its_operand_with_the_symbol(self):
        original = page([line(piece("Example",10,width=28),piece("+",45)),
                         line(piece("?",45,18),piece("B",55))])
        fixed = reconstruct_page(original,10,ConversionReport())
        body, report, files = build(fixed)
        self.assertIsNotNone(body.find(".//{*}p/{*}img"))
        self.assertEqual(sum(name.startswith("img/") for name in files),1)
        crop = next(r for r in report.records if r["kind"]=="image")
        self.assertGreaterEqual(crop["bounds"]["right"],60)
        self.assertGreater(crop["bounds"]["left"],38)
        self.assertIn("Example", "".join(body.itertext()))

    def test_labels_stay_in_side_figure_and_prose_reflows(self):
        lines = [row(40,"This paragraph fills several lines"),
                 row(52,"and continues beside a drawing"),
                 row(64,"until the sentence ends here."),row(76,"New paragraph.",left=20)]
        lines[1] = line(*lines[1].fragments, piece("A",213,52))
        lines.extend([line(piece("B",254,43)),line(piece("F",234,65))])
        graphic = Rect(220,44,255,69)
        original = page(lines,graphics=(graphic,))
        fixed = reconstruct_page(original,10,ConversionReport())
        body, _, _ = build(fixed)
        self.assertEqual([n.tag.split("}")[-1] for n in body],["span","p","figure","p"])
        self.assertEqual("".join(body[1].itertext())," ".join(l.text for l in original.lines[:3]).replace("drawing A","drawing"))
        self.assertLess(fixed.side_figures[0].box.left,213)
        linked = replace(original,links=(Link(graphic,"#p1"),))
        self.assertEqual(reconstruct_page(linked,10,ConversionReport()),linked)

    def test_first_note_line_may_be_indented_but_a_new_note_is_not_a_continuation(self):
        ref = line(piece("See", 20, 60, width=25), piece("3", 48, 60, 4))
        first = line(piece("3", 32, 400, 4), piece("Explanation", 39, 400, width=235))
        second = line(piece("continued", 20, 410))
        third = line(piece("4", 32, 420, 4), piece("Next", 39, 420))
        target = Link(ref.fragments[1].box, "#p1", position=(35,400))
        body, _, _ = build(page([ref, first, replace(second, group=2), third], links=(target,)))
        note = body.find("{*}aside")
        self.assertIn("continued", "".join(note.itertext()))
        self.assertNotIn("Next", "".join(note.itertext()))

    def test_rule_requires_note_evidence_and_clear_center(self):
        bar = Rect(20,300,150,304)
        for top, allowed in [(303.6,True),(301,False)]:
            sheet = page([],links=(Link(Rect(21,top,40,310),"#p1"),))
            self.assertFalse(rule(bar,sheet,10))
            self.assertEqual(rule(bar,sheet,10,above_note=True),allowed)

    def test_reference_before_an_inset_does_not_start_a_list(self):
        markup, _ = paragraphs([row(10, "Apply condition"), row(22, "(2) here."),
                                row(42, "Diagram", group=2, left=45)])
        self.assertIn("condition (2) here.", markup[0])
        self.assertNotIn("marker", markup[0])
        markup, _ = paragraphs([row(10, "(1) Alpha."), row(22, "(2) Beta.")])
        self.assertIn("</span> Alpha.", markup[0])

    def test_styles_isolate_math_and_align_all_real_markers(self):
        self.assertNotIn(b"text-indent:-", STYLE)
        self.assertIn(b"p.item,p.hanging", STYLE)
        self.assertIn(b"math,.math,.operator{text-indent:0", STYLE)

    def test_font_is_an_explicit_css_resource_only(self):
        book, report = compilation(page([row(20,"A sentence.")]))
        self.assertFalse(book.resources)
        uri = book.add_resource(Resource("face", b"synthetic font bytes", "font/otf"))
        book.style += f'@font-face{{font-family:Demo;src:url({uri})}}'.encode()
        files = link(book, report)
        self.assertIn(b"url(fonts/face.otf)", files["style.css"])
        self.assertIn(b'media-type="font/otf"',files["package.opf"])
        with TemporaryDirectory() as directory:
            output = Path(directory)/"sample.epub"
            write(files,output)
            verify(output)
        book.cover = "face"
        with self.assertRaises(ValueError):
            link(book, report)

    def test_raised_reference_does_not_hide_end_mark(self):
        for size, image in [(4, False), (10, True)]:
            sheet = page([line(piece("Done.",20), piece("2",30,size=size)), line(piece("△",270))])
            body, _, _ = build(sheet)
            self.assertEqual(body.find(".//{*}figure") is not None, image)

    def test_separator_on_continuation_requires_linked_examples(self):
        from pdf2epub.print_layout import note_rules
        bar = Rect(20,390,150,394)
        ref = line(piece("See",20),piece("3",30,size=4))
        note = line(piece("3",22,395,4),piece("Hint",28,395,8))
        examples = [page([ref,note],n,(bar,),(Link(ref.fragments[-1].box,f"#p{n}",position=(22,395)),))
                    for n in range(1,4)]
        more = page([line(piece("more",20,396,8))],4,(bar,))
        self.assertFalse(note_rules(examples[:2]+[more],10))
        self.assertEqual(note_rules(examples+[more],10)[4],{bar})
        protected = replace(more,links=(Link(bar,"#p1"),))
        self.assertNotIn(4,note_rules(examples+[protected],10))

    def test_stacked_relations_without_surrounding_words(self):
        for upper, lower, expected in [("∼", "=", "≅"), ("∼", "=⇒", "⟹"), ("̸", "=", "≠")]:
            first = line(piece("P",10),piece(lower,25,width=10))
            second = line(piece(upper,25,18,width=0 if upper=="̸" else 10),piece("Q",40))
            fixed = reconstruct_page(page([first,second]),10,ConversionReport())
            body, _, _ = build(fixed)
            self.assertIn(expected,"".join(body.find(".//{*}math").itertext()))
            self.assertIsNone(body.find(".//{*}figure"))

    def test_left_diagram_keeps_prose_and_its_continuation(self):
        lines = [line(piece("Read this line",100,y,width=165)) for y in (40,52,64)]
        lines += [line(piece("and this one.",20,76,width=240)),
                  line(piece("P",20,43)),line(piece("Q",52,53)),line(piece("R",68,64))]
        original = page(lines,graphics=(Rect(22,44,74,69),))
        fixed = reconstruct_page(original,10,ConversionReport())
        body, _, _ = build(fixed)
        self.assertEqual(len(fixed.side_figures),1)
        self.assertIn("line and this one.","".join(body[1].itertext()))
        self.assertTrue(body[2].tag.endswith("}figure"))

    def test_diagram_node_requires_endpoint_and_clear_label(self):
        box = Rect(70,32,160,80)
        sheet = page([line(piece("D",91,20))],graphics=(box,))
        self.assertEqual(reconstruct_page(sheet,10,ConversionReport()).graphics,(box,))
        sheet = replace(sheet,strokes=(Rect(94,34,94,60),))
        fixed = reconstruct_page(sheet,10,ConversionReport())
        self.assertEqual(fixed.graphics[0].top,20)
        body, _, _ = build(fixed)
        self.assertNotIn("D","".join(body.itertext()))
        protected = replace(sheet,links=(Link(sheet.lines[0].box,"#p1"),))
        self.assertEqual(reconstruct_page(protected,10,ConversionReport()).graphics,(box,))

    def test_chain_requires_direction_evidence_and_preserves_each_label(self):
        graphic = Rect(28,20,74,28)
        lines = [line(piece("P",20,19)),line(piece("u",35,15,6)),
                 line(piece("Q",48,19)),line(piece("v",62,15,6)),line(piece("R",77,19))]
        original = page(lines,graphics=(graphic,))
        arrows = ((Rect(30,24,45,24),"←"),(Rect(56,24,72,24),"→"))
        fixed = reconstruct_page(replace(original,arrows=arrows),10,ConversionReport())
        body, _, _ = build(fixed)
        self.assertEqual(["".join(e.itertext()) for e in body.findall(".//{*}mover")],["←u","→v"])
        self.assertFalse(fixed.graphics)
        self.assertEqual(reconstruct_page(original,10,ConversionReport()),original)

    def test_multiple_paths_keep_only_local_ink(self):
        graphic = Rect(45,19,70,31)
        sheet = page([line(piece("From",10,width=24),piece("P",37)),line(piece("v",54,15,6)),
                      line(piece("Q",73),piece("onward",80))],graphics=(graphic,))
        fixed = reconstruct_page(sheet,10,ConversionReport())
        body, _, _ = build(fixed)
        self.assertIsNotNone(body.find(".//{*}p/{*}img"))
        self.assertIn("onward","".join(body.itertext()))
        linked = replace(sheet,links=(Link(graphic,"#p1"),))
        self.assertEqual(reconstruct_page(linked,10,ConversionReport()),linked)

    def test_unreadable_stack_preserves_surrounding_prose(self):
        left = line(piece("Before",10,width=25),piece("u",40),piece("?",41,width=11))
        right = line(piece("v",46),piece("after",56,width=20))
        original = page([left,right])
        fixed = reconstruct_page(original,10,ConversionReport())
        body, _, _ = build(fixed)
        self.assertIn("Before","".join(body.itertext()))
        self.assertIn("after","".join(body.itertext()))
        self.assertIsNotNone(body.find(".//{*}p/{*}img"))

    def test_only_independent_math_gets_display_layout(self):
        standalone = line(piece("m",20),piece("=",30),piece("n.",40))
        prose = line(replace(piece("Compare",20,60,width=40),styles=()),piece("a=b+c+d+e",65,60,width=60))
        body, _, _ = build(page([standalone,prose]))
        first, second = body.findall(".//{*}math")
        self.assertEqual(first.get("display"),"block")
        self.assertEqual("".join(first.itertext()),"m=n.")
        self.assertEqual(second.get("display"),"inline")
        self.assertIsNone(body.find('.//{*}span[@class="expression"]'))
        wide = line(prose.fragments[0],piece("a=b+c+d+e+g+h+i+j+k+l",65,60,width=150))
        body, _, _ = build(page([wide]))
        self.assertIsNotNone(body.find('.//{*}span[@class="expression"]/{*}math'))

    def test_mapping_columns_need_a_real_operator(self):
        prefix = line(piece("T:",10,width=10),piece("·",17,width=3))
        left = line(piece("m",74))
        right = line(piece("n",110))
        arrow = line(piece("⟼",89,width=14))
        sheet = page([prefix,left,arrow,right])
        fixed = reconstruct_page(sheet,10,ConversionReport())
        self.assertEqual(fixed.lines[0].text,"T⁝ m ⟼ n")
        body, _, _ = build(fixed)
        self.assertIn("⟼","".join(body.itertext()))
        ordinary = page([prefix,left,right])
        self.assertEqual(reconstruct_page(ordinary,10,ConversionReport()),ordinary)

    def test_cluster_also_keeps_side_label_on_diagonal_drawing(self):
        graphic = Rect(80,35,160,115)
        inside = [line(piece("w",90,y)) for y in (50,70,90)]
        external = line(piece("R",73,65))
        original = page(inside+[external],graphics=(graphic,))
        from pdf2epub.api import ReflowProfile
        flags = ReflowProfile(allow_detached=lambda *_: True)
        self.assertEqual(reconstruct_page(original,10,ConversionReport()).graphics,(graphic,))
        fixed = reconstruct_page(original,10,ConversionReport(),flags)
        self.assertEqual(fixed.graphics[0].left,73)
        prose = page(inside+[line(piece("word",73,65))],graphics=(graphic,))
        self.assertEqual(reconstruct_page(prose,10,ConversionReport(),flags).graphics,(graphic,))

    def test_detached_raised_reference_requires_a_jump_to_the_note(self):
        ref = piece("2",50,21,4)
        original = page([line(piece("Done.",20,width=30)),line(ref),line(piece("□",270))])
        self.assertEqual(reconstruct_page(original,10,ConversionReport()),original)
        linked = replace(original,links=(Link(ref.box,"#p1",position=(30,400)),))
        fixed = reconstruct_page(linked,10,ConversionReport())
        self.assertEqual(fixed.lines[1].absorbed_by,0)
        body, _, _ = build(fixed)
        self.assertEqual(body.find('.//{*}span[@class="end-mark"]').text,"□")

    def test_label_index_masking_an_arrow(self):
        label = line(piece("v",31,18,5))
        baseline = line(piece("P",20),piece("3",36,20,4,width=3),piece("Q",45))
        sheet = page([label,baseline])
        self.assertEqual(reconstruct_page(sheet,10,ConversionReport()),sheet)
        visible = replace(sheet,arrows=((Rect(30,25,41,25),"←"),))
        self.assertEqual(reconstruct_page(visible,10,ConversionReport()),visible)
