import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ret.evidence import make_evidence
from ret.studio import build_studio_plan, bind_studio_direction


class StudioPlanTests(unittest.TestCase):
    def fixture(self, *, hits=True, linked=True):
        digest = "a" * 64
        eid = "b" * 64
        art = {
            "story_event": "An old clock stopped between a notebook and a phone.",
            "composition": "A low side angle and one clear centre of interest.",
            "material_and_light": "Visible bronze grain and a coherent warm window key.",
            "typography": "A two-word title in clear blank space.",
            "anti_generic": "No floating icons or unrelated objects.",
        }
        direction = {"direction_id": "object-event", "visual_mechanism": "object-event",
                     "art_direction": art, "topic_specific_evidence": True, "reference_hits": ([{
                         "image_sha256": digest if linked else "c" * 64,
                         "evidence_id": eid,
                         "matched_regions": [{"literal_excerpt": "Clock next to an open book", "category": "subject", "bbox": [0,0,1,1], "excerpt_truncated": False, "matching_tags": ["clock"]}],
                     }] if hits else [])}
        return make_evidence("brief", {"topic": "Discipline", "title": "CHOOSE FOCUS"}, {
            "sources": [{"evidence_id": eid, "source": {"sha256": digest}}],
            "supplied_visual_annotations": [{"image_sha256": digest, "regions": [{"literal_content": "Clock next to an open book", "category": "subject", "bbox": [0,0,1,1], "tags": ["clock"]}]}],
            "creative_directions": [direction, direction],
        }, [])

    def test_studio_plan_binds_reference_and_avoids_duplicate_mechanism(self):
        result = build_studio_plan(self.fixture(), 1)
        self.assertEqual(result["disposition"], "actionable_hypotheses")
        self.assertFalse(result["production_ready"])
        self.assertEqual(result["planned_count"], 1)
        prompt = result["directions"][0]["artwork_prompt"]
        self.assertIn("bronze grain", prompt)
        self.assertIn("never synthesize a person", prompt)
        two = build_studio_plan(self.fixture(), 2)
        self.assertEqual(two["disposition"], "insufficient_specific_evidence")

    def test_rejects_unbound_or_unreviewed_reference(self):
        with self.assertRaisesRegex(ValueError, "unbound"):
            build_studio_plan(self.fixture(linked=False))
        result = build_studio_plan(self.fixture(hits=False))
        self.assertEqual(result["planned_count"], 0)

    def test_rejects_rehashed_but_unrelated_region(self):
        b = self.fixture()
        b["observations"]["creative_directions"][0]["reference_hits"][0]["matched_regions"][0]["literal_excerpt"] = "different scene"
        b = make_evidence("brief", b["source"], b["observations"], b["limitations"])
        with self.assertRaisesRegex(ValueError, "unbound visual region"):
            build_studio_plan(b, 1)

    def test_studio_binding_matches_exact_plan(self):
        brief = self.fixture()
        result = build_studio_plan(brief, 1)
        plan = make_evidence("studio-plan", {"brief_evidence_id": brief["evidence_id"], "count": 1}, result, [], [brief["evidence_id"]])
        contract = bind_studio_direction(brief, plan, "object-event", "The new clock scene echoes the observed object and task contrast.")
        self.assertFalse(contract["visual_truth_verified"])
        self.assertEqual(contract["reference_sha256s"], ["a" * 64])
        with self.assertRaisesRegex(ValueError, "Direction"):
            bind_studio_direction(brief, plan, "unrelated", "The new clock scene echoes the observed object and task contrast.")
        plan["observations"]["directions"][0]["scene"] = "Unrelated scene"
        plan = make_evidence("studio-plan", plan["source"], plan["observations"], [], plan["parents"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            bind_studio_direction(brief, plan, "object-event", "The new clock scene echoes the observed object and task contrast.")

    def test_rejects_invalid_brief_and_count(self):
        with self.assertRaises(ValueError):
            build_studio_plan(self.fixture(), 11)
        with self.assertRaises(ValueError):
            build_studio_plan({})

    def test_cli_writes_and_verifies_plan(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as dest:
            b = Path(dest) / "brief.json"
            o = Path(dest) / "plan.json"
            b.write_text(json.dumps(self.fixture()), encoding="utf-8")
            cmd = [sys.executable, "-B", "-m", "ret"]
            p = subprocess.run(cmd + ["studio-plan", "--brief", str(b), "--count", "1", "--out", str(o)],
                               cwd=repo, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            p = subprocess.run(cmd + ["verify", str(o)], cwd=repo, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_batch_manifest_cannot_escape(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as dest:
            root = Path(dest)
            manifest = root / "batch.json"
            reference = root / "reference.json"
            reference.write_text(json.dumps(self.fixture()),encoding="utf-8")
            manifest.write_text(json.dumps({"candidates":[{"path":"../other.png"},{"path":"two.jpg"}]}),encoding="utf-8")
            p = subprocess.run([sys.executable, "-B", "-m", "ret", "batch-quality",
                "--manifest", str(manifest), "--evidence", str(reference), "--out", str(root/"qa.json")],
                cwd=repo,capture_output=True,text=True)
            self.assertEqual(p.returncode, 2, p.stdout+p.stderr)
            self.assertIn("relative to the manifest", p.stderr)
