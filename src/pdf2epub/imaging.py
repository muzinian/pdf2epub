"""Raster tools shared by the generic compiler and external plugins."""

import os
import tempfile
import subprocess
from html import escape
from pathlib import Path

from .domain import Rect
from .tools import ROOT, TOOLS

ANALYSIS_DPI = 126


def compile_helper(work):
    prefix = Path(os.getenv("BREW_PREFIX", "/opt/homebrew"))
    subprocess.run(
        [
            "clang++",
            "-std=c++17",
            "-O3",
            "-Wall",
            "-Wextra",
            "-I" + str(prefix / "include"),
            ROOT / "native/region.cpp",
            "-L" + str(prefix / "lib"),
            "-lpng",
            "-ljpeg",
            "-o",
            work / "region",
        ],
        check=True,
    )


def font_environment(work):
    """Provide a writable font cache when Calibre has no system fontconfig."""
    if os.environ.get("FONTCONFIG_FILE"):
        return os.environ.copy()
    (work / "fonts").mkdir(exist_ok=True)
    config = work / "fonts.conf"
    if not config.exists():
        config.write_text(
            "<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>"
            f"<cachedir>{escape(str(work))}/fonts</cachedir></fontconfig>"
        )
    return dict(os.environ, FONTCONFIG_FILE=str(config))


def render(source, page, dpi, output, work, box=None):
    args = [
        TOOLS / "pdftoppm",
        "-singlefile",
        "-cropbox",
        "-f",
        str(page),
        "-l",
        str(page),
        "-r",
        str(dpi),
        "-png",
    ]
    if box:
        x, y, r, b = box.pixels(dpi)
        if x < 0 or y < 0 or r <= x or b <= y:
            raise ValueError(f"Page {page}: invalid crop {box}")
        args.extend(["-x", str(x), "-y", str(y), "-W", str(r - x), "-H", str(b - y)])
    subprocess.run([*args, source, output.with_suffix("")], env=font_environment(work), check=True)
    if not output.is_file():
        raise ValueError(f"Page {page}: missing render")


def graphics(work, source, page, arrows=None):
    """Find remaining ink after masking extracted text. Keep one raster at a time."""
    raster = work / "pages" / f"p-{page.number:04}.png"
    render(source, page.number, ANALYSIS_DPI, raster, work)
    # Link borders over text are not illustrations.
    masks = [line.box for line in page.lines]
    masks.extend(
        link.box for link in page.links if any(link.box.overlaps(line.box) for line in page.lines)
    )
    boxes = "\n".join(" ".join(map(str, box.pixels(ANALYSIS_DPI))) for box in masks)
    result = subprocess.run(
        [work / "region", "--graphics", str(page.number)],
        cwd=work,
        input=boxes,
        text=True,
        capture_output=True,
        check=True,
    )
    raster.unlink()
    d = ANALYSIS_DPI / 72
    for row in result.stdout.splitlines():
        if row.startswith("arrow "):
            if arrows is not None:
                _, left, top, right, direction = row.split()
                y = (int(top)+.5)/d
                shaft = Rect(int(left)/d, y, int(right)/d, y)
                arrows.append((shaft, "←" if direction == "left" else "→"))
            continue
        x, y, r, b = map(int, row.split())
        yield Rect(
            max(0, x / d - 2),
            max(0, y / d - 2),
            min(page.bounds.right, r / d + 2),
            min(page.bounds.bottom, b / d + 2),
        )


def renderer(source, raw, folder):
    def region(page, box=None, dpi=216):
        if type(page) is not int or not 1 <= page <= len(raw.pages):
            raise ValueError("Page out of range")
        if type(dpi) is not int or dpi <= 0:
            raise ValueError("Expected a positive integer DPI")
        if box:
            bounds = raw.pages[page - 1].bounds
            if not box.overlaps(bounds):
                raise ValueError("Crop outside page")
            box = type(box)(
                max(0, box.left),
                max(0, box.top),
                min(box.right, bounds.right),
                min(box.bottom, bounds.bottom),
            )
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            output = Path(tmp) / "region.png"
            render(source, page, dpi, output, folder, box)
            return output.read_bytes()

    return region


WHITE_CHECK_DPI = 288


def pure_white(work, source, page):
    """Inspect the entire visible raster without applying an ink threshold."""
    raster = work / "pages" / f"p-{page:04}.png"
    render(source, page, WHITE_CHECK_DPI, raster, work)
    try:
        reply = subprocess.check_output([work / "region", "--white", str(page)], cwd=work)
        return reply.strip() == b"white"
    finally:
        raster.unlink(missing_ok=True)
