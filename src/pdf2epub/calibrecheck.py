"""Run with calibre-debug -e pdf2epub/calibrecheck.py path/to/book.epub."""

import os
import sys
from io import BytesIO
from zipfile import ZipFile

from calibre.ebooks.oeb.polish.check import main as checks
from calibre.ebooks.oeb.polish.container import get_container
from PIL import Image

path = os.path.abspath(sys.argv[1])
with ZipFile(path) as archive:
    images = [n for n in archive.namelist() if n.startswith("img/")]
    for name in images:
        with Image.open(BytesIO(archive.read(name))) as image:
            image.load()
print("Decoded", len(images), "images")
if "images-only" in sys.argv:
    raise SystemExit(0)
container = get_container(path)
errors = []
for test in (
    checks.check_links,
    checks.check_link_destinations,
    checks.check_ids,
    checks.check_mimetypes,
    checks.check_filenames,
    checks.check_markup,
    checks.check_opf,
):
    errors.extend(test(container))
for error in errors[:20]:
    print(type(error).__name__, error)
if errors:
    raise SystemExit(f"{len(errors)} Calibre findings")
print("Calibre checks passed")
