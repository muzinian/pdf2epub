"""One tiny synthetic page keeps the native interface tests independent of real books."""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from pdf2epub.raster import ImageProcessor
from pdf2epub.api import Crop, Rect


def solid_png(gray):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, gray, gray]))) + chunk(b"IEND", b""))


@unittest.skipUnless(sys.platform == "darwin", "local native toolchain")
class NativeTests(unittest.TestCase):
    def test_white_detection_and_explicit_encoding(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        images = ImageProcessor(root, lambda page, box, dpi: solid_png(page))
        self.assertTrue(images.is_pure_white(255))
        self.assertFalse(images.is_pure_white(250))
        request = Crop(250, "cover", Rect(0, 0, 2, 1), True)
        image = images.crop(request, 72)
        self.assertEqual((image.width, image.height, image.resource.mime), (1, 2, "image/png"))
        jpeg = images.crop(Crop(250, "test", request.box, False, "jpeg"), 72)
        self.assertEqual(jpeg.resource.mime, "image/jpeg")
