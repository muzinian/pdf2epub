import unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

from pdf2epub import passes
from pdf2epub.api import CheckContext, CheckResult, Diagnostic, ValidationPass
from pdf2epub.domain import ConversionReport
from pdf2epub.pipeline import outcome


class PassTests(unittest.TestCase):
    def setUp(self):
        self.report = ConversionReport()

    def test_source_discounts_only_the_confirmed_occurrence_of_a_folio(self):
        doc = ET.fromstring('<html><body><span id="p1"/><p>7 Topic</p></body></html>')
        page = SimpleNamespace(lines=[SimpleNamespace(text="7 Topic 7")])
        ctx = CheckContext(epub=Path("book.epub"), inspection=({"page": doc}, ["page"], []),
                           raw_document=SimpleNamespace(pages=[page]),
                           records=(dict(kind="contents", page=1, printed_label="7"),))
        self.assertEqual(list(passes.source(ctx)), [])
        doc.find(".//p").text = "Topic"
        issue, = passes.source(ctx)
        self.assertEqual(issue.details["missing"], 1)

    def evaluate(self, result, *, building=True):
        check = ValidationPass("demo", lambda ctx: result, mandatory=True)
        plugin = SimpleNamespace(validation_passes=lambda: [check])
        ctx = CheckContext(epub=Path("book.epub"), inspection=({}, [], []),
                           compilation=object() if building else None)
        passes.run(ctx, plugin, self.report, Path("."), 0, ())
        return self.report.records[-1]["status"]

    def test_mandatory_skip_blocks_build_in_any_language(self):
        with self.assertRaisesRegex(ValueError, "demo"):
            self.evaluate(CheckResult.skip("缺少记录"))
        self.assertEqual(self.report.records[-1]["status"], "FAIL")

    def test_standalone_skip_is_visible(self):
        self.assertEqual(self.evaluate(CheckResult.skip("缺少记录"), building=False), "SKIP")

    def test_warning_text_cannot_skip_a_check(self):
        result = CheckResult.review([Diagnostic("demo.sample", "SKIP: text", page=4)])
        self.assertEqual(self.evaluate(result), "WARNING")
        self.assertEqual(self.report.findings[0]["page"], 4)

    def test_failure_is_reported_before_raising(self):
        with self.assertRaisesRegex(ValueError, "broken"):
            self.evaluate(CheckResult.fail("broken"))
        self.assertEqual(self.report.records[0]["status"], "FAIL")

    def test_informational_record_does_not_reduce_quality(self):
        self.report.warn(1, "info", severity="info", code="sample.info")
        self.assertEqual(outcome({}, self.report, "published")["quality"], "ok")
