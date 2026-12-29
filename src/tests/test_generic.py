"""Small offline PDF fixtures with text, vector graphics, links and no outline."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pdf2epub.workspace import check_target, clean_book, draft_for, locked, save_json


def make_pdf(path):
    contents = [
        "BT /F1 20 Tf 60 725 Td (Example Book) Tj ET\n"
        "BT /F1 12 Tf 60 680 Td (A simple paragraph & more.) Tj 0 -16 Td (Another line.) Tj ET\n"
        "80 340 140 110 re S\nBT /F1 12 Tf 60 210 Td (Go to next page) Tj ET",
        "BT /F1 12 Tf 60 700 Td (Second page.) Tj ET",
        "BT /F1 12 Tf 60 700 Td (Left column.) Tj 300 0 Td (Right column.) Tj ET",
        "BT /F1 12 Tf 60 700 Td (Turn.) Tj ET",
    ]
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [4 0 R 6 0 R 8 0 R 10 0 R] /Count 4 >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, body in enumerate(contents):
        extra = ["/Annots [12 0 R 13 0 R]", "", "", "/Rotate 90"][i]
        objects.extend(
            [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] {extra} "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>",
                f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
            ]
        )
    objects.extend(
        [
            "<< /Type /Annot /Subtype /Link /Rect [60 207 150 225] /Dest [6 0 R /Fit] >>",
            "<< /Type /Annot /Subtype /Link /Rect [60 678 190 695] "
            "/A << /S /URI /URI (https://example.com/) >> >>",
        ]
    )
    data = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{i} 0 obj\n{obj}\nendobj\n"
    pos = len(data)
    data += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    data += "".join(f"{n:010} 00000 n \n" for n in offsets)
    data += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{pos}\n%%EOF\n"
    path.write_bytes(data.encode())


class WorkspaceTests(unittest.TestCase):
    def test_replace(self):
        with TemporaryDirectory() as d:
            src = Path(d) / "a.pdf"
            src.write_bytes(b"pdf")
            output = src.with_suffix(".epub")
            with locked(src) as (root, state):
                with draft_for(output, src, root, state) as temp:
                    temp.write_bytes(b"old")
                with self.assertRaises(ValueError):
                    with draft_for(output, src, root, state) as temp:
                        temp.write_bytes(b"incomplete")
                        raise ValueError("failed check")
                self.assertEqual(output.read_bytes(), b"old")
                original = check_target(output, src, root, state, overwrite=True)
                with draft_for(output, src, root, state, original=original) as temp:
                    temp.write_bytes(b"latest")
                self.assertEqual(output.read_bytes(), b"latest")
                output.write_bytes(b"edited")
                with self.assertRaises(ValueError):
                    check_target(output, src, root, state)
            clean_book(src)
            self.assertEqual(output.read_bytes(), b"edited")
            self.assertFalse(root.exists())
            with locked(src) as (root, state):
                with self.assertRaises(ValueError):
                    check_target(output, src, root, state)

    def test_wrong_source(self):
        with TemporaryDirectory() as d:
            src = Path(d) / "a.pdf"
            src.write_bytes(b"pdf")
            with locked(src) as (root, state):
                save_json(root / "metadata.json", state)
            src.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                clean_book(src)
            self.assertTrue(root.exists())


class ConversionTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "PDFKit requires macOS")
    def test_real_pdf(self):
        from pdf2epub.tools import ROOT, TOOLS

        if not (TOOLS / "pdftoppm").exists():
            self.skipTest("Calibre Poppler unavailable")
        with TemporaryDirectory() as d:
            src = Path(d) / "short book.pdf"
            make_pdf(src)
            cmd = [sys.executable, "-B", "-m", "pdf2epub", src]
            subprocess.run(cmd, check=True, cwd=ROOT)
            root = src.parent / ".pdf2epub"
            self.assertFalse(list((root / "cache").iterdir()))
            self.assertEqual(json.loads((root / "analysis.json").read_text())["page_count"], 4)
            out = src.with_suffix(".epub")
            with ZipFile(out) as z:
                first = z.read("p1.xhtml")
                paragraph = ET.fromstring(first).find(".//{*}p")
                self.assertEqual("".join(paragraph.itertext()), "A simple paragraph & more.")
                self.assertEqual(paragraph.find("{*}a").text, "A simple paragraph &")
                self.assertEqual(paragraph.find("{*}a").tail, " more.")
                self.assertIn(b"<figure>", first)
                self.assertIn(b'href="p2.xhtml#p2"', first)
                self.assertIn(b'href="https://example.com/"', first)
                self.assertIn(b"Second page.", z.read("p2.xhtml"))
                for page in (3, 4):
                    self.assertIn(b"<figure>", z.read(f"p{page}.xhtml"))
                self.assertIn(b"Example Book", z.read("nav.xhtml"))
            original = src.read_bytes(), out.read_bytes()
            published = json.loads((root / "published.json").read_text())
            self.assertEqual(published["quality"], "partial_fallback")
            subprocess.run([*cmd, "--prepare-only"], check=True, cwd=ROOT)
            audit = subprocess.run(
                [*cmd, "--verify", out, "-C0", "--pass", "crop"],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
            self.assertIn("crop PASS", audit.stdout)
            conflict = subprocess.run(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual(conflict.returncode, 3)
            self.assertIn(b"OUTPUT_EXISTS", conflict.stderr)
            subprocess.run([*cmd, "--clean"], check=True, cwd=ROOT)
            self.assertFalse(root.exists())
            verified = subprocess.run(
                [*cmd[:-1], "--verify", out, "-C0", "--pass", "source"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("source SKIP", verified.stdout)
            self.assertFalse(root.exists())
            rebuilt = src.with_name("rebuilt.epub")
            subprocess.run([*cmd, "-o", rebuilt, "--reference", out], check=True, cwd=ROOT)
            self.assertTrue(rebuilt.is_file())
            self.assertEqual((src.read_bytes(), out.read_bytes()), original)


class RuleTests(unittest.TestCase):
    def test_resolution_and_code_fallback(self):
        from pdf2epub.domain import (
            ConversionReport,
            Line,
            Page,
            RawDocument,
            Rect,
            Source,
        )
        from pdf2epub.plugins import generic
        from pdf2epub.processing import analyze, compose

        bounds = Rect(0, 0, 600, 800)
        image = Rect(5.1, 7.2, 15.6, 17.9)
        self.assertEqual(image.pixels(144), (10, 14, 32, 36))
        lines = (
            Line(Rect(5, 50, 80, 60), "A title", 0),
            Line(Rect(5, 110, 80, 120), "x = 1", 1, True),
            Line(Rect(15, 123, 80, 135), "y = 2", 1, True),
        )
        raw = RawDocument("Example", "", (Page(1, "i", bounds, 0, lines, (), (image,)),), ())
        config = b"""schema=1
[render]
output_dpi=216
[[render.overrides]]
page=1
dpi=288
[[render.overrides]]
page=1
bounds=[5.1,7.2,15.6,17.9]
dpi=360
"""
        report = ConversionReport()
        rules = generic.prepare(raw, analyze(raw), config, report.warn)
        doc = compose(raw, rules, ConversionReport())
        self.assertEqual([b.kind for b in doc.pages[1]], ["image", "paragraph", "image"])
        self.assertEqual(doc.pages[1][-1].source.lines, (1, 2))
        self.assertEqual(rules.output_dpi(Source(1, bounds)), 288)
        rules.match_crops(doc)
        self.assertEqual(rules.output_dpi(Source(1, image)), 360)
        self.assertFalse(report.findings)

    def test_workspace_conflicts(self):
        with TemporaryDirectory() as d:
            src = Path(d) / "a.pdf"
            src.write_bytes(b"original")
            out = src.with_suffix(".epub")
            with locked(src) as (root, state):
                save_json(root / "metadata.json", state)
                with self.assertRaises(BlockingIOError):
                    clean_book(src)
                with self.assertRaises(ValueError):
                    with draft_for(out, src, root, state):
                        out.write_bytes(b"external")
                self.assertEqual(out.read_bytes(), b"external")
            (root / "plugin").symlink_to(src.parent)
            with self.assertRaises(ValueError):
                clean_book(src)
            self.assertTrue(src.exists())
