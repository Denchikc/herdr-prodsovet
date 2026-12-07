import gzip
import runpy
import struct
import tempfile
import unittest
from pathlib import Path


helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "mods/file-tab/blend-preview.py"))
preview = helper["preview"]


class BlendPreview(unittest.TestCase):
    def test_thumbnail_from_gzip_and_modern_blender_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "План.blend"
            thumbnail = struct.pack("<ii", 1, 1) + bytes([255, 30, 0, 255])
            old_block = struct.pack("<4siQii", b"TEST", len(thumbnail), 0, 0, 0)
            new_block = struct.pack("<4s4xQqii", b"TEST", 0, len(thumbnail), 0, 0)
            for data in (gzip.compress(b"BLENDER-v402" + old_block + thumbnail),
                         b"BLENDER17-01v0503" + new_block + thumbnail):
                model.write_bytes(data)
                result = preview(model, root)
                self.assertEqual(result["source"], "embedded")
                png = (root / result["asset"]).read_bytes()
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack_from(">II", png, 16), (1, 1))
                self.assertEqual(model.read_bytes(), data)

    def test_same_named_image_takes_priority_and_missing_preview_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "План.blend"
            model.write_bytes(b"Invalid fixture without a thumbnail")
            self.assertIsNone(preview(model, root))
            sibling = model.with_suffix(".png")
            sibling.write_bytes(b"\x89PNG\r\n\x1a\n" + b"fixture")
            result = preview(model, root)
            self.assertEqual(result["source"], sibling.name)
            self.assertEqual((root / result["asset"]).read_bytes(), sibling.read_bytes())
            self.assertEqual(preview(model, root), result)
