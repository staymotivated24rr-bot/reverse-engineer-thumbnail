import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from ret.review import build_contact_sheets


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "input"
        self.source.mkdir()
        self.out = self.root / "output"

    def make_image(self, name, color=(13, 20, 30), size=(320, 180)):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, color).save(path)
        return path

    def test_33_images_three_pages_all_unique_occurrences(self):
        for n in reversed(range(33)):
            self.make_image(f"{n:03}.png")
        report = build_contact_sheets(self.source, self.out)
        self.assertEqual(report["coverage"]["successes"], 33)
        self.assertEqual(report["coverage"]["generated_pages"], 3)
        self.assertEqual(report["coverage"]["failures"], 0)
        self.assertTrue(report["coverage"]["all_eligible_images_rendered"])
        self.assertFalse(report["coverage"]["visually_inspected"])
        self.assertEqual(len({e["image_id"] for e in report["entries"]}), 33)
        self.assertEqual(len({e["sha256"] for e in report["entries"]}), 1)
        self.assertEqual([len(p["image_ids"]) for p in report["sheets"]], [16, 16, 1])
        self.assertEqual([e["relative_path"] for e in report["entries"]], [f"{i:03}.png" for i in range(33)])
        for e in report["entries"]:
            self.assertIn(e["image_id"], report["sheets"][e["page"]-1]["image_ids"])
            self.assertEqual(e["sha256"], hashlib.sha256((self.source/e["relative_path"]).read_bytes()).hexdigest())
        for p in report["sheets"]:
            self.assertEqual(p["sha256"], hashlib.sha256((self.out/p["filename"]).read_bytes()).hexdigest())
            with Image.open(self.out/p["filename"]) as sheet:
                self.assertEqual(sheet.size, (1280, 864))
        self.assertEqual(json.loads((self.out/"manifest.json").read_text(encoding="utf-8")), report)
        with self.assertRaises(FileExistsError):
            build_contact_sheets(self.source, self.out)

    def test_failed_input_coverage_and_nested_eligible_image(self):
        self.make_image("a.png")
        (self.source/"b.jpg").write_bytes(b"invalid")
        self.make_image("nested/c.webp")
        (self.source/"notes.txt").write_text("not a supported image")
        result = build_contact_sheets(self.source, self.out)
        self.assertEqual(result["coverage"]["eligible_files"], 3)
        self.assertEqual(result["coverage"]["attempted_files"], 3)
        self.assertEqual(result["coverage"]["successes"], 2)
        self.assertEqual(result["coverage"]["failures"], 1)
        self.assertFalse(result["coverage"]["all_eligible_images_rendered"])
        self.assertEqual(result["failures"][0]["relative_path"], "b.jpg")
        self.assertEqual([e["source_number"] for e in result["entries"]], [1, 3])

    def test_unsafe_output_rejected(self):
        self.make_image("a.png")
        with self.assertRaises(ValueError):
            build_contact_sheets(self.source, self.source/"out")
        self.assertFalse((self.source/"out").exists())

    def test_empty_input_does_not_create_output(self):
        with self.assertRaises(ValueError):
            build_contact_sheets(self.source, self.out)
        self.assertFalse(self.out.exists())


    def test_extreme_aspect_ratio_has_nonzero_fit(self):
        self.make_image("wide.png", size=(4000, 1))
        report = build_contact_sheets(self.source, self.out)
        self.assertEqual(report["coverage"]["successes"], 1)
        self.assertEqual(report["entries"][0]["preview_height"], 1)
