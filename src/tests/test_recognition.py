"""Synthetic source evidence for the built-in recognition plans."""

from dataclasses import replace
from types import SimpleNamespace
import unittest

from pdf2epub.api import ReflowProfile, mathml, parallel_symbol
from pdf2epub.domain import Candidate, Claim, ConversionReport, Line, RawDocument, Rect, Source
from pdf2epub.ownership import resolve_candidates
from pdf2epub.plugins import generic
from pdf2epub.processing import analyze
from pdf2epub.recognition import Request, plan, resolve
from pdf2epub.reconstruction import reconstruct_page
from test_print_layout import page
from test_reconstruction import line, piece
from test_structured import mono


def compile_page(sheet, *args, profile="auto"):
    raw = RawDocument("Sample", "", (sheet,), ())
    ctx = SimpleNamespace(raw_document=raw, config=b"schema=1", render=lambda *a: b"image",
                          analysis=analyze(raw), warn=ConversionReport().warn, jobs=1,
                          recognition=Request.parse(profile, args), unavailable=())
    book = generic.compile(ctx)
    return book.documents[0].root.toxml(), book.records


class RecognitionTests(unittest.TestCase):
    def test_priority_limits_and_dependencies(self):
        old = resolve({"math": False})
        self.assertFalse(old.profile.math_diagrams)
        self.assertTrue(old.profile.code and old.profile.tables)
        config = dict(profile="general", math=False, code="off")
        selected = resolve(config, Request.parse("mathematics", ["math=on"]))
        self.assertEqual([c.mode for c in selected.choices], ["on", "on", "off", "auto"])
        self.assertEqual([c.source for c in selected.choices], ["cli", "profile", "toml", "profile"])
        for setting in [dict(math=False), dict(diagrams=False)]:
            with self.assertRaisesRegex(ValueError, "requires"):
                resolve(setting, Request.parse(None, ["math_diagrams=on"]))
        limits = ReflowProfile(code=False)
        self.assertFalse(resolve({}, Request("computer-science"), limits).profile.code)
        with self.assertRaisesRegex(ValueError, "restricted"):
            resolve({}, Request.parse(None, ["code=on"]), limits)
        for args in [["code=off", "code=auto"], ["diagrams=auto"], ["math=true"]]:
            with self.assertRaises(ValueError):
                Request.parse(None, args)

    def test_plan_is_deterministic_and_reports_unavailable_evidence(self):
        raw = RawDocument("Demo", "", (page([Line(Rect(0, 0, 90, 10), "text", 0)]),
                                       page([line(piece("x=y"))], 2)), ())
        selected = resolve({}, Request("auto"))
        frozen = plan(raw, selected, ("strokes.unavailable",))
        self.assertEqual(frozen.analysis()["candidate_pages"]["math"], [2])
        self.assertEqual(frozen.analysis()["unavailable"], ("strokes.unavailable",))
        self.assertFalse(frozen.flags(frozen.evidence[0]).math)
        self.assertTrue(frozen.flags(frozen.evidence[1]).math)
        self.assertEqual(frozen.record(), plan(raw, selected).record())

    def test_edition_can_declare_evidence_before_decoding(self):
        plain = page([Line(Rect(5, 20, 16, 30), "v", 0)])
        raw = RawDocument("Example", "", (plain,), ())
        edition = ReflowProfile(math_sources=lambda p: (0,))
        selected = resolve({}, Request("auto"), edition)
        self.assertEqual(plan(raw, selected).math_regions(), {1: frozenset({0})})
        invalid = replace(edition, math_sources=lambda p: (2,))
        with self.assertRaisesRegex(ValueError, "math source"):
            plan(raw, resolve({}, Request("auto"), invalid))
        disabled = resolve({"math": False}, Request("auto"), invalid)
        self.assertFalse(plan(raw, disabled).evidence[0].math)

    def test_math_diagrams_auto_requires_aware_edition(self):
        profile = ReflowProfile(prepare_page=lambda p, _: p)
        with self.assertRaisesRegex(ValueError, "math_diagrams"):
            resolve({}, Request("auto"), profile)
        self.assertTrue(resolve({}, Request("auto"), replace(profile, recognition_aware=True)).profile.math)

    def test_callback_cannot_reintroduce_disabled_labels(self):
        source = page([line(piece("→"))])

        def label(sheet, flags):
            return replace(sheet, lines=(line(replace(sheet.lines[0].fragments[0], above="k")),))

        policy = ReflowProfile(prepare_page=label, recognition_aware=True, math_diagrams=False)
        with self.assertRaisesRegex(ValueError, "math_diagrams disabled"):
            reconstruct_page(source, 10, ConversionReport(), policy)

    def test_math_is_never_reactivated_by_output(self):
        sheet = page([line(piece("v=w", width=17))])
        self.assertIn("<math", compile_page(sheet)[0])
        xml, records = compile_page(sheet, "math=off")
        self.assertNotIn("<math", xml)
        self.assertNotIn("inline_math", [r["kind"] for r in records])

    def test_fraction_is_never_flattened(self):
        stack = replace(piece("38", 20, 24, 14),
                        digit_stack=(Rect(20, 24, 25, 30), Rect(20, 32, 25, 38)))
        sheet = replace(page([line(stack, piece("38", 42, 26, width=10))]),
                        strokes=(Rect(20, 31, 25, 31),))
        self.assertIn("<mfrac>", compile_page(sheet)[0])
        xml, _ = compile_page(sheet, "math=off")
        self.assertIn("<img", xml)
        self.assertEqual(xml.count("38"), 1)
        self.assertNotIn("<math", xml)

        self.assertIn('alt="3/8"', xml)
        missing, _ = compile_page(replace(sheet, strokes=()))
        self.assertIn("stacked digits", missing)
        self.assertNotIn("<mfrac", missing)

    def test_code_wins_over_math_and_keeps_indentation(self):
        sheet = page([mono(30, [(10, "if (a != b)")]), mono(42, [(20, "a = b * 2;")])])
        xml, records = compile_page(sheet, profile="mathematics")
        self.assertTrue(any(r.get("reason") == "owned_by_code" for r in records))
        self.assertIn("<code>if (a != b)\n  a = b * 2;</code>", xml)
        xml, _ = compile_page(sheet, "code=off", "math=on")
        self.assertNotIn("<math", xml)
        self.assertIn("<figure", xml)

    def test_mixed_page_keeps_code_and_math_separate(self):
        sheet = page([line(piece("r=s", y=34, width=15)),
                      mono(90, [(10, "if ok:")]), mono(102, [(20, "emit()")])])
        xml, _ = compile_page(sheet)
        self.assertIn("<math", xml)
        self.assertIn("<code>if ok:\n  emit()</code>", xml)
        no_math, _ = compile_page(sheet, "math=off")
        self.assertNotIn("<math", no_math)
        self.assertIn("<code>", no_math)
        listing = page([mono(30, [(15, "10:05")]), mono(44, [(15, "11:03")])])
        self.assertNotIn("<code>", compile_page(listing, "code=on")[0])

    def test_tables_can_be_disabled(self):
        rows = (("Type", "Score"), ("Blue", "9"), ("Red", "4"))
        sheet = page([Line(Rect(x, y, x+36, y+10), text, n)
                      for n, row in enumerate(rows) for y in [50+13*n]
                      for x, text in zip((18, 105), row)])
        self.assertIn("<table>", compile_page(sheet)[0])
        xml, _ = compile_page(sheet, "tables=off")
        self.assertIn("<figure", xml)
        self.assertNotIn("<table", xml)

    def test_disjoint_intervals_and_conflicts(self):
        def proposal(start, stop):
            source = Source(1, Rect(0, 0, 20, 10), (0,))
            return Candidate("math", Claim(1, (0,), ((0, 0, start, stop),)), "test", (), source)
        a, b, c = proposal(1, 3), proposal(3, 5), proposal(4, 6)
        for order in [(a, a, b, c), (c, b, a)]:
            report = ConversionReport()
            self.assertEqual(list(resolve_candidates(order, report)), [a])
            self.assertEqual(len(report.records), 2)

    def test_parallel_shafts_require_direction_spacing_and_endpoints(self):
        axis = Rect(18, 50, 52, 50)
        second = Rect(18, 55, 52, 55)
        self.assertEqual(parallel_symbol((axis, "→"), (second, "→"), 12), "⇉")
        for other in ((second, "←"), (axis, "→"), (replace(second, left=15), "→")):
            self.assertIsNone(parallel_symbol((axis, "→"), other, 12))

    def test_label_evidence_and_direction(self):
        index = line(piece("u", 51, 18, 5, 4))
        base = line(piece("K", 40), piece("9", 55, 20, 4, 3), piece("L", 68))
        prime = line(piece("t", 53, 18, 5, 4), piece("′", 57, 16, 4, 2))
        shaft = line(piece("−→", 50, 21, 8, 12))
        for top, bottom, direction, marker in [(index, base, "←", "<msub>"), (prime, shaft, "→", "<msup>")]:
            sheet = replace(page([top, bottom]), arrows=((Rect(50, 25, 62, 25), direction),))
            profile = resolve({}, Request("mathematics")).profile
            result = reconstruct_page(sheet, 10, ConversionReport(), profile)
            expression, = [w.expression for w in result.lines[1].fragments if w.expression]
            self.assertIn(marker, mathml(expression))
            self.assertIn(direction, mathml(expression))
            prior = line(piece("body", 50, top.box.top-9.6, width=25))
            adjacent = replace(sheet, lines=(prior, top, bottom))
            rebuilt = reconstruct_page(adjacent, 10, ConversionReport(), profile)
            self.assertEqual(rebuilt.lines[1].absorbed_by, 2)
            touching = line(piece("body", 50, top.box.top-6, width=25))
            for sample, policy in [(replace(sheet, arrows=()), profile),
                                   (replace(sheet, lines=(touching, top, bottom)), profile),
                                   (replace(sheet, lines=(top, top, bottom)), profile),
                                   (sheet, replace(profile, math_diagrams=False))]:
                result = reconstruct_page(sample, 10, ConversionReport(), policy)
                self.assertFalse(any(w.expression for l in result.lines for w in l.fragments))
