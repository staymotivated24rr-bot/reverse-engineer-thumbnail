"""No network or real user images required."""
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ret.corpus import analyze_corpus, analyze_folder

FIELDS = ["image", "video_id", "channel", "title", "published_at", "views", "captured_at", "cohort"]


class CorpusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / "manifest.csv"
        # The metrics function is mocked to isolate CSV and statistics from pixels.
        (self.root / "ref.jpg").write_bytes(b"mock")
        self.mock = patch("ret.corpus.metrics.analyze_image",
                          return_value={"source": "fixture", "observations": {}, "limitations": []})
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def row(self, number, views=100, **updates):
        row = dict(image="ref.jpg", video_id=str(number), channel="A", title="Test",
                   published_at="2026-01-01", views=str(views), captured_at="2026-01-11", cohort="")
        row.update(updates)
        return row

    def write(self, rows, fields=FIELDS):
        with self.manifest.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_peer_median_excludes_self_and_other_channels(self):
        self.write([self.row(1, 300), self.row(2, 100), self.row(3, 200),
                    self.row(4, 10000, channel="B"), self.row(5, 20000, cohort="other")])
        report = analyze_corpus(self.manifest)
        self.assertEqual(report["row_count"], 5)
        first = report["rows"][0]
        self.assertEqual(first["views_per_day"], 30)
        self.assertEqual(first["reference"]["median_views_per_day"], 15)
        self.assertEqual(first["reference"]["relative_to_median"], 2.0)
        self.assertEqual(first["reference"]["peer_count"], 2)
        self.assertEqual(first["image_analysis"]["source"], "fixture")
        self.assertIsNone(report["rows"][3]["reference"]["relative_to_median"])
        self.assertIn("not CTR", report["limitations"][0])

    def test_dates_and_zero_baseline(self):
        self.write([self.row(1, 100), self.row(2, 0, captured_at="2026-01-03"),
                    self.row(3, 0), self.row(4, 900, captured_at="2026-01-01")])
        rows = analyze_corpus(self.manifest)["rows"]
        self.assertIsNone(rows[0]["reference"]["relative_to_median"])
        self.assertEqual(rows[0]["reference"]["median_views_per_day"], 0)
        self.assertTrue(rows[0]["reference"]["limitations"])
        self.assertEqual(rows[0]["reference"]["capture_span_days"], 8)
        self.assertIsNone(rows[-1]["views_per_day"])

    def test_rejects_duplicate(self):
        self.write([self.row(1), self.row(1)])
        with self.assertRaisesRegex(ValueError, "row 3: duplicate video_id"):
            analyze_corpus(self.manifest)

    def test_rejects_traversal_urls_and_absolute_paths(self):
        for path in ("../outside.jpg", r"..\\outside.jpg", "https://example.com/a.jpg", str(self.root / "ref.jpg"), "C:ref.jpg"):
            with self.subTest(path=path):
                self.write([self.row(1, image=path)])
                with self.assertRaisesRegex(ValueError, "row 2:"):
                    analyze_corpus(self.manifest)

    def test_bad_views_and_dates(self):
        for updates in ({"views": "-10"}, {"views": "1.9"}, {"published_at": "yesterday"},
                        {"captured_at": "2025-01-01"}):
            with self.subTest(updates=updates):
                self.write([self.row(1, **updates)])
                with self.assertRaisesRegex(ValueError, "row 2:"):
                    analyze_corpus(self.manifest)

    def test_network_input_rejected_before_resolution(self):
        for fn in (analyze_corpus, analyze_folder):
            with self.subTest(fn=fn):
                with self.assertRaisesRegex(ValueError, "network/UNC"):
                    fn(r"\\server\share\input")

    def test_manifest_1001_rows_rejected_before_metrics(self):
        self.write([self.row(i) for i in range(1001)])
        with patch("ret.corpus.metrics.analyze_image") as analyze:
            with self.assertRaisesRegex(ValueError, "exceeds 1000 data rows; split the corpus, no images were analyzed"):
                analyze_corpus(self.manifest)
            analyze.assert_not_called()

    def test_mapped_drive_guard_runs_before_resolution(self):
        for fn in (analyze_corpus, analyze_folder):
            with self.subTest(fn=fn):
                with patch("ret.corpus._assert_local_drive", side_effect=ValueError("Remote drive is not accepted")) as local_drive:
                    with patch("ret.corpus.Path.resolve") as resolve:
                        with self.assertRaisesRegex(ValueError, "Remote drive"):
                            fn(self.manifest)
                        local_drive.assert_called_once()
                        resolve.assert_not_called()

    def test_optional_cohort(self):
        row = self.row(1)
        del row["cohort"]
        self.write([row], fields=FIELDS[:-1])
        self.assertEqual(analyze_corpus(self.manifest)["rows"][0]["cohort"], "")

    def test_missing_file(self):
        self.write([self.row(1, image="missing.jpg")])
        with self.assertRaisesRegex(ValueError, "row 2: image does not exist"):
            analyze_corpus(self.manifest)


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_nested_order_failure_and_duplicate_aggregate(self):
        from PIL import Image
        import shutil
        Image.new("RGB", (32, 18), (100, 30, 200)).save(self.root / "Z.png")
        (self.root / "sub").mkdir()
        shutil.copyfile(self.root / "Z.png", self.root / "sub" / "a.png")
        (self.root / "not_an_image.jpg").write_text("oops")
        (self.root / "readme.txt").write_text("ignored")
        report = analyze_folder(self.root)
        self.assertEqual(report["candidate_image_count"], 3)
        self.assertEqual(report["failed_image_count"], 1)
        self.assertEqual(report["skipped_non_images"], 1)
        self.assertEqual([r["image"] for r in report["rows"]], ["sub/a.png", "Z.png"])
        self.assertEqual(report["aggregate"]["unique_image_count"], 1)
        self.assertEqual(report["aggregate"]["duplicate_image_count"], 1)
        self.assertEqual(report["aggregate"]["aspect_orientation_counts"], {"landscape": 1})
        self.assertEqual(report["aggregate"]["pixel_metric_distributions"]["brightness_mean_luma"]["count"], 1)
        self.assertNotIn("views", report["rows"][0])

    def test_never_silently_truncates(self):
        for i in range(4):
            (self.root / f"{i}.png").write_bytes(b"unused")
        with patch("ret.corpus._MAX_FOLDER_IMAGES", 3):
            with patch("ret.corpus.metrics.analyze_image") as analyze:
                with self.assertRaisesRegex(ValueError, "no files were analyzed"):
                    analyze_folder(self.root)
                analyze.assert_not_called()

    def test_link_escape_if_supported(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / "external.png"
            Image.new("RGB", (2, 2), "red").save(target)
            try:
                (self.root / "external.png").symlink_to(target)
            except OSError:
                self.skipTest("Creating symlinks is restricted on this host")
            result = analyze_folder(self.root)
            self.assertEqual(result["failed_image_count"], 1)
            self.assertEqual(result["row_count"], 0)

    def test_500_image_folder_stress(self):
        from PIL import Image
        from time import perf_counter
        for i in range(500):
            # Distinct small synthetic bitmaps, generated without external data.
            rgb = (i % 256, i // 256, (i * 13) % 256)
            Image.new("RGB", (64, 36), rgb).save(self.root / f"thumb-{i:04}.png")
        started = perf_counter()
        report = analyze_folder(self.root)
        elapsed = perf_counter() - started
        print(f"500-image synthetic fixture: {report['row_count']} analyzed, {report['failed_image_count']} failed, {elapsed:.3f}s")
        self.assertEqual(report["candidate_image_count"], 500)
        self.assertEqual(report["row_count"], 500)
        self.assertEqual(report["failed_image_count"], 0)
        self.assertEqual(report["aggregate"]["unique_image_count"], 500)


if __name__ == "__main__":
    unittest.main()
