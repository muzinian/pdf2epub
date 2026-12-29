"""Keep the native program, working files and pixel protocol private to the host."""

import os
import subprocess
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from .imaging import WHITE_CHECK_DPI, compile_helper, graphics
from .publication import Resource
from .raster_types import Raster, ScanRows

SCAN_BATCH = 80


def read_raster(root, request, row, size):
    filename, width, height = row.split()
    path = Path(filename)
    if path not in (Path(request.key + ".png"), Path(request.key + ".jpg")):
        raise ValueError(f"Unexpected output for {request.key}")
    if (int(width), int(height)) != (size[::-1] if request.rotate else size):
        raise ValueError(f"Unexpected dimensions for {request.key}")
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    image = Resource(request.key, (root / path).read_bytes(), mime)
    return Raster(image, int(width), int(height))


class ImageProcessor:
    def __init__(self, folder, render, source=None):
        self.source = source
        self.folder = folder
        self.render = render
        self.lock = Lock()
        self.batch = None
        self.dpi = None
        self.scanned = set()

    @cached_property
    def executable(self):
        compile_helper(self.folder)
        return self.folder / "region"

    def invoke(self, root, *args, data=""):
        with self.lock:
            tool = self.executable
        return subprocess.run(
            [tool, *args], cwd=root, input=data, text=True, check=True, capture_output=True
        ).stdout

    def detect_graphics(self, page):
        with TemporaryDirectory(dir=self.folder) as temp:
            root = Path(temp)
            (root / "pages").mkdir()
            with self.lock:
                os.link(self.executable, root / "region")
            return tuple(graphics(root, self.source, page))

    def is_pure_white(self, page):
        with TemporaryDirectory(dir=self.folder) as temp:
            root = Path(temp)
            (root / "pages").mkdir()
            (root / "pages/p-0001.png").write_bytes(self.render(page, None, WHITE_CHECK_DPI))
            return self.invoke(root, "--white", "1").strip() == "white"

    def scan_rows(self, pages, dpi):
        if not pages or dpi <= 0:
            raise ValueError("Missing raster pages or DPI")
        self.dpi = dpi
        self.batch = self.folder / "scan"
        self.batch.mkdir(exist_ok=True)
        (self.batch / "pages").mkdir(exist_ok=True)
        (self.batch / "rows").mkdir(exist_ok=True)
        self.scanned.clear()
        numbers = sorted(pages)
        for start in range(0, len(numbers), SCAN_BATCH):
            batch = numbers[start:start + SCAN_BATCH]
            for n in batch:
                dest = self.batch / "pages" / f"p-{n:04}.png"
                dest.unlink(missing_ok=True)
                os.link(pages[n], dest)
            self.invoke(self.batch, *map(str, batch))
            self.scanned.update(batch)
            for n in batch:
                yield self.read_scan(n)

    def read_scan(self, page):
        if page not in self.scanned:
            raise ValueError(f"Page {page} has not been scanned")
        path = self.batch / "rows" / f"{page:04}.txt"
        with path.open() as stream:
            rows = tuple(tuple(map(int, line.split())) for line in stream)
        return ScanRows(page, self.dpi, rows)

    def crop_many(self, requests):
        if self.batch is None:
            raise ValueError("Scan the source rasters before batch cropping")
        jobs = [(item, item.page, item.box.pixels(self.dpi)) for item in requests]
        yield from self.encode(self.batch, jobs)

    def crop(self, request, dpi):
        png = self.render(request.page, request.box, dpi)
        left, top, right, bottom = request.box.pixels(dpi)
        with TemporaryDirectory(dir=self.folder) as temp:
            root = Path(temp)
            (root / "pages").mkdir()
            (root / "pages/p-0001.png").write_bytes(png)
            result, = self.encode(root, [(request, 1, (0, 0, right - left, bottom - top))])
            return result

    def encode(self, root, jobs):
        if len({item.key for item, _, _ in jobs}) != len(jobs):
            raise ValueError("Duplicate image key")
        commands = [
            " ".join(map(str, (page, item.key, *edges, int(item.rotate), item.format)))
            for item, page, edges in jobs
        ]
        rows = self.invoke(root, data="\n".join(commands) + "\n").splitlines()
        for (item, _, (x, y, right, bottom)), row in zip(jobs, rows, strict=True):
            yield read_raster(root, item, row, (right - x, bottom - y))
