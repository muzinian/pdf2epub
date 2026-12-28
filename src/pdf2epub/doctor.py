"""Exercise the local toolchain without reading a book or loading a plugin."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .imaging import compile_helper
from .tools import CALIBRE, TOOLS


def diagnose():
    ready = True

    def check(label, probe, *, optional=False):
        nonlocal ready
        try:
            probe()
        except (OSError, subprocess.SubprocessError) as exc:
            detail = getattr(exc, "stderr", None) or str(exc)
            if isinstance(detail, bytes):
                detail = detail.decode(errors="replace")
            print(label, "WARN" if optional else "FAIL", detail.strip()[:500])
            if not optional:
                ready = False
        else:
            print(label, "OK")

    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = dict(
            os.environ,
            CLANG_MODULE_CACHE_PATH=str(work / "modules"),
            CALIBRE_CONFIG_DIRECTORY=str(work / "config"),
            CALIBRE_CACHE_DIRECTORY=str(work / "cache"),
        )

        def run(*args):
            subprocess.run(args, check=True, capture_output=True, env=env, timeout=60)

        print("Python", sys.version.split()[0])
        check("Swift / PDFKit", lambda: run("swift", "-e", "import PDFKit; _ = PDFDocument()"))
        check("clang++ / libpng / libjpeg", lambda: compile_helper(work))
        for name in ("pdftotext", "pdftoppm", "pdftohtml"):
            check(f"Poppler / {name}", lambda: run(TOOLS / name, "-v"), optional=name == "pdftohtml")
        check(
            "Calibre / Pillow / Pygments",
            lambda: run(CALIBRE / "MacOS/calibre-debug", "-c", "from PIL import Image; import pygments"),
        )
        check("System dictionary", lambda: Path("/usr/share/dict/words").stat(), optional=True)

    print("Required tools ready." if ready else "Check toolchain, BREW_PREFIX and CALIBRE_CONTENTS.")
    return ready
