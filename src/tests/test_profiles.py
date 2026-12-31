"""Synthetic recognition and isolation checks. No external edition required."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from xml.etree import ElementTree as ET

from pdf2epub.api import ReflowProfile, Token, mathml, render_inline
from pdf2epub.compiler import Compiler
from pdf2epub.domain import ConversionReport, Link, RawDocument, Rect
from pdf2epub.plugins import generic
from pdf2epub.processing import analyze
from pdf2epub.reconstruction import reconstruct_page
from test_print_layout import page
from test_reconstruction import line, piece


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.sheet = page([line(piece("u=v", width=20))])
        self.raw = RawDocument("Example", "", (self.sheet,), ())

    def test_configuration_is_strict_and_local(self):
        def settings(extra=b""):
            return generic.prepare(self.raw, analyze(self.raw), b"schema=1\n"+extra).profile

        self.assertFalse(settings(b"[recognition]\nmath=false").math)
        self.assertEqual(settings(), ReflowProfile())
        for bad in (b"recognition=1", b"[recognition]\nmath=0", b'[recognition]\ndiagrams="false"'):
            with self.assertRaises(ValueError):
                settings(bad)

    def test_math_labels_inside_diagram_do_not_license_prose_outside(self):
        graphic = Rect(80,35,160,115)
        nodes = [line(piece("uvw",90,y,width=20)) for y in (50,70,90)]
        for label, top in (("P",22), ("NOTE",35)):
            sheet = page(nodes + [line(piece(label,100,22))], graphics=(graphic,))
            self.assertEqual(reconstruct_page(sheet, 10, ConversionReport()).graphics, (graphic,))
            flags = ReflowProfile(allow_detached=lambda *_: True)
            self.assertEqual(reconstruct_page(sheet, 10, ConversionReport(), flags).graphics[0].top, top)

    def test_region_joins_whole_graphics_once_and_obeys_switch(self):
        boxes = (Rect(60,90,128,130), Rect(65,143,126,165))
        area = Rect(58,80,130,180)
        sheet = page([line(piece("Q",80,167))], graphics=boxes)
        flags = ReflowProfile(figure_regions=lambda _: (area,))
        log = ConversionReport()
        result = reconstruct_page(sheet, 10, log, flags)
        self.assertEqual(result.graphics, (area,))
        self.assertEqual(result.lines, sheet.lines)
        self.assertEqual([r["bounds"] for r in log.records if r["kind"] == "edition_region"],
                         [vars(area)])
        disabled = replace(flags, diagrams=False)
        self.assertEqual(reconstruct_page(sheet, 10, log, disabled), sheet)

    def test_region_cannot_clip_or_cover_protected_content(self):
        box = Rect(40,50,90,100)
        area = Rect(30,40,110,140)
        sheet = page([], graphics=(box,))
        protected = line(piece("r",50,110))
        for source, bad in (
                (sheet, Rect(41,50,90,100)), (sheet, Rect(30,40,400,140)),
                (sheet, Rect(140,50,200,100)),
                (replace(sheet, links=(Link(protected.box, "#p1"),)), area),
                (replace(sheet, lines=(replace(protected, mono=True),)), area)):
            flags = ReflowProfile(figure_regions=lambda _: (bad,))
            with self.assertRaisesRegex(ValueError, "Invalid figure region"):
                reconstruct_page(source, 10, ConversionReport(), flags)

    def test_structured_labels_keep_script_roles_and_plain_identifiers(self):
        op = Token("⇇", above=(Token("q"), Token("′", script="sup")),
                   below=(Token("v"), Token("3", script="sub")))
        xml = ET.fromstring(mathml([op]))
        pair = xml.find(".//{*}munderover")
        self.assertEqual(xml.get("alttext"), "⇇[q′,v3]")
        self.assertEqual(pair[1].findtext(".//{*}msub/{*}mn"), "3")
        self.assertEqual(pair[2].findtext(".//{*}msup/{*}mo"), "′")
        self.assertIn("<mi>v3</mi>", mathml([Token("→", above="v3")]))
        with self.assertRaises(ValueError):
            mathml([Token("→", above=(Token("r", script="sub"),))])

    def test_diagram_switch_prevents_chain_consumption(self):
        box = Rect(28,20,47,28)
        sheet = replace(page([line(piece("P",20,19)), line(piece("Q",48,19))]),
                        graphics=(box,), arrows=((Rect(30,24,45,24),"→"),))
        for profile in (ReflowProfile(math=False), ReflowProfile(diagrams=False)):
            self.assertEqual(reconstruct_page(sheet, 10, ConversionReport(), profile), sheet)
        self.assertFalse(reconstruct_page(sheet, 10, ConversionReport()).graphics)

    def test_profile_uses_edition_config_once_without_loading_generic_config(self):
        plugin = SimpleNamespace(id="example")
        configs = Mock(report=ConversionReport())
        configs.load.return_value = Path("example.toml"), b"schema=1\n[recognition]\nmath=false"
        compiler = Compiler(generic, configs, None, None, 1, self.raw, Mock())
        compiler.scanned = self.raw
        ctx = compiler.prepare(plugin)
        callback = Mock(side_effect=lambda p, flags: p)
        book = ctx.compile_generic(profile=ReflowProfile(prepare_page=callback, diagrams=False))
        configs.load.assert_called_once()
        flags = callback.call_args.args[1]
        self.assertFalse(flags.math or flags.diagrams)
        self.assertFalse(any(doc.root.getElementsByTagName("math") for doc in book.documents))
        ctx.compile_generic()
        self.assertIs(configs.load.call_args.args[0], generic)
        self.assertEqual(callback.call_count, 1)

    def test_invalid_ownership_and_page_changes_are_rejected(self):
        for changed in (replace(self.sheet, number=4), replace(self.sheet, lines=()),
                        replace(self.sheet, lines=(replace(self.sheet.lines[0], absorbed_by=0),)),
                        replace(self.sheet, graphics=(Rect(1,2,3,4),))):
            profile = ReflowProfile(prepare_page=lambda *_: changed)
            with self.assertRaises(ValueError):
                profile.prepare(self.sheet, ConversionReport())

    def test_explicit_expression_preserves_lowercase_operands(self):
        tokens = tuple(map(Token, ("a", "◦", "b", "=", "u")))
        word = replace(piece("a◦b=u"), expression=tokens, styles=())
        root = ET.fromstring(render_inline([("", word, "")]))
        self.assertEqual("".join(root.itertext()), word.text)
        self.assertEqual(len(root.findall(".//{*}mi")), 3)

    def test_label_order_and_accent_scope(self):
        parts = (Token("P"), Token("⇉", above="u", below="v"),
                 Token("ab", accent="̃", children=(Token("a"), Token("b"))), Token("c"))
        root = ET.fromstring(mathml(parts))
        self.assertEqual([n.text for n in root.find(".//{*}munderover")], ["⇉","v","u"])
        self.assertEqual("".join(root.find(".//{*}mover").itertext()), "ab~")
