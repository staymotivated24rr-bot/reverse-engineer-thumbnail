import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from ret.metrics import analyze_image, make_preview


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_black_white_halves(self):
        path = self.root / "half.png"
        im = Image.new("RGB", (32, 16), "white")
        im.paste((0, 0, 0), (0, 0, 16, 16))
        im.save(path)
        report = analyze_image(path)
        self.assertEqual(report["source"]["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(report["source"]["filename"], "half.png")
        obs = report["observations"]
        self.assertAlmostEqual(obs["brightness_mean_luma"], .5)
        self.assertAlmostEqual(obs["contrast_luma_stddev"], .5)
        self.assertAlmostEqual(obs["saturation_hsv_mean"], 0)
        self.assertEqual({p["hex"]: p["share"] for p in obs["palette"]}, {"#000000": .5, "#ffffff": .5})
        self.assertEqual(len(obs["grid_regions"]), 9)
        self.assertGreater(obs["edge_strength_mean"], 0)
        self.assertEqual(obs["mobile_dimensions"][0]["height"], 60)

    def test_alpha_flatten_and_single_pixel(self):
        path = self.root / "alpha.png"
        Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(path)
        obs = analyze_image(path)["observations"]
        self.assertEqual(obs["palette"], [{"hex": "#ffffff", "share": 1.0}])
        self.assertIsNone(obs["focal_edge_proxy"])
        self.assertEqual(len(obs["grid_regions"]), 1)

    def test_exif_orientation(self):
        path = self.root / "rotate.jpg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (16, 8)).save(path, exif=exif)
        self.assertEqual((analyze_image(path)["source"]["width"], analyze_image(path)["source"]["height"]), (8, 16))

    def test_preview_no_overwrite(self):
        p, out = self.root / "source.png", self.root / "preview.png"
        Image.new("RGB", (160, 90), "red").save(p)
        self.assertEqual(make_preview(p, out), out)
        with Image.open(out) as preview:
            self.assertEqual(preview.size, (320, 180))
        before = out.read_bytes()
        with self.assertRaises(FileExistsError):
            make_preview(p, out)
        self.assertEqual(before, out.read_bytes())

    def test_file_and_pixel_limits(self):
        p = self.root / "oversized.png"
        Image.new("RGB", (16, 9)).save(p)
        with patch("ret.metrics.MAX_BYTES", 1), self.assertRaises(ValueError):
            analyze_image(p)
        with patch("ret.metrics.MAX_PIXELS", 1), self.assertRaises(ValueError):
            analyze_image(p)

    def test_unsupported_format(self):
        p = self.root / "other.gif"
        Image.new("RGB", (16, 9)).save(p)
        with self.assertRaises(ValueError):
            analyze_image(p)
