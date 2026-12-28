"""Independent integration tests for generate's explicit review coverage gate.

All inputs and annotation fixtures are synthetic. Structural annotation success
is never asserted to be proof that a reviewer inspected images or of audience CTR.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = self.root / "test refs"
        self.refs.mkdir()
        self.a = self.refs / "ring.png"
        self.b = self.refs / "triangle.png"
        first = Image.new("RGB", (320, 180), "#16162e")
        ImageDraw.Draw(first).ellipse((60, 45, 150, 135), outline="#eabd70", width=14)
        first.save(self.a)
        second = Image.new("RGB", (320, 180), "#3a2234")
        ImageDraw.Draw(second).polygon([(155,30),(80,145),(225,145)],fill="#99d6cb")
        second.save(self.b)
        self.topic, self.title = "Choice and freedom", "Who makes your choices?"

    def run_cli(self, *args, ok=True):
        res = subprocess.run(
            [sys.executable, "-B", "-m", "ret", *map(str, args)],
            cwd=REPO, capture_output=True, encoding="utf-8", errors="replace",
            timeout=120,
        )
        if ok:
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            return json.loads(res.stdout)
        self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
        return res

    def generate(self, output, *args, ok=True):
        return self.run_cli("generate", self.topic, "--title", self.title,
                            "--references", self.refs, "--output-dir", output, *args, ok=ok)

    @staticmethod
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def notes(self, complete=False):
        fixture = [
            {"image_sha256": self.sha(self.a),
             "regions": [{"bbox": [0.1875, .25, .28125, .5], "category": "subject",
                          "literal_content": "Synthetic test fixture: a gold outline ring on a dark ground."}],
             "unknown": ["Structural test annotation, not an actual independent reviewer report."]},
        ]
        if complete:
            fixture.append(
                {"image_sha256": self.sha(self.b),
                 "regions": [{"bbox": [.25, .1667, .454, .6389], "category": "subject",
                              "literal_content": "Synthetic test fixture: a filled mint triangular shape."}],
                 "unknown": ["Structural test annotation, not an actual independent reviewer report."]},
            )
        p = self.root / ("complete.json" if complete else "partial.json")
        p.write_text(json.dumps(fixture), encoding="utf-8")
        return p

    def check_outputs(self, output, result, draft, reviewed):
        self.assertEqual(len(result["thumbnails"]), 3)
        self.assertEqual(result["draft_only"], draft)
        self.assertEqual(result["visual_review_structurally_complete"], reviewed)
        self.assertEqual(sorted(p.name for p in output.glob("*.jpg")),
                         ["thumbnail-1.jpg", "thumbnail-2.jpg", "thumbnail-3.jpg"])
        start = json.loads((output / "run-start.json").read_text(encoding="utf-8"))
        final = json.loads((output / "run-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(start["status"], "started")
        self.assertEqual(start["completion_manifest"], "run-manifest.json")
        self.assertEqual(final, result)
        self.assertEqual(final["status"], "candidate_images_rendered")
        self.assertTrue(final["candidate_pending_review"])
        brief = json.loads((output / "brief.json").read_text(encoding="utf-8"))
        self.assertEqual(brief["observations"]["workflow_disposition"]["draft_only"], draft)
        self.assertEqual(brief["observations"]["workflow_disposition"]["visual_review_structurally_complete"], reviewed)
        self.assertEqual(brief["evidence_id"], result["brief_evidence_id"])
        self.run_cli("verify", output/"corpus.json")
        self.run_cli("verify", output/"brief.json")
        hashes = set()
        for entry in result["thumbnails"]:
            image = output / entry["image"]
            with Image.open(image) as actual:
                self.assertEqual(actual.size, (1280, 720))
                self.assertEqual(actual.format, "JPEG")
            actual_hash = self.sha(image)
            self.assertEqual(entry["sha256"], actual_hash)
            hashes.add(actual_hash)
            record = image.with_suffix(".json")
            self.run_cli("verify", record)
            payload = json.loads(record.read_text(encoding="utf-8"))
            self.assertEqual(payload["evidence_id"], entry["evidence_id"])
            self.assertEqual(payload["source"]["output_sha256"], actual_hash)
            self.assertEqual(payload["parents"], [brief["evidence_id"]])
            self.assertEqual(payload["observations"]["draft_only"], draft)
            self.assertTrue(payload["observations"]["candidate_pending_review"])
            quality_record = image.with_name(image.stem + "-quality.json")
            self.run_cli("verify", quality_record)
            quality = json.loads(quality_record.read_text(encoding="utf-8"))
            self.assertEqual(quality["evidence_id"], entry["quality_evidence_id"])
            self.assertEqual(quality["source"]["candidate_sha256"], actual_hash)
            self.assertEqual(entry["technical_failure_count"], quality["observations"]["technical_failure_count"])
            self.assertIs(type(entry["technical_failure_count"]), int)
            self.assertEqual(quality["observations"]["render_binding"]["status"], "bound")
            self.assertEqual(len(entry["previews"]), 2)
            expected = {(320,180),(160,90)}
            actual = set()
            for item in entry["previews"]:
                preview = output / item["path"]
                self.assertEqual(self.sha(preview), item["sha256"])
                with Image.open(preview) as img:
                    self.assertEqual(img.format, "PNG")
                    actual.add(img.size)
            self.assertEqual(actual, expected)
        self.assertEqual(len(hashes), 3)

    def test_requires_explicit_draft_or_annotations(self):
        output = self.root / "reject-missing"
        resp = self.generate(output, ok=False)
        self.assertIn("annotations", resp.stderr.lower())
        self.assertFalse(output.exists())
        partial = self.root / "reject-partial"
        resp = self.generate(partial, "--annotations-json", self.notes(), ok=False)
        self.assertIn("incomplete", resp.stderr.lower())
        self.assertFalse(partial.exists())

    def test_draft_no_annotations_exact_outputs_and_sheets(self):
        output = self.root / "draft"
        result = self.generate(output, "--draft", "--review-sheets")
        self.check_outputs(output, result, draft=True, reviewed=False)
        self.assertFalse((output/"annotations.json").exists())
        manifest = json.loads((output/"review-pages"/"manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["coverage"]["successes"], 2)
        self.assertEqual(manifest["coverage"]["visual_inspection_count"], 0)
        prior = (output/"thumbnail-1.jpg").read_bytes()
        self.generate(output, "--draft", ok=False)
        self.assertEqual((output/"thumbnail-1.jpg").read_bytes(), prior)
        self.generate(self.refs/"bad-output", "--draft", ok=False)
        self.assertFalse((self.refs/"bad-output").exists())

    def test_complete_structural_gate_and_explicit_partial_draft(self):
        output = self.root / "partial-draft"
        result = self.generate(output, "--draft", "--annotations-json", self.notes())
        self.check_outputs(output, result, draft=True, reviewed=False)
        ann = json.loads((output/"annotations.json").read_text(encoding="utf-8"))
        self.assertEqual(ann["observations"]["reviewed_image_count"], 1)
        self.run_cli("verify", output/"annotations.json")
        complete = self.root / "structurally-complete"
        result = self.generate(complete, "--annotations-json", self.notes(complete=True))
        self.check_outputs(complete, result, draft=False, reviewed=True)
        ann = json.loads((complete/"annotations.json").read_text(encoding="utf-8"))
        self.assertEqual(ann["observations"]["expected_image_count"], 2)
        self.assertEqual(ann["observations"]["reviewed_image_count"], 2)
        self.assertTrue(ann["observations"]["complete"])
        self.assertTrue(any("structural" in s.lower() or "independent" in s.lower()
                            for s in ann["limitations"] + ann["observations"]["limitations"]))

    def test_english_script_and_incomplete_run(self):
        output = self.root / "non-English"
        self.title = "\u0915\u094c\u0928"
        resp = self.generate(output, "--draft", ok=False)
        self.assertIn("english", resp.stderr.lower())
        self.assertFalse(output.exists())
        self.title = "Who makes your choices?"
        incomplete = self.root / "incomplete"
        self.generate(incomplete, "--draft", "--subject", self.a, ok=False)
        self.assertFalse((incomplete / "run-manifest.json").exists())
        if incomplete.exists():
            start = json.loads((incomplete / "run-start.json").read_text(encoding="utf-8"))
            self.assertEqual(start["status"], "started")

    def test_decode_failure_cannot_look_complete(self):
        (self.refs/"broken.png").write_bytes(b"invalid PNG")
        output = self.root/"failed-reference"
        self.generate(output, "--annotations-json", self.notes(complete=True), ok=False)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
