from copy import deepcopy
import tempfile
from pathlib import Path
import unittest

from PIL import Image
from ret.compare import compare_records
from ret.evidence import make_evidence, verify_evidence
from ret.metrics import analyze_image


def inspect(path):
    data = analyze_image(path)
    return make_evidence("inspect", data["source"], data["observations"], data["limitations"])


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        Image.new("RGB", (64, 36), "black").save(self.root / "a.png")
        Image.new("RGB", (64, 36), "white").save(self.root / "b.png")
        self.a, self.b = inspect(self.root / "a.png"), inspect(self.root / "b.png")

    def test_black_white_and_parent_refs(self):
        result = compare_records(self.a, self.b)
        self.assertTrue(verify_evidence(result))
        self.assertEqual(result["parents"], [self.a["evidence_id"], self.b["evidence_id"]])
        self.assertEqual(result["source"]["a"]["image_sha256"], self.a["source"]["sha256"])
        changes = result["observations"]["measurement_differences"]
        self.assertEqual(changes["brightness_mean_luma"]["b_minus_a"], 1)
        self.assertEqual(changes["brightness_mean_luma"]["direction"], "higher_in_b")
        self.assertEqual(changes["contrast_luma_stddev"]["b_minus_a"], 0)
        self.assertFalse(result["observations"]["integrity"]["source_files_reopened"])

    def test_reverse_and_identical(self):
        reverse = compare_records(self.b, self.a)
        self.assertEqual(reverse["observations"]["measurement_differences"]["brightness_mean_luma"]["b_minus_a"], -1)
        identical = compare_records(self.a, self.a)
        self.assertTrue(identical["observations"]["integrity"]["same_image_bytes_by_recorded_sha256"])
        self.assertTrue(identical["observations"]["integrity"]["same_recorded_pixel_measurements"])
        self.assertEqual(identical["observations"]["measurement_differences"]["brightness_mean_luma"]["direction"], "equal_at_reported_precision")

    def test_malformed_tampered_wrong_operation(self):
        tampered = deepcopy(self.a)
        tampered["observations"]["brightness_mean_luma"] = .5
        wrong = make_evidence("brief", {}, {}, [])
        signed_but_bad = make_evidence("inspect", self.a["source"], {}, [])
        for bad in (None, {}, wrong, tampered, signed_but_bad):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    compare_records(bad, self.b)

    def test_valid_digest_does_not_validate_false_ranges(self):
        obs = deepcopy(self.a["observations"])
        obs["brightness_mean_luma"] = 500
        bad = make_evidence("inspect", self.a["source"], obs, [])
        self.assertTrue(verify_evidence(bad))
        with self.assertRaises(ValueError):
            compare_records(self.b, bad)

    def test_tiny_image_grid_not_comparable(self):
        Image.new("RGB", (1, 1), "red").save(self.root / "tiny.png")
        result = compare_records(self.a, inspect(self.root / "tiny.png"))
        self.assertFalse(result["observations"]["spatial_structure"]["grid_deltas_available"])
        self.assertEqual(result["observations"]["spatial_structure"]["grid_deltas"], [])

    def test_does_not_mutate_or_claim_outcomes(self):
        originals = deepcopy((self.a, self.b))
        output = compare_records(self.a, self.b)
        self.assertEqual((self.a, self.b), originals)
        output["source"]["a"]["filename"] = "changed"
        self.assertFalse(verify_evidence(output))
        self.assertEqual((self.a, self.b), originals)


if __name__ == "__main__":
    unittest.main()
