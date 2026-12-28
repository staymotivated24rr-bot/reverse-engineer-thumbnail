import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from ret.evidence import make_evidence
from ret.metrics import analyze_image
from ret.patterns import discover_patterns


class PatternTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def image(self, idx, rgb, layout=None):
        path = self.root / f"{idx}.png"
        im = Image.new("RGB", (48, 27), rgb)
        if layout is not None:
            draw = ImageDraw.Draw(im)
            draw.rectangle(layout, fill=(255, 255, 255))
        im.save(path)
        return analyze_image(path)

    def test_distinct_families_dedup_and_input_order(self):
        records = [self.image(1, "red"), self.image(2, "blue"),
                   self.image(3, "white"), self.image(4, (205, 2, 3)),
                   self.image(5, (0, 10, 215)), self.image(6, (245, 245, 245))]
        result = discover_patterns(records + [records[0]], 3)
        self.assertEqual(result["actual_groups"], 3)
        self.assertEqual(result["unique_image_count"], 6)
        self.assertEqual(result["duplicate_image_count"], 1)
        self.assertEqual(sum(g["population"] for g in result["groups"]), 6)
        self.assertEqual(set(g["feature_summary"]["dominant_palette_bin"] for g in result["groups"]),
                         {"red", "blue", "neutral_light"})
        self.assertEqual(result, discover_patterns(list(reversed(records + [records[0]])), 3))

    def test_corpus_and_inspect_evidence_and_validation(self):
        first = self.image(1, "green")
        second = self.image(2, "white")
        corpus = make_evidence("corpus", {}, {"rows": [{"image_analysis": first}]}, [])
        inspected = make_evidence("inspect", second["source"], second["observations"], second["limitations"])
        result = discover_patterns([corpus, inspected, {"operation": "bad"}])
        self.assertEqual(result["actual_groups"], 2)
        self.assertEqual(result["unique_image_count"], 2)
        self.assertEqual(len(result["failures"]), 1)
        inspected["observations"]["brightness_mean_luma"] = 0.5
        self.assertEqual(discover_patterns([inspected])["unique_image_count"], 0)

    def test_conflicting_measurements_excluded(self):
        first = self.image(1, "black")
        second = {"source": first["source"], "observations": dict(first["observations"])}
        second["observations"]["brightness_mean_luma"] = 1
        response = discover_patterns([first, second])
        self.assertEqual(response["conflicting_sha_count"], 1)
        self.assertEqual(response["unique_image_count"], 0)
        self.assertEqual(len(response["failures"]), 1)

    def test_identical_vectors_reduce_group_count(self):
        record = self.image(1, "white")
        records = [
            {"source": dict(record["source"], sha256=hashlib.sha256(str(i).encode()).hexdigest()),
             "observations": record["observations"]}
            for i in range(10)
        ]
        result = discover_patterns(records, 8)
        self.assertEqual(result["actual_groups"], 1)
        self.assertEqual(result["groups"][0]["population"], 10)
        self.assertAlmostEqual(result["groups"][0]["distance_to_centroid"]["max"], 0, places=12)

    def test_spatial_difference_groups(self):
        # Opposite contrast positions with identical color-area shares.
        a = self.image(1, "black", (0, 0, 11, 26))
        b = self.image(2, "black", (36, 0, 47, 26))
        c = self.image(3, "black")
        result = discover_patterns([a, b, c], 3)
        self.assertEqual(result["actual_groups"], 3)
        summaries = {g["member_sha256"][0]: g["feature_summary"] for g in result["groups"]}
        self.assertGreater(summaries[a["source"]["sha256"]]["grid_luma_mean"][0],
                           summaries[b["source"]["sha256"]]["grid_luma_mean"][0])

    def test_outlier_distance(self):
        records = []
        for i in range(15):
            for j, color in enumerate(((180+i%2, 0, 0), (0, 0, 180+i%2), (220+i%2, 220+i%2, 220+i%2))):
                rec = self.image(f"{i}-{j}", color)
                rec["source"]["sha256"] = hashlib.sha256(f"{i}-{j}".encode()).hexdigest()
                records.append(rec)
        odd = self.image("odd", (240, 15, 0))
        result = discover_patterns(records + [odd], 3)
        self.assertIn(odd["source"]["sha256"], [x["sha256"] for x in result["outliers"]])

    def test_invalid_group_count(self):
        for groups in (0, 9, True, 4.0):
            with self.subTest(groups=groups):
                with self.assertRaises(ValueError):
                    discover_patterns([], groups)

    def test_500_image_runtime(self):
        records = [self.image(i, (i % 256, (i * 37) % 256, i // 256),
                              (i % 36, 0, i % 36 + 11, 15)) for i in range(500)]
        start = time.perf_counter()
        result = discover_patterns(records, 5)
        elapsed = time.perf_counter() - start
        print(f"500-image numeric grouping: {result['unique_image_count']} unique, {result['actual_groups']} groups, {len(result['failures'])} failures, {elapsed:.3f}s")
        self.assertEqual(result["unique_image_count"], 500)
        self.assertEqual(result["actual_groups"], 5)
        self.assertFalse(result["failures"])
        self.assertEqual(sum(g["population"] for g in result["groups"]), 500)


if __name__ == "__main__":
    unittest.main()
