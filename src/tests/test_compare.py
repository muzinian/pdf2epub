import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from pdf2epub.verify import compare


class Compare(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.work = Path(d.name)

    @patch("builtins.print")
    def test_comparison_ignores_only_modification_time(self, _log):
        def archive(name, stamp, body):
            path = self.work / name
            with ZipFile(path, "w") as z:
                z.writestr("package.opf", f'<meta property="dcterms:modified">{stamp}</meta>')
                z.writestr("chapter.xhtml", body)
            return path

        original = archive("a.epub", "2026-12-22T01:00:00Z", "text")
        newer = archive("b.epub", "2026-12-23T01:00:00Z", "text")
        edited = archive("c.epub", "2026-12-23T01:00:00Z", "changed")
        compare(newer, original)
        with self.assertRaisesRegex(ValueError, "chapter.xhtml"):
            compare(edited, original)


if __name__ == "__main__":
    unittest.main()
