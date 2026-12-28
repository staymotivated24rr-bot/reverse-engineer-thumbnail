import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
from ret.metrics import analyze_image
from ret.evidence import make_evidence
from ret.dedup import cluster_duplicates


class DedupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def record(self, path):
        result = analyze_image(path)
        return make_evidence("inspect", result["source"], result["observations"], result["limitations"])

    def pattern(self, name, alternate=False):
        path = self.root / name
        im = Image.new("RGB", (640, 360), (33, 42, 94))
        draw = ImageDraw.Draw(im)
        if alternate:
            for i in range(0, 640, 40):
                draw.rectangle((i, 0, i+19, 359), fill=(225, 195, 140))
        else:
            draw.rectangle((12, 20, 180, 340), fill=(220, 180, 20))
            draw.ellipse((192, 45, 460, 310), fill=(140, 224, 200))
            draw.polygon(((480, 00), (640, 0), (600, 330)), fill=(230, 40, 60))
        im.save(path)
        return path

    def test_reencoded_resized_and_exact_duplicate(self):
        source = self.pattern("source.png")
        resized = self.root / "resized.jpg"
        with Image.open(source) as original:
            original.resize((320, 180), Image.Resampling.LANCZOS).save(resized, quality=85)
        duplicate = self.root / "copy.png"
        duplicate.write_bytes(source.read_bytes())
        distinct = self.pattern("distinct.png", alternate=True)
        report = cluster_duplicates([self.record(p) for p in (source, resized, duplicate, distinct)])
        self.assertEqual(report["coverage"]["image_occurrence_count"], 4)
        self.assertEqual(report["coverage"]["distinct_declared_source_sha256_count"], 3)
        self.assertEqual(report["coverage"]["candidate_pair_count"], 1)
        self.assertEqual(len(report["exact_duplicate_groups"][0]["occurrences"]), 2)
        self.assertEqual(len(report["near_duplicate_candidate_clusters"]), 1)
        self.assertEqual(len(report["near_duplicate_candidate_clusters"][0]["member_sha256s"]), 2)

    def test_low_information_does_not_link_flat_colors(self):
        p1, p2 = self.root/"a.png", self.root/"b.png"
        for p,c in ((p1, (100,10,20)), (p2, (110,10,20))):
            Image.new("RGB",(100,100),c).save(p)
        report = cluster_duplicates([self.record(p1), self.record(p2)])
        self.assertEqual(report["coverage"]["signature_status_counts"]["low_information"], 2)
        self.assertEqual(report["coverage"]["candidate_pair_count"], 0)

    def test_missing_and_tampered_evidence(self):
        p = self.pattern("a.png")
        record = self.record(p)
        obs = dict(record["observations"])
        del obs["perceptual_signature"]
        old = make_evidence("inspect", record["source"], obs, record["limitations"])
        coverage = cluster_duplicates([old])["coverage"]
        self.assertEqual(coverage["signature_status_counts"]["missing_or_incompatible"], 1)
        self.assertFalse(coverage["all_occurrences_have_usable_signatures"])
        record["observations"]["brightness_mean_luma"] = 0.99
        with self.assertRaises(ValueError):
            cluster_duplicates([record])

    def test_same_digest_conflicting_record_and_duplicate_id(self):
        p = self.pattern("a.png")
        original = self.record(p)
        obs = dict(original["observations"])
        obs["brightness_mean_luma"] = 0.99
        altered = make_evidence("inspect", original["source"], obs, original["limitations"])
        report = cluster_duplicates([original, altered])
        self.assertEqual(len(report["signature_conflicts"]), 1)
        self.assertFalse(report["coverage"]["all_occurrences_have_usable_signatures"])
        with self.assertRaises(ValueError):
            cluster_duplicates([original, original])

    def test_corpus_rows_and_reported_failures(self):
        p = self.pattern("a.png")
        raw = analyze_image(p)
        corpus = make_evidence("corpus", {}, {"rows":[{"image":"a.png", "image_analysis":raw}], "failed_image_count":1}, [])
        report = cluster_duplicates([corpus])
        self.assertEqual(report["coverage"]["image_occurrence_count"], 1)
        self.assertEqual(report["coverage"]["reported_failed_source_images"], 1)
        self.assertFalse(report["coverage"]["all_source_occurrences_available"])

    def test_complete_pair_counts_with_bounded_exemplars(self):
        p = self.pattern("a.png")
        raw = analyze_image(p)
        # Synthetic declarations exercise pair output limit, not proof of real file equivalence.
        rows = []
        for n in range(80):
            source = dict(raw["source"], sha256=f"{n:064x}")
            rows.append({"image":f"{n}.png", "image_analysis":{"source":source, "observations":raw["observations"]}})
        corpus = make_evidence("corpus", {}, {"rows":rows}, [])
        report = cluster_duplicates([corpus])
        self.assertEqual(report["coverage"]["candidate_pair_count"], 3160)
        self.assertEqual(report["coverage"]["returned_pair_count"], 2000)
        self.assertEqual(report["coverage"]["omitted_pair_exemplars"], 1160)
        cluster = report["near_duplicate_candidate_clusters"][0]
        self.assertEqual(cluster["direct_candidate_pair_count"], 3160)
        self.assertEqual(len(cluster["member_sha256s"]), 80)

    def test_linked_directory_failure_is_not_complete_coverage(self):
        raw = analyze_image(self.pattern("a.png"))
        corpus = make_evidence("corpus", {}, {"rows":[{"image":"a.png","image_analysis":raw}],
                "failed_image_count":0,"candidate_image_count":1,"failures":[{"image":"linked","error":"not traversed"}]}, [])
        coverage = cluster_duplicates([corpus])["coverage"]
        self.assertEqual(coverage["reported_corpus_failure_entries"], 1)
        self.assertFalse(coverage["all_source_occurrences_available"])
