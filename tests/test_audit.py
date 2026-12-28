import copy
import hashlib
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from PIL import Image

from ret.annotations import validate_annotations
from ret.audit import audit_records
from ret.evidence import make_evidence


def digest(data):
    return hashlib.sha256(data).hexdigest()


def note(sha):
    return {
        "image_sha256": sha,
        "regions": [{"bbox": [0, 0, 1, 1], "category": "background",
                     "literal_content": "Dark blue background"}],
        "unknown": [],
    }


def source_ref(record):
    return {key: record[key] for key in ("evidence_id", "operation", "source", "limitations")}


def brief_record(reference, annotations, virtual=None):
    ref = reference if virtual is None else virtual
    return make_evidence("brief", {"topic": "Plato", "title": "What is truth?"},
        {"topic": "Plato", "title": "What is truth?", "sources": [source_ref(ref)],
         "supplied_visual_annotations": annotations["observations"]["annotations"]},
        [], [reference["evidence_id"], annotations["evidence_id"]])


def render_record(brief, sha, assets=None):
    return make_evidence("render", {"name": "thumbnail.jpg", "output_sha256": sha},
        {"topic": "Plato", "title": "What is truth?", "width": 1280, "height": 720,
         "output_name": "thumbnail.jpg", "format": "JPEG", "asset_records": assets or {}},
        [], [brief["evidence_id"]])


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.images = b"fixture reference bytes"
        self.notes = b"fixture annotation bytes"
        self.output = b"fixture render bytes"
        self.image_sha = digest(self.images)
        self.notes_sha = digest(self.notes)
        self.output_sha = digest(self.output)
        self.inspect = make_evidence("inspect", {"sha256": self.image_sha}, {}, [])
        report = validate_annotations([self.inspect], [note(self.image_sha)])
        self.annotation = make_evidence("annotations",
            {"annotation_file_sha256": self.notes_sha}, report, [], [self.inspect["evidence_id"]])
        self.brief = brief_record(self.inspect, self.annotation)
        self.render = render_record(self.brief, self.output_sha)
        self.chain = [self.inspect, self.annotation, self.brief, self.render]

    def test_complete_still_not_publication_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = {}
            for name, data in [("reference", self.images), ("annotations", self.notes), ("output", self.output)]:
                p = root / name
                p.write_bytes(data)
                paths[digest(data)] = p
            before = {p: p.read_bytes() for p in paths.values()}
            result = audit_records(list(reversed(self.chain)), paths)
            self.assertTrue(result["graph_complete"], result["record_issues"])
            self.assertTrue(result["pipeline_complete"])
            self.assertTrue(result["annotation_coverage_complete"])
            self.assertTrue(result["source_verification_complete"])
            self.assertEqual(result["status"], "complete")
            self.assertFalse(result["ready_for_publish"])
            self.assertEqual(before, {p: p.read_bytes() for p in paths.values()})

    def test_missing_parents_and_unmapped_sources(self):
        report = audit_records([self.annotation, self.brief, self.render])
        self.assertFalse(report["graph_complete"])
        self.assertIn(self.inspect["evidence_id"], [x["parent_id"] for x in report["missing_parents"]])
        self.assertFalse(report["source_verification_complete"])
        self.assertEqual(report["status"], "partial")
        unverified = audit_records(self.chain)
        self.assertTrue(unverified["pipeline_complete"])
        self.assertFalse(unverified["source_verification_complete"])
        self.assertEqual(unverified["status"], "partial")

    def test_stale_named_file_and_unused_map_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            stale = Path(folder) / "reference"
            stale.write_bytes(b"changed")
            unused = Path(folder) / "nonexistent"
            report = audit_records(self.chain, {self.image_sha: stale, "f" * 64: unused})
            check = next(c for c in report["source_checks"] if c["expected_sha256"] == self.image_sha)
            self.assertEqual(check["status"], "stale")
            self.assertEqual(check["actual_sha256"], digest(b"changed"))
            self.assertEqual(report["unused_source_map_sha256"], ["f" * 64])

    def test_tamper_and_unsupported_operations(self):
        bad = copy.deepcopy(self.inspect)
        bad["source"]["sha256"] = "a" * 64
        unknown = make_evidence("external-claim", {}, {}, [])
        report = audit_records(self.chain + [bad, unknown])
        self.assertEqual(len(report["invalid_records"]), 1)
        self.assertEqual(len(report["unsupported_records"]), 1)
        self.assertFalse(report["graph_complete"])

    def test_false_annotation_coverage_claim_rejected(self):
        false_report = copy.deepcopy(self.annotation["observations"])
        false_report["reviewed_image_count"] = 99
        false = make_evidence("annotations", self.annotation["source"], false_report, [],
                              [self.inspect["evidence_id"]])
        report = audit_records([self.inspect, false])
        self.assertFalse(report["graph_complete"])
        self.assertIn("reviewed_image_count", report["record_issues"][0]["detail"])

    def test_reused_reference_asset_and_wrong_render_parent(self):
        copy_asset = render_record(self.brief, self.output_sha, {"subject": {"sha256": self.image_sha}})
        report = audit_records(self.chain[:-1] + [copy_asset])
        self.assertFalse(report["graph_complete"])
        self.assertTrue(any("reuses" in issue["detail"] for issue in report["record_issues"]))
        wrong = render_record(self.inspect, self.output_sha)
        report = audit_records([self.inspect, wrong])
        self.assertFalse(report["graph_complete"])

    def test_corpus_virtual_record_closure(self):
        analysis = {"source": self.inspect["source"], "observations": {}, "limitations": []}
        corpus = make_evidence("corpus", {"kind": "local-folder"},
            {"rows": [{"image_analysis": analysis}], "row_count": 1}, [])
        virtual = make_evidence("inspect", analysis["source"], {}, [], [corpus["evidence_id"]])
        report = validate_annotations([corpus], [note(self.image_sha)])
        ann = make_evidence("annotations", {"annotation_file_sha256": self.notes_sha}, report,
                            [], [corpus["evidence_id"]])
        brief = brief_record(corpus, ann, virtual=virtual)
        result = audit_records([corpus, ann, brief, render_record(brief, self.output_sha)])
        self.assertTrue(result["pipeline_complete"], result["record_issues"])
        bad_brief = brief_record(corpus, ann, virtual=self.inspect)
        result = audit_records([corpus, ann, bad_brief])
        self.assertFalse(result["graph_complete"])

    def test_native_4k_recipe_fingerprint(self):
        recipe_bytes = b"fixture recipe data"
        recipe_sha = digest(recipe_bytes)
        obs = {**self.render["observations"], "width": 3840, "height": 2160}
        obs.pop("output_name")
        obs["output"] = r"C:\\output\\thumbnail.jpg"
        render = make_evidence("render", {**self.render["source"], "recipe_sha256": recipe_sha},
                               obs, [], [self.brief["evidence_id"]])
        report = audit_records(self.chain[:-1] + [render])
        self.assertTrue(report["pipeline_complete"], report["record_issues"])
        self.assertEqual(report["render_coverage"][0]["declared_dimensions"], [3840, 2160])
        self.assertTrue(any(c["expected_sha256"] == recipe_sha and c["status"] == "unverified"
                            for c in report["source_checks"]))

    def test_patterns_and_quality_exact_parent_links(self):
        from ret.metrics import analyze_image
        from ret.patterns import discover_patterns
        from ret.quality import review_candidate
        with tempfile.TemporaryDirectory() as folder:
            ref_file = Path(folder) / "reference.png"
            Image.new("RGB", (32, 18), (25, 40, 150)).save(ref_file)
            raw = analyze_image(ref_file)
            inspect = make_evidence("inspect", raw["source"], raw["observations"], raw["limitations"])
            patterns = make_evidence("patterns", {"groups_requested": 3},
                                      discover_patterns([inspect], 3), [], [inspect["evidence_id"]])
            candidate = Path(folder) / "candidate.jpg"
            Image.new("RGB", (1280, 720), (180, 20, 55)).save(candidate)
            quality_data = review_candidate(candidate, [inspect, patterns])
            quality = make_evidence("quality", {"candidate_sha256": digest(candidate.read_bytes())},
                quality_data, [], [inspect["evidence_id"], patterns["evidence_id"]])
            result = audit_records([inspect, patterns, quality])
            self.assertTrue(result["graph_complete"], result["record_issues"])
            self.assertEqual(len(result["pattern_findings"]), 1)
            self.assertEqual(len(result["quality_findings"]), 1)
            self.assertFalse(result["ready_for_publish"])
            altered = copy.deepcopy(patterns["observations"])
            altered["actual_groups"] += 1
            bad_patterns = make_evidence("patterns", patterns["source"], altered, [], patterns["parents"])
            self.assertFalse(audit_records([inspect, bad_patterns])["graph_complete"])
            altered_quality = copy.deepcopy(quality_data)
            altered_quality["known_reference_sha256"] = ["f" * 64]
            bad_quality = make_evidence("quality", quality["source"], altered_quality, [], quality["parents"])
            self.assertFalse(audit_records([inspect, patterns, bad_quality])["graph_complete"])
            self.assertFalse(audit_records([quality])["graph_complete"])
            mapped = audit_records([inspect, patterns, quality], {
                raw["source"]["sha256"]: ref_file,
                digest(candidate.read_bytes()): candidate,
            })
            self.assertTrue(mapped["quality_measurements_recomputed"], mapped["record_issues"])
            forged = copy.deepcopy(quality_data)
            forged["candidate"]["observations"]["brightness_mean_luma"] = 0.0
            forged_quality = make_evidence("quality", quality["source"], forged, [], quality["parents"])
            mapped_forged = audit_records([inspect, patterns, forged_quality], {
                digest(candidate.read_bytes()): candidate,
            })
            self.assertFalse(mapped_forged["graph_complete"])
            self.assertTrue(any(e["code"] == "quality-recomputation" for e in mapped_forged["record_issues"]))
            missing_check = copy.deepcopy(quality_data)
            missing_check["technical_checks"] = missing_check["technical_checks"][:1]
            missing_check["technical_failure_count"] = int(missing_check["technical_checks"][0]["status"] == "fail")
            missing_check["unknown_check_count"] = len(missing_check["manual_checks"])
            bad = make_evidence("quality", quality["source"], missing_check, [], quality["parents"])
            self.assertFalse(audit_records([inspect, patterns, bad])["graph_complete"])

    def test_semantic_and_performance_recomputation_and_exact_corpus(self):
        from ret.semantics import summarize_tags
        from ret.performance import compare_performance_cohorts
        analysis = {"source": self.inspect["source"], "observations": {}, "limitations": []}
        corpus = make_evidence("corpus", {"kind": "local-folder"},
            {"rows": [{"image_analysis": analysis}], "row_count": 1}, [])
        tagged = note(self.image_sha)
        tagged["regions"][0]["tags"] = ["warm-red"]
        report = validate_annotations([corpus], [tagged])
        ann = make_evidence("annotations", {"annotation_file_sha256": self.notes_sha}, report,
                            [], [corpus["evidence_id"]])
        semantic_data = summarize_tags(ann)
        semantic = make_evidence("semantics", {"annotation_evidence_id": ann["evidence_id"]},
            semantic_data, [], [ann["evidence_id"]])
        perf_data = compare_performance_cohorts(corpus, None, ann)
        perf = make_evidence("performance", {"corpus_evidence_id": corpus["evidence_id"]},
            perf_data, [], [corpus["evidence_id"], ann["evidence_id"]])
        result = audit_records([perf, semantic, ann, corpus])
        self.assertTrue(result["graph_complete"], result["record_issues"])
        self.assertEqual(result["semantic_findings"][0]["images_with_any_tag"], 1)
        self.assertEqual(result["performance_findings"][0]["status"], "no usable metadata")
        modified = copy.deepcopy(semantic_data)
        modified["images_with_any_tag"] = 99
        false_sem = make_evidence("semantics", semantic["source"], modified, [], semantic["parents"])
        self.assertFalse(audit_records([corpus, ann, false_sem])["graph_complete"])
        modified = copy.deepcopy(perf_data)
        modified["input_row_count"] = 99
        false_perf = make_evidence("performance", perf["source"], modified, [], perf["parents"])
        self.assertFalse(audit_records([corpus, ann, false_perf])["graph_complete"])

    def test_actual_brief_builder_virtual_ids_and_dedup(self):
        from ret.brief import build_brief
        from ret.metrics import analyze_image
        from ret.dedup import cluster_duplicates
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reference.png"
            Image.new("RGB", (64, 36), (50, 70, 150)).save(path)
            raw = analyze_image(path)
            sha = raw["source"]["sha256"]
            corpus = make_evidence("corpus", {"kind": "local-folder"},
                {"rows": [{"image": path.name, "image_analysis": raw}], "row_count": 1}, [])
            annotations = validate_annotations([corpus], [note(sha)])
            ann = make_evidence("annotations", {"annotation_file_sha256": self.notes_sha},
                                annotations, [], [corpus["evidence_id"]])
            brief_data = build_brief([corpus], "Plato", "What is truth?", annotations["annotations"])
            brief = make_evidence("brief", {"topic": "Plato", "title": "What is truth?"},
                brief_data, [], [corpus["evidence_id"], ann["evidence_id"]])
            dedup_data = cluster_duplicates([corpus], 8, 10)
            dedup = make_evidence("dedup", {"dhash_threshold": 8, "phash_threshold": 10},
                dedup_data, [], [corpus["evidence_id"]])
            report = audit_records([dedup, brief, ann, corpus, render_record(brief, self.output_sha)])
            self.assertTrue(report["graph_complete"], report["record_issues"])
            self.assertEqual(report["dedup_findings"][0]["coverage"]["image_occurrence_count"], 1)
            wrong = copy.deepcopy(dedup_data)
            wrong["coverage"]["image_occurrence_count"] = 2
            false = make_evidence("dedup", dedup["source"], wrong, [], dedup["parents"])
            self.assertFalse(audit_records([corpus, false])["graph_complete"])

    def test_source_map_rejects_unsafe_paths_before_open(self):
        for path in [r"\\\\host\\share\\ref.png", "data.txt:secret", "COM¹.jpg", "nested/../secret.png"]:
            with self.subTest(path=path), patch("pathlib.Path.open", side_effect=AssertionError("must not open")):
                report = audit_records([self.inspect], {self.image_sha: path})
                self.assertEqual(report["source_checks"][0]["status"], "unavailable")
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "named.bin"
            p.write_bytes(self.images)
            actual_is_junction = getattr(Path, "is_junction", None)
            with patch("pathlib.Path.is_junction", create=True,
                       new=lambda candidate: candidate == p.parent or
                       (actual_is_junction(candidate) if actual_is_junction else False)):
                with patch("pathlib.Path.open", side_effect=AssertionError("must not open")):
                    report = audit_records([self.inspect], {self.image_sha: p})
                    self.assertEqual(report["source_checks"][0]["status"], "unavailable")

    def test_empty_graph_and_missing_visual_annotations(self):
        empty = audit_records([])
        self.assertEqual(empty["status"], "partial")
        self.assertFalse(empty["graph_complete"])
        brief = make_evidence("brief", self.brief["source"],
            {**self.brief["observations"], "supplied_visual_annotations": []},
            [], [self.inspect["evidence_id"]])
        report = audit_records([self.inspect, brief, render_record(brief, self.output_sha)])
        self.assertFalse(report["pipeline_complete"])
        self.assertFalse(report["annotation_coverage_complete"])


if __name__ == "__main__":
    unittest.main()
