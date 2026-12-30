"""Check imports including function-local ones, without loading book resources."""

import ast
import unittest
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


class ArchitectureTests(unittest.TestCase):
    def test_dependencies(self):
        root = Path(__file__).resolve().parents[1]
        files = {
            ".".join(p.relative_to(root).with_suffix("").parts).removesuffix(".__init__"): p
            for p in (root / "pdf2epub").rglob("*.py")
        }
        graph = {}
        for name, path in files.items():
            package = name if path.stem == "__init__" else name.rpartition(".")[0]
            dependencies = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    dependencies.update(a.name for a in node.names)
                if isinstance(node, ast.ImportFrom):
                    parent = resolve_name("." * node.level + (node.module or ""), package)
                    dependencies.add(parent)
                    dependencies.update(parent + "." + a.name for a in node.names)
            graph[name] = dependencies.intersection(files)
            for other in graph[name]:
                if (
                    name != "pdf2epub.__main__"
                    and other.startswith("pdf2epub.plugins.")
                    and other != "pdf2epub.plugins.api"
                ):
                    self.assertTrue(name.startswith(".".join(other.split(".")[:3])), (name, other))
                if name == "pdf2epub.processing":
                    self.assertIn(other, {"pdf2epub.domain", "pdf2epub.visual", "pdf2epub.structured",
                                          "pdf2epub.print_layout"})
                if name in ("pdf2epub.structured", "pdf2epub.print_layout"):
                    self.assertIn(other, {"pdf2epub.domain", "pdf2epub.visual"})
                if name in ("pdf2epub.domain", "pdf2epub.visual"):
                    self.assertIn(other, {"pdf2epub", "pdf2epub.domain"})
        tuple(TopologicalSorter(graph).static_order())
