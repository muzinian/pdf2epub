import unittest
from unittest.mock import patch

from pdf2epub.doctor import diagnose


class DoctorTests(unittest.TestCase):
    @patch("builtins.print")
    @patch("pdf2epub.doctor.compile_helper")
    @patch("pdf2epub.doctor.subprocess.run")
    def test_required_and_optional_tools(self, run, compile_helper, output):
        def missing_optional(args, **kwargs):
            if str(args[0]).endswith("pdftohtml"):
                raise FileNotFoundError("pdftohtml")

        run.side_effect = missing_optional
        self.assertTrue(diagnose())
        self.assertIn("WARN", str(output.call_args_list))
        compile_helper.side_effect = FileNotFoundError("clang++")
        self.assertFalse(diagnose())
        self.assertIn("FAIL", str(output.call_args_list))
