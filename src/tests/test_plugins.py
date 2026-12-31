"""Exercise external entries with the same pipeline and linker as the CLI."""

import ast
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from pdf2epub import passes, pipeline
from pdf2epub.api import Reference, Symbol, UnsupportedLayout
from pdf2epub.domain import ConversionReport, Line, Link, Page, RawDocument, Rect
from pdf2epub.epub.writer import link
from pdf2epub.loader import load
from pdf2epub.recognition import Request
from pdf2epub.plugins import generic
from pdf2epub.verify import verify
from pdf2epub.workspace import clean_book

EXAMPLES = Path(__file__).parent / "plugins"


def fixture():
    box = Rect(20, 50, 200, 70)
    page = Rect(0, 0, 300, 500)

    def single(n, text, links=()):
        return Page(n, str(n), page, 0, (Line(box, text, 0),), links)

    return RawDocument(
        "Demo",
        "Author",
        (single(1, "See chapter", (Link(box, "#p2"),)), single(2, "Two"), single(3, "Three")),
        ((1, 1, "Start"),),
    )


class ExternalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / "demo.pdf"
        self.source.write_bytes(b"fixture")
        self.output = self.source.with_suffix(".epub")
        self.root = self.source.parent / ".pdf2epub"
        self.raw = fixture()
        self.scan = self.enterContext(
            patch("pdf2epub.pdf.scan_graphics", side_effect=lambda raw, *a: raw)
        )
        self.enterContext(
            patch("pdf2epub.pipeline.renderer", return_value=lambda *a, **k: b"replacement")
        )
        self.plugin = load(EXAMPLES / "text_fix.py", generic)

    def run_book(self, plugin=None, **kw):
        def check(context, compiler, report, folder):
            self.book = context.compilation
            passes.run(context, compiler, report, folder, 0, ())

        pipeline.run(
            self.source,
            self.output,
            plugin or self.plugin,
            generic=generic,
            checks=check,
            extract=lambda *a: self.raw,
            **kw,
        )

    def state(self):
        return json.loads((self.root / "metadata.json").read_text())

    def test_delegated_correction_and_final_scan(self):
        self.run_book(recognition=Request.parse("mathematics", ["math_diagrams=off"]))
        self.scan.assert_called_once()
        records = json.loads((self.root / "report.json").read_text())["records"]
        self.assertEqual([r["math_diagrams"] for r in records if r.get("kind") == "recognition"], [False])
        self.assertIn("verified", [r["status"] for r in records if r.get("kind") == "source_coverage"])
        self.assertIn(b"See appendix", ZipFile(self.output).read("p1.xhtml"))

    def test_preview_does_not_force_delegation_or_edit_settings(self):
        self.run_book(prepare_only=True, recognition=Request("general"))
        pending = json.loads((self.root / "analysis.json").read_text())["recognition"]
        self.assertEqual(pending["status"], "pending")
        self.scan.assert_not_called()
        self.run_book(generic, prepare_only=True, recognition=Request("general"))
        active = json.loads((self.root / "analysis.json").read_text())["recognition"]
        self.assertEqual(active["plan"]["profile"], "general")
        self.assertFalse(active["plan"]["math_diagrams"])
        self.assertNotIn("profile", (self.root / "configs/generic.toml").read_text())
        self.scan.assert_called_once()
        self.assertFalse(self.output.exists())

    def test_only_selected_delegation_supplies_decisions(self):
        def choose(context):
            unused = context.compile_generic()
            unused.records.append({"kind": "discarded"})
            return context.compile_generic()

        with patch.object(self.plugin, "compile", choose):
            self.run_book(recognition=Request("auto"))
        self.scan.assert_called_once()
        records = json.loads((self.root / "report.json").read_text())["records"]
        kinds = [r.get("kind") for r in records]
        self.assertEqual(kinds.count("recognition"), 1)
        self.assertNotIn("discarded", kinds)

    def test_independent_rejects_unsupported_options_without_scan(self):
        with self.assertRaisesRegex(ValueError, "Independent compiler"):
            self.run_book(load(EXAMPLES / "independent.py", generic), recognition=Request("auto"))
        self.scan.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_fallback_preserves_per_call_choices(self):
        with patch.object(self.plugin, "compile", side_effect=UnsupportedLayout("layout")):
            self.run_book(recognition=Request.parse(None, ["tables=off"]))
        self.scan.assert_called_once()
        record, = [r for r in self.book.records if r["kind"] == "recognition"]
        self.assertEqual(record["passes"]["tables"]["source"], "cli")
        self.assertFalse(record["tables"])

    def test_source_coverage_requires_history_and_an_intact_ledger(self):
        from pdf2epub.api import CheckContext

        self.assertEqual(passes.ownership(CheckContext(epub=self.output, inspection=None)).status, "SKIP")

        def discard(context):
            book = context.compile_generic()
            book.records.clear()
            return book

        with patch.object(self.plugin, "compile", discard):
            with self.assertRaisesRegex(ValueError, "ownership records"):
                self.run_book()
            self.assertFalse(self.output.exists())

    def test_final_carrier_check_at_level_zero(self):
        def corrupt(context):
            book = context.compile_generic()
            node = book.documents[1].root.getElementsByTagName("p")[0]
            if duplicate:
                node.parentNode.appendChild(node.cloneNode(True))
            else:
                node.parentNode.removeChild(node)
            return book

        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), patch.object(self.plugin, "compile", corrupt):
                with self.assertRaisesRegex(ValueError, "carrier"):
                    self.run_book()
                self.assertFalse(self.output.exists())

    def test_text(self):
        self.run_book()
        docs, _, _ = verify(self.output)
        a = docs["p1.xhtml"].find(".//{*}a")
        self.assertEqual((a.text, a.get("href")), ("See appendix", "p2.xhtml#p2"))
        self.assertFalse(hasattr(self.book, "publish"))
        self.assertIsNone(self.book.find(text="missing"))
        self.assertTrue(self.book.diagnostics)

    def test_image(self):
        from pdf2epub.api import Resource

        original = generic.compile

        def shared(ctx):
            b = original(ctx)
            uri = b.add_resource(Resource("i1", b"original"))
            for part in b.documents[:2]:
                node = part.root.ownerDocument.createElementNS(part.root.namespaceURI, "img")
                node.setAttribute("src", uri)
                part.root.getElementsByTagName("body")[0].appendChild(node)
            return b

        with patch.object(generic, "compile", shared):
            self.run_book(load(EXAMPLES / "image_fix.py", generic))
        docs, _, _ = verify(self.output)
        with ZipFile(self.output) as z:
            for name, expected in [("p1.xhtml", b"replacement"), ("p2.xhtml", b"original")]:
                self.assertEqual(z.read(docs[name].find(".//{*}img").get("src")), expected)

    def test_links(self):
        self.run_book(load(EXAMPLES / "link_fix.py", generic))
        result = link(self.book, ConversionReport(), filenames={"p3": "new"})
        self.assertIn(b'href="new.xhtml#p3"', result["p1.xhtml"])
        self.assertIn(b'href="p3.xhtml#p3"', ZipFile(self.output).read("p1.xhtml"))
        for n in [3, 2]:
            self.book.register_symbol(Symbol(f"s{n}", f"p{n}", f"p{n}", ("same",)))
        node = self.book.find(text="See chapter").parentNode
        for ref, expected in [
            (Reference(alias="same"), b"p2.xhtml#p2"),
            (Reference(alias="same", pdf="p3"), b"p3.xhtml#p3"),
        ]:
            self.book.add_reference(node, ref)
            self.assertIn(expected, link(self.book, ConversionReport())["p1.xhtml"])
        self.book.add_reference(node, Reference(alias="unknown", source_page=1))
        report = ConversionReport()
        self.assertIn(b"<p>See chapter</p>", link(self.book, report)["p1.xhtml"])
        self.assertIn(dict(kind="unresolved", page=1, target="unknown"), report.records)
        self.assertEqual(report.findings[0]["page"], 1)
        self.book.add_reference(node, Reference(manual="missing", pdf="p2", alias="same"))
        self.assertIn(b"p2.xhtml#p2", link(self.book, ConversionReport())["p1.xhtml"])
        self.book.add_reference(node, Reference(target="missing", required=True))
        with self.assertRaises(ValueError):
            link(self.book, ConversionReport())

    def test_independent(self):
        with patch.object(generic, "compile", side_effect=AssertionError):
            self.run_book(load(EXAMPLES / "independent.py", generic))
        self.assertFalse(self.scan.called)
        split = link(self.book, ConversionReport(), split_before={"end": {"p3"}})
        self.assertIn(b"end_2.xhtml#p3", split["intro.xhtml"])
        self.assertIn(b'id="p3"', split["end_2.xhtml"])
        self.assertNotIn(b'id="p3"', split["end.xhtml"])
        self.assertIn(b"intro.xhtml#p1", split["end_2.xhtml"])
        self.assertIn(b"end_2.xhtml#p3", split["nav.xhtml"])
        renamed = link(self.book, ConversionReport(), filenames={"intro": "first", "end": "last"})
        self.assertIn(b"last.xhtml#p3", renamed["first.xhtml"])
        self.assertIn(b"first.xhtml#p1", renamed["last.xhtml"])
        self.assertIn(b"last.xhtml#p3", renamed["nav.xhtml"])
        docs, spine, _ = verify(self.output)
        self.assertEqual(spine, ["intro.xhtml", "end.xhtml"])
        self.assertEqual(docs[spine[0]].find(".//{*}a").get("href"), "end.xhtml#p3")

    def test_binding_and_failure(self):
        self.run_book(prepare_only=True)
        self.assertNotIn("plugin", self.state())
        self.run_book()
        settings = self.root / "configs/text_fix.toml"
        settings.write_bytes(b"# personal\n" + settings.read_bytes())
        before = settings.read_bytes()
        other = load(EXAMPLES / "link_fix.py", generic)
        self.run_book(other, overwrite=True)
        self.assertEqual(self.state()["plugin"], "text_fix")
        saved = self.state(), self.output.read_bytes()
        with patch.object(other, "compile", side_effect=NameError("bug")):
            with self.assertRaises(NameError):
                self.run_book(other, bind=True, overwrite=True)
        self.assertEqual(saved, (self.state(), self.output.read_bytes()))
        with patch.object(other, "compile", side_effect=UnsupportedLayout()):
            self.run_book(other, bind=True, overwrite=True)
        self.assertEqual(self.state()["plugin"], "text_fix")
        self.run_book(other, bind=True, overwrite=True)
        self.assertEqual(self.state()["plugin"], "link_fix")
        self.assertEqual(settings.read_bytes(), before)
        self.run_book(generic, overwrite=True)
        self.assertEqual(self.state()["plugin"], "link_fix")
        clean_book(self.source)
        self.assertFalse(self.root.exists())
        self.assertTrue(self.output.exists())

    def test_publication_survives_prepare_failure_and_old_report_upgrade(self):
        from pdf2epub.workspace import published_report

        self.run_book()
        success = self.root / "published.json"
        last = self.root / "report.json"
        previous = json.loads(success.read_text())
        self.assertEqual(previous["quality"], "ok")
        self.assertEqual(previous, json.loads(last.read_text()))
        success.unlink()  # Simulate an older workspace with only report.json.
        self.run_book(prepare_only=True)
        self.assertEqual(json.loads(last.read_text())["status"], "prepared")
        self.assertEqual(published_report(self.root), previous)
        with patch.object(self.plugin, "compile", side_effect=ValueError("broken")):
            with self.assertRaisesRegex(ValueError, "broken"):
                self.run_book(overwrite=True)
        self.assertEqual(json.loads(last.read_text())["quality"], "failed")
        self.assertEqual(published_report(self.root), previous)

    def test_binding_reminder_is_not_a_fallback(self):
        self.run_book()
        with patch("builtins.print") as output:
            self.run_book(generic, overwrite=True)
        self.assertIn("text_fix", str(output.call_args_list))
        published = json.loads((self.root / "published.json").read_text())
        self.assertEqual(published["quality"], "warning")
        self.assertFalse(published["degraded"])
        self.assertEqual(published["effective_plugin"], "generic")
        self.assertEqual(self.state()["plugin"], "text_fix")

    def test_link_and_whole_book_fallback(self):
        original = self.plugin.compile

        def unresolved(context):
            book = original(context)
            anchor = book.find(text="See appendix").parentNode
            book.add_reference(anchor, Reference(alias="unknown", source_page=1))
            return book

        success = self.root / "published.json"
        with patch.object(self.plugin, "compile", unresolved):
            self.run_book()
        self.assertEqual(json.loads(success.read_text())["quality"], "partial_fallback")
        with patch.object(self.plugin, "compile", side_effect=UnsupportedLayout("unsupported")):
            self.run_book(overwrite=True)
        self.assertEqual(json.loads(success.read_text())["quality"], "generic_fallback")

    def test_only_owned_interrupted_cache_is_reclaimed(self):
        self.run_book()
        cache = self.root / "cache"
        for name, marker in [
            ("scratch-old", self.state()["sha256"]),
            ("scratch-other", "0" * 64),
            ("scratch-unknown", None),
        ]:
            folder = cache / name
            folder.mkdir()
            if marker:
                (folder / ".pdf2epub-owner").write_text(marker)
        (cache / "scratch-link").symlink_to(self.source.parent, target_is_directory=True)
        self.run_book(prepare_only=True)
        self.assertEqual(
            {p.name for p in cache.iterdir()}, {"scratch-other", "scratch-unknown", "scratch-link"}
        )
        self.assertTrue(self.output.is_file())

    def test_fallback_uses_scanned_analysis_for_checks_and_disk(self):
        from dataclasses import replace

        scanned = replace(self.raw, pages=tuple(
            replace(page, graphics=(Rect(10, 200, 18, 210),)) for page in self.raw.pages
        ))
        self.scan.side_effect = lambda *args: scanned
        with patch.object(self.plugin, "compile", side_effect=UnsupportedLayout("test")), \
                patch.object(passes, "run") as checks:
            self.run_book()
        ctx = checks.call_args.args[0]
        self.assertEqual(ctx.raw_document.pages, scanned.pages)
        self.assertEqual(ctx.analysis["recommended_output_dpi"], 288)
        self.assertEqual(json.loads((self.root / "analysis.json").read_text())["recommended_output_dpi"], 288)
        self.scan.assert_called_once()

    def test_legacy(self):
        self.run_book()
        p = self.root / "configs/text_fix.toml"
        old = self.root / "book.toml"
        p.rename(old)
        old.write_bytes(b"# prior\n" + old.read_bytes())
        state = self.state()
        state.pop("configs")
        state["api"] = 1
        (self.root / "metadata.json").write_text(json.dumps(state))
        self.run_book(overwrite=True)
        self.assertEqual(old.read_bytes(), p.read_bytes())

    def test_preflight(self):
        self.run_book()
        self.scan.reset_mock()
        with self.assertRaisesRegex(ValueError, "OUTPUT_EXISTS"):
            self.run_book()
        self.scan.assert_not_called()

        def approve(p):
            p.write_bytes(b"new content")
            return True

        with self.assertRaisesRegex(ValueError, "Output changed"):
            self.run_book(ask=approve)
        self.assertEqual(self.output.read_bytes(), b"new content")

    def test_broken_and_unselected(self):
        p = self.source.parent / "bad.py"
        p.write_text("raise RuntimeError('never execute')")
        self.assertIs(load(None, generic), generic)
        self.run_book(generic)
        p.write_text("id='old'\napi_version=1")
        with self.assertRaisesRegex(ValueError, "api_version=2"):
            load(p, generic)

    def test_plugin_imports(self):
        for p in EXAMPLES.glob("*.py"):
            for n in ast.walk(ast.parse(p.read_text())):
                if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("pdf2epub"):
                    self.assertEqual(n.module, "pdf2epub.api")
                if isinstance(n, ast.Import):
                    self.assertFalse(
                        any(
                            a.name.startswith("pdf2epub") and a.name != "pdf2epub.api"
                            for a in n.names
                        )
                    )

    def test_pixel_edges_round_trip_without_enlarging_the_crop(self):
        for dpi in (96, 126, 180, 216, 300):
            scale = dpi / 72
            for n in range(1, 2500):
                box = Rect(n / scale, 0, (n + 1) / scale, 1)
                self.assertEqual(box.pixels(dpi)[::2], (n, n + 1))
        self.assertEqual(Rect(0.99, 2.1, 3.01, 4.9).pixels(72), (0, 2, 4, 5))

    def test_snapping_never_collapses_positive_axes_or_expands_empty_ones(self):
        from math import nextafter

        lo, hi = nextafter(1.0, 0.0), nextafter(1.0, 2.0)
        self.assertEqual(Rect(lo, 0.4, hi, 0.4).pixels(72), (0, 0, 2, 0))
        self.assertEqual(Rect(1.4, lo, 1.4, hi).pixels(72), (1, 0, 1, 2))

    def test_invalid_configuration_keeps_previous_publication(self):
        self.run_book(generic)
        path = self.root / "configs/generic.toml"
        original = self.state(), self.output.read_bytes()
        self.scan.reset_mock()
        for data in (b"[render", b"schema=true", b"schema=2", b"bad=1", b"\xff"):
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "generic.toml"):
                self.run_book(generic, overwrite=True)
            with self.assertRaisesRegex(ValueError, "generic.toml"):
                self.run_book(generic, prepare_only=True)
            finding = json.loads((self.root / "report.json").read_text())["findings"][-1]
            self.assertEqual(finding["severity"], "error")
            self.assertEqual(finding["path"], str(path))
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(original, (self.state(), self.output.read_bytes()))

        self.scan.assert_not_called()

    def test_field_warning_is_locatable(self):
        self.run_book(generic, prepare_only=True)
        path = self.root / "configs/generic.toml"
        data = b"schema=1\n[render]\noutput_dpi=0\n"
        path.write_bytes(data)
        self.run_book(generic)
        report = json.loads((self.root / "report.json").read_text())
        finding = next(w for w in report["findings"] if w.get("field") == "render.output_dpi")
        self.assertEqual(finding["path"], str(path))
        self.assertEqual(finding["value"], 0)
        self.assertEqual(finding["severity"], "warning")
        self.assertTrue(finding["action"])
        self.assertEqual(path.read_bytes(), data)

    def test_field_errors_are_local(self):
        from pdf2epub.processing import analyze
        from pdf2epub.domain import Source

        config = b"""schema=1
[render]
output_dpi=0
unknown=true
[[render.overrides]]
page=1
dpi=-1
[[render.overrides]]
page=2
dpi=180
extra=1
[[render.overrides]]
page=2
dpi=180
"""
        report = ConversionReport()
        stats = analyze(self.raw)
        rules = generic.prepare(self.raw, stats, config, report.warn)
        for page, expected in [(1, stats["recommended_output_dpi"]), (2, 180)]:
            self.assertEqual(
                rules.output_dpi(Source(page, self.raw.pages[page - 1].bounds)), expected
            )
        self.assertEqual(
            {w["field"] for w in report.findings},
            {
                "render.output_dpi",
                "render.unknown",
                "render.overrides[1].dpi",
                "render.overrides[2].extra",
            },
        )

    def test_required_manual_cannot_redirect(self):
        self.run_book(load(EXAMPLES / "link_fix.py", generic))
        node = self.book.find(text="See chapter").parentNode
        self.book.add_reference(
            node, Reference(manual="missing", pdf="p2", fallback="p3", required=True)
        )
        with self.assertRaisesRegex(ValueError, "required manual"):
            link(self.book, ConversionReport())

    def test_invalid_rectangle(self):
        for left in [float("nan"), float("inf"), 2]:
            with self.assertRaises(ValueError):
                Rect(left, 0, 1, 2)
