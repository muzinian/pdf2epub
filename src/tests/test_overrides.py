import unittest
from pdf2epub.domain import ConversionReport, Page, RawDocument, Rect, Source
from pdf2epub.plugins.generic import prepare


class OverrideTests(unittest.TestCase):
    def setUp(self):
        self.report = ConversionReport()
        self.bounds = Rect(0, 0, 200, 300)
        self.image = Rect(5, 10, 50, 80)

    def resolve(self, selector, *areas):
        page = Page(1, "1", self.bounds, 0, (), (), areas)
        raw = RawDocument("", "", (page,), ())
        data = f"""schema=1
[[render.overrides]]
page=1
dpi=300
{selector}
"""
        stats = dict(body_height_pt=10, recommended_output_dpi=216)
        settings = prepare(raw, stats, data.encode(), self.report.warn)
        settings.match_page(1, areas)
        return settings.output_dpi(Source(1, self.image))

    def test_unknown_selector_never_widens_to_page(self):
        for selector in ("regoin=1", "region=2", "bounds=[0,0,999,2]", "bounds=[false,2,3,4]"):
            self.assertEqual(self.resolve(selector, self.image), 216)

    def test_small_drift_requires_a_unique_candidate(self):
        rule = "bounds=[5.1,10,50,80]"
        self.assertEqual(self.resolve(rule, self.image), 300)
        self.assertEqual(self.resolve(rule, self.image, Rect(5.2,10,50,80)), 216)

    def test_exact_match_beats_adjacent_candidate(self):
        self.assertEqual(self.resolve("bounds=[5,10,50,80]", Rect(5.2,10,50,80), self.image), 300)
