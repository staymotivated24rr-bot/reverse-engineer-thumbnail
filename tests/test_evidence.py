import copy
import tempfile
import unittest
from pathlib import Path

from ret.evidence import (make_evidence, read_evidence, verify_evidence, write_evidence,
                          read_json_document, _validate_local_path_syntax)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.source = {"image": "portrait.png", "sha256": "f" * 64}
        self.observations = {
            "observed": {"dimensions": [1280, 720]},
            "derived": {"dominant_color": "red"},
            "inferred": {"mood": "dramatic"},
            "unknown": ["exact font"],
        }
        self.limitations = ["Actual CTR is unavailable."]
        self.record = make_evidence("inspect", self.source, self.observations, self.limitations)

    def test_deterministic_and_detached(self):
        reordered = dict(reversed(list(self.source.items())))
        record = make_evidence("inspect", reordered, self.observations, self.limitations)
        self.assertEqual(record, self.record)
        self.assertRegex(record["evidence_id"], r"^[0-9a-f]{64}$")
        self.source["image"] = "changed.png"
        self.observations["observed"]["dimensions"][0] = 1
        self.assertTrue(verify_evidence(record))
        self.assertEqual(record["source"]["image"], "portrait.png")
        self.assertEqual(record["observations"]["observed"]["dimensions"], [1280, 720])

    def test_tampering_and_schema_errors(self):
        for field, value in [
            ("operation", "other"), ("schema_version", True), ("parents", [1]),
            ("source", []), ("limitations", "unknown"), ("observations", None),
            ("evidence_id", "bogus"),
        ]:
            with self.subTest(field=field):
                changed = copy.deepcopy(self.record)
                changed[field] = value
                self.assertFalse(verify_evidence(changed))
        changed = copy.deepcopy(self.record)
        changed["observations"]["observed"]["dimensions"][0] = 1
        self.assertFalse(verify_evidence(changed))
        self.assertFalse(verify_evidence({**self.record, "extra": 1}))
        self.assertFalse(verify_evidence(None))

    def test_parent_link_and_flat_measurements(self):
        record = make_evidence("measure", self.source, {"width": 1280},
                               self.limitations, [self.record["evidence_id"]])
        self.assertEqual(record["observations"], {"width": 1280})
        self.assertTrue(verify_evidence(record))
        self.assertNotEqual(record["evidence_id"], self.record["evidence_id"])
        with self.assertRaises(ValueError):
            make_evidence("measure", {}, {}, [], ["bad-id"])

    def test_rejects_lossy_or_nonfinite_json(self):
        for value in [float("nan"), float("inf"), (1, 2), {"a": {1: 2}}]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    make_evidence("inspect", {}, {"value": value}, [])

    def test_round_trip_and_exclusive_create(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            write_evidence(path, self.record)
            self.assertEqual(read_evidence(path), self.record)
            before = path.read_bytes()
            with self.assertRaises(FileExistsError):
                write_evidence(path, self.record)
            self.assertEqual(path.read_bytes(), before)
            path.write_text(before.decode("utf-8").replace("portrait.png", "fake.png"), encoding="utf-8")
            with self.assertRaises(ValueError):
                read_evidence(path)

    def test_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            write_evidence(path, self.record)
            original = path.read_text(encoding="utf-8")
            path.write_text('{"operation":"inspect",' + original[1:], encoding="utf-8")
            with self.assertRaises(ValueError):
                read_evidence(path)


    def test_raw_document_rejects_nested_duplicate_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "document.json"
            for value in ['{"x":{"a":1,"a":2}}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}']:
                target.write_text(value, encoding="utf-8")
                with self.subTest(value=value), self.assertRaises(ValueError):
                    read_json_document(target)
            target.write_text('{"x":1.5}', encoding="utf-8")
            self.assertEqual(read_json_document(target), {"x": 1.5})
            with self.assertRaisesRegex(ValueError, "byte limit"):
                read_json_document(target, max_bytes=4)

    def test_windows_path_namespace_rejections(self):
        for value in [r"\\\\host\\share\\file", "C:file", "file:stream", "NUL.txt",
                      "COM¹.jpg", "LPT²", "CONOUT$", "bad?.json",
                      "foo. ", "nested/../secret"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                _validate_local_path_syntax(value)
        _validate_local_path_syntax("ordinary folder/évidence.json")


if __name__ == "__main__":
    unittest.main()
