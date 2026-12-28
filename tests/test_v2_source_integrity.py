"""Adversarial V2 evidence regression; synthetic pixels, never editorial receipts."""
from __future__ import annotations

import copy
import unittest

try:
    from . import test_v2_integration as fixture
except ImportError:  # unittest discover -s tests
    import test_v2_integration as fixture

from ret.audit import audit_records
from ret.evidence import make_evidence
from ret.studio import build_studio_plan


class V2SourceIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = fixture.V2IntegrationTests
        cls.addClassCleanup(cls.f.doClassCleanups)
        cls.f.setUpClass()
        cls.rows = [cls.f.one, cls.f.two]
        cls.refs = sorted(cls.f.refs.glob("*.png"))
        paths = cls.refs + [cls.f.notes]
        for row in cls.rows:
            paths.extend(cls.f.root / row[key] for key in ("path", "studio_plan"))
            stem = (cls.f.root / row["path"]).stem
            paths.append(cls.f.root / (stem + "-recipe.json"))
        cls.source_map = {cls.f.sha(p): str(p) for p in paths}

    def strict_batch(self, stem, source_map=None):
        manifest = self.f.write(stem + "-manifest.json", {"candidates": self.rows})
        out = self.f.root / (stem + "-qa.json")
        args = ["batch-quality", "--manifest", manifest, "--evidence",
                self.f.corpus, self.f.ann, "--require-studio", "--out", out]
        if source_map is not None:
            args.extend(("--source-map", self.f.write(stem + "-source-map.json", source_map)))
        self.f.cli(*args, expected=2)
        return self.f.read(out)["observations"]

    def test_full_map_verifies_source_bytes_but_not_visual_approval(self):
        report = self.strict_batch("source-full", self.source_map)
        self.assertTrue(report["studio_source_verification_complete"])
        self.assertTrue(report["studio_graph_complete"])
        self.assertFalse(report["blocking_reasons"])
        self.assertEqual(report["disposition"], "needs_review")
        self.assertTrue(all(row["visual_review"]["status"] == "missing"
                            for row in report["candidate_results"]))

    def test_missing_or_incomplete_source_map_does_not_clear(self):
        incomplete = dict(self.source_map)
        incomplete.pop(self.f.sha(self.refs[0]))
        for stem, mapping in (("source-absent", None), ("source-partial", incomplete)):
            with self.subTest(stem=stem):
                report = self.strict_batch(stem, mapping)
                self.assertFalse(report["studio_source_verification_complete"])
                self.assertTrue(report["studio_graph_complete"])
                self.assertEqual(report["disposition"], "needs_review")
                self.assertTrue(any("source verification" in reason["reason"]
                                    for reason in report["incomplete_reasons"]))

    def test_wrong_source_bytes_block_even_with_complete_graph(self):
        stale = dict(self.source_map)
        stale[self.f.sha(self.refs[0])] = str(self.refs[1])
        report = self.strict_batch("source-stale", stale)
        self.assertFalse(report["studio_source_verification_complete"])
        self.assertTrue(report["studio_graph_complete"])
        self.assertEqual(report["disposition"], "blocked")
        self.assertTrue(any("source file bytes" in reason["reason"]
                            for reason in report["blocking_reasons"]))

    def test_explicit_unavailable_source_blocks(self):
        unavailable = dict(self.source_map)
        unavailable[self.f.sha(self.refs[0])] = str(self.f.root / "nonexistent-source.png")
        report = self.strict_batch("source-unavailable", unavailable)
        self.assertFalse(report["studio_source_verification_complete"])
        self.assertTrue(report["studio_graph_complete"])
        self.assertEqual(report["disposition"], "blocked")
        self.assertTrue(any("source file bytes" in reason["reason"]
                            for reason in report["blocking_reasons"]))

    def test_rehashed_unrelated_direction_with_genuine_hits_rejected(self):
        brief = self.f.read(self.f.root / self.f.one["brief"])
        observations = copy.deepcopy(brief["observations"])
        direction = next(d for d in observations["creative_directions"]
                         if d.get("topic_specific_evidence") is True and d.get("reference_hits"))
        direction["direction_id"] = "unrelated-synthetic-mechanism"
        direction["visual_mechanism"] = "unrelated-synthetic-mechanism"
        direction["art_direction"]["story_event"] = (
            "Deliberately unrelated synthetic test: toaster selling tomatoes at a market.")
        observations["creative_directions"] = [direction]
        forged = make_evidence("brief", brief["source"], observations,
                               brief["limitations"], brief["parents"])
        # An intact digest and valid hits alone are insufficient to clear replay.
        plan_obs = build_studio_plan(forged, 1)
        self.assertEqual(plan_obs["disposition"], "actionable_hypotheses")
        plan = make_evidence("studio-plan", {"brief_evidence_id": forged["evidence_id"],
                             "count": 1}, plan_obs, [], [forged["evidence_id"]])
        graph = audit_records([self.f.read(self.f.corpus), self.f.read(self.f.ann), forged, plan])
        self.assertFalse(graph["graph_complete"])
        self.assertTrue(any(issue["evidence_id"] == forged["evidence_id"] and
                            "creative directions differ" in issue["detail"]
                            for issue in graph["record_issues"]))


if __name__ == "__main__":
    unittest.main()
