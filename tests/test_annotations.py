import copy
import unittest

from ret.annotations import annotation_template, validate_annotations
from ret.evidence import make_evidence


def row(value):
    return {"image": "example.png", "image_analysis": {"source": {"sha256": value}}}


def note(value):
    return {
        "image_sha256": value,
        "regions": [
            {"bbox": [0, 0, 0.4, 1], "category": "subject",
             "literal_content": "  White stone bust  ", "inference": "Historic mood",
             "unknown": ["Identity"]},
            {"bbox": [0.4, 0, 0.6, 1], "category": "background",
             "literal_content": "Dark blue field"},
        ],
        "unknown": ["Exact typeface"],
    }


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = "a" * 64, "b" * 64

    def test_complete_unique_hash_coverage(self):
        report = validate_annotations([row(self.a), row(self.a), row(self.b)],
                                      [note(self.a), note(self.b)])
        self.assertEqual(report["reference_count"], 3)
        self.assertEqual(report["duplicate_reference_count"], 1)
        self.assertEqual(report["expected_image_count"], 2)
        self.assertEqual(report["reviewed_image_count"], 2)
        self.assertEqual(report["coverage_percent"], 100)
        self.assertTrue(report["complete"])
        self.assertEqual(report["annotations"][0]["regions"][0]["literal_content"], "White stone bust")
        self.assertEqual(report["category_coverage"]["subject"]["image_count"], 2)
        self.assertEqual(report["category_coverage"]["text"]["image_count"], 0)

    def test_partial_research_reports_gaps(self):
        report = validate_annotations([row(self.a), row(self.b)], [note(self.b)])
        self.assertFalse(report["complete"])
        self.assertEqual(report["missing_image_sha256"], [self.a])
        self.assertEqual(report["coverage_percent"], 50)
        self.assertEqual(report["category_coverage"]["background"]["coverage_percent"], 50)

    def test_invalid_entries_do_not_inflate_coverage(self):
        blank = annotation_template(self.b)
        unknown_hash = note("f" * 64)
        bad_bbox = note(self.b)
        bad_bbox["regions"][0]["bbox"] = [0, 0.8, 0.5, 0.5]
        report = validate_annotations([row(self.a), row(self.b)],
                                      [note(self.a), blank, unknown_hash, bad_bbox, note(self.a)])
        self.assertEqual(report["reviewed_image_count"], 1)
        self.assertEqual(len(report["invalid_annotations"]), 4)
        self.assertFalse(report["complete"])

    def test_empty_evidence_is_not_complete(self):
        report = validate_annotations([], [])
        self.assertFalse(report["complete"])
        self.assertEqual(report["coverage_percent"], 0)

    def test_verified_inspect_links_and_tamper(self):
        evidence = make_evidence("inspect", {"sha256": self.a}, {}, [])
        report = validate_annotations([evidence], [note(self.a)])
        self.assertTrue(report["complete"])
        self.assertEqual(report["annotations"][0]["evidence_ids"], [evidence["evidence_id"]])
        modified = copy.deepcopy(evidence)
        modified["source"]["sha256"] = self.b
        with self.assertRaisesRegex(ValueError, "invalid evidence envelope"):
            validate_annotations([modified], [note(self.b)])

    def test_strict_region_and_required_unknown(self):
        for field, value in [("bbox", [True, 0, 1, 1]),
                             ("bbox", [float("nan"), 0, 0.1, 1]),
                             ("literal_content", "  "),
                             ("category", "performance"),
                             ("inference", None),
                             ("unknown", "unknown")]:
            with self.subTest(field=field, value=value):
                bad = note(self.a)
                bad["regions"][0][field] = value
                report = validate_annotations([row(self.a)], [bad])
                self.assertFalse(report["complete"])
                self.assertEqual(len(report["invalid_annotations"]), 1)
        bad = note(self.a)
        del bad["unknown"]
        self.assertFalse(validate_annotations([row(self.a)], [bad])["complete"])

    def test_multiple_regions_same_category_count_once(self):
        added = note(self.a)
        added["regions"].append(copy.deepcopy(added["regions"][0]))
        report = validate_annotations([row(self.a)], [added])
        self.assertEqual(report["category_coverage"]["subject"]["image_count"], 1)

    def test_verified_corpus_wrapper_and_failure_tracking(self):
        corpus = make_evidence("corpus", {"kind": "local-folder"},
            {"rows": [row(self.a), row(self.a), row(self.b)],
             "row_count": 3, "candidate_image_count": 4, "failed_image_count": 1,
             "failures": [{"image": "bad.png", "error": "decode failed"}]}, [])
        report = validate_annotations([corpus], [note(self.a), note(self.b)])
        self.assertEqual(report["expected_image_count"], 2)
        self.assertEqual(report["reference_count"], 3)
        self.assertEqual(report["duplicate_reference_count"], 1)
        self.assertEqual(report["candidate_reference_count"], 4)
        self.assertEqual(report["failed_image_count"], 1)
        self.assertEqual(len(report["source_failures"]), 1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["annotations"][0]["evidence_ids"], [corpus["evidence_id"]])

    def test_normalized_entries_revalidate_with_exact_ids(self):
        inspect = make_evidence("inspect", {"sha256": self.a}, {}, [])
        corpus = make_evidence("corpus", {"kind": "local-folder"},
            {"rows": [row(self.a)], "row_count": 1}, [])
        report = validate_annotations([inspect, corpus], [note(self.a)])
        normalized = report["annotations"]
        self.assertTrue(validate_annotations([inspect, corpus], normalized)["complete"])
        self.assertEqual(set(normalized[0]["evidence_ids"]), {inspect["evidence_id"], corpus["evidence_id"]})
        normalized[0]["evidence_ids"].pop()
        self.assertFalse(validate_annotations([inspect, corpus], normalized)["complete"])

    def test_optional_tags_are_exact_and_not_inferred(self):
        original = note(self.a)
        original["regions"][0]["tags"] = ["stone-bust", "subject-left", "3d-relief"]
        report = validate_annotations([row(self.a)], [original])
        self.assertTrue(report["complete"])
        tags = report["annotations"][0]["regions"][0]["tags"]
        self.assertEqual(tags, ["stone-bust", "subject-left", "3d-relief"])
        self.assertNotIn("tags", report["annotations"][0]["regions"][1])
        original["regions"][0]["tags"].append("extra")
        self.assertNotIn("extra", tags)
        self.assertTrue(validate_annotations([row(self.a)], report["annotations"])["complete"])

    def test_invalid_tags_rejected(self):
        for value in ["warm", ["Warm"], ["non_ascii"], ["a--b"], ["a-"], ["-a"],
                      ["a", "a"], ["x" * 49], [f"x-{i}" for i in range(13)], [1]]:
            with self.subTest(value=value):
                original = note(self.a)
                original["regions"][0]["tags"] = value
                report = validate_annotations([row(self.a)], [original])
                self.assertFalse(report["complete"])
                self.assertEqual(len(report["invalid_annotations"]), 1)

    def test_invalid_source_is_not_silently_removed(self):
        with self.assertRaisesRegex(ValueError, "record 0"):
            validate_annotations([row("wrong-hash")], [])


if __name__ == "__main__":
    unittest.main()
