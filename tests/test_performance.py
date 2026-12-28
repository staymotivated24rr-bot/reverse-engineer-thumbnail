import hashlib
import unittest

from ret.evidence import make_evidence
from ret.performance import compare_performance_cohorts


def sha(i):
    return hashlib.sha256(str(i).encode()).hexdigest()


def row(i,views=1000,channel="A",**changes):
    data={"image_analysis":{"source":{"sha256":sha(i)}},"video_id":str(i),
          "channel":channel,"cohort":"documentary","published_at":"2026-01-01",
          "captured_at":"2026-01-11","views":views}
    data.update(changes)
    return data


def corpus(rows):
    return make_evidence("corpus",{},{"rows":rows},[])


def patterns(groups):
    return make_evidence("patterns",{},{"groups":[
        {"group_id":name,"member_sha256":[sha(i) for i in members]} for name,members in groups.items()]},[])


def tags(entries):
    return make_evidence("semantic_tags",{},{"tags":[{"image_sha256":sha(i),"tag_values":v} for i,v in entries.items()]},[])


class PerformanceTests(unittest.TestCase):
    def sample(self):
        return [row(i,3000 if i<5 else 1000) for i in range(17)]

    def test_matched_comparisons_and_known_unknown_denominators(self):
        data=corpus(self.sample())
        pattern=patterns({"family-01":range(5),"family-02":range(5,17)})
        labels=tags({i:{"portrait":"present" if i<5 else "absent",
                        "glow":"present"} for i in range(10)})
        report=compare_performance_cohorts(data,pattern,labels)
        self.assertEqual(report["status"],"descriptive matched comparisons available")
        self.assertEqual(report["matched_strata_with_enough_videos"],1)
        stratum=report["strata"][0]
        self.assertEqual(stratum["high_count"],5)
        self.assertEqual(stratum["ordinary_count"],12)
        frequencies={f["name"]:f for f in stratum["pattern_frequencies"]}
        self.assertEqual(frequencies["family-01"]["fraction_difference_high_minus_ordinary"],1)
        portrait=frequencies["portrait"]
        self.assertEqual(portrait["ordinary"]["unknown_count"],7)
        self.assertEqual(portrait["ordinary"]["known_count"],5)
        self.assertEqual(portrait["fraction_difference_high_minus_ordinary"],1)

    def test_impossibly_large_view_counts_are_excluded(self):
        data=corpus([row(1,views=10**350)])
        result=compare_performance_cohorts(data)
        self.assertEqual(result["eligible_unique_video_count"],0)
        self.assertIn("signed-64-bit",result["exclusions"][0]["error"])

    def test_no_metadata_or_insufficient_samples(self):
        no_metadata=corpus([{"image_analysis":{"source":{"sha256":sha(1)}}}])
        self.assertEqual(compare_performance_cohorts(no_metadata)["status"],"no usable metadata")
        few=corpus([row(i) for i in range(5)])
        report=compare_performance_cohorts(few,patterns({"a":range(5)}))
        self.assertEqual(report["status"],"insufficient matched samples or explicitly known patterns")
        self.assertFalse(report["strata"][0]["pattern_frequencies"])

    def test_channel_capture_and_age_are_not_pooled(self):
        rows=self.sample()
        rows.extend([row(i,3000,channel="B") for i in range(20,25)])
        rows.extend([row(i,3000,captured_at="2026-01-25") for i in range(25,30)])
        rows.extend([row(i,3000,published_at="2026-01-08") for i in range(30,35)])
        report=compare_performance_cohorts(corpus(rows),patterns({"a":range(35)}))
        self.assertEqual(len(report["strata"]),4)
        self.assertEqual(report["matched_strata_with_enough_videos"],1)
        self.assertTrue(all(s["capture_span_days"]<7 and s["publication_age_ratio"]<=1.5+1e-12 for s in report["strata"]))

    def test_reused_hash_rows_excluded(self):
        rows=self.sample()
        other=row(20,image_analysis=rows[0]["image_analysis"])
        result=compare_performance_cohorts(corpus(rows+[other]),patterns({"a":range(17)}))
        self.assertEqual(result["excluded_row_count"],2)
        self.assertEqual(result["eligible_unique_video_count"],16)
        self.assertEqual(result["matched_strata_with_enough_videos"],0)

    def test_digest_and_multiple_family_assignments(self):
        data=corpus(self.sample())
        pattern=patterns({"a":range(5),"b":range(4,17)})
        with self.assertRaisesRegex(ValueError,"multiply assigned"):
            compare_performance_cohorts(data,pattern)
        data["observations"]["rows"][0]["views"]=7
        with self.assertRaisesRegex(ValueError,"verified"):
            compare_performance_cohorts(data,patterns({"a":range(17)}))

    def test_region_tags_positive_only_never_count_missing_as_absent(self):
        annotations=[{"image_sha256":sha(i),"regions":[{"tags":["psychedelic-lighting"]}]} for i in range(10)]
        labels=make_evidence("annotations",{},{"annotations":annotations},[])
        result=compare_performance_cohorts(corpus(self.sample()),patterns({"a":range(17)}),labels)
        tag=next(f for f in result["strata"][0]["pattern_frequencies"] if f["name"]=="psychedelic-lighting")
        self.assertEqual(tag["ordinary"]["absent_count"],0)
        self.assertEqual(tag["ordinary"]["unknown_count"],7)
        self.assertEqual(tag["ordinary"]["known_coverage_fraction"],5/12)
        self.assertIsNone(tag["fraction_difference_high_minus_ordinary"])

    def test_500_video_matched_bounds_and_leave_one_out_medians(self):
        from statistics import median
        from time import perf_counter
        rows=[row(i,3000 if i<100 else 1000+(i%5)*100) for i in range(500)]
        data=corpus(rows)
        pattern=patterns({"high":range(100),"ordinary":range(100,500)})
        started=perf_counter()
        result=compare_performance_cohorts(data,pattern)
        elapsed=perf_counter()-started
        members=result["strata"][0]["members"]
        self.assertEqual(result["eligible_unique_video_count"],500)
        self.assertEqual(len(members),500)
        self.assertEqual(result["strata"][0]["high_count"],100)
        self.assertEqual(result["strata"][0]["ordinary_count"],400)
        for member in members:
            expected=median(other["views_per_day"] for other in members if other is not member)
            self.assertEqual(member["peer_median_views_per_day"],expected)
        print(f"500-video cohort: 500 samples, 100 high, 400 ordinary, {elapsed:.3f}s")

    def test_limits_and_invalid_optional_digest_with_no_metadata(self):
        oversized=corpus([row(i) for i in range(1001)])
        with self.assertRaisesRegex(ValueError,"1000"):
            compare_performance_cohorts(oversized)
        blank=corpus([])
        altered=patterns({"a":[1]})
        altered["observations"]["groups"][0]["group_id"]="changed"
        with self.assertRaisesRegex(ValueError,"verified"):
            compare_performance_cohorts(blank,altered)
        tagset=tags({0:{f"tag-{i}":"present" for i in range(257)}})
        with self.assertRaisesRegex(ValueError,"256"):
            compare_performance_cohorts(corpus(self.sample()),patterns({"a":range(17)}),tagset)

    def test_presence_only_does_not_infer_absence(self):
        labels=make_evidence("semantic_tags",{},{"tags":[{"image_sha256":sha(i),"tags":["glow"]}
                                      for i in range(5)]},[])
        report=compare_performance_cohorts(corpus(self.sample()),patterns({"a":range(17)}),labels)
        glow=next(f for f in report["strata"][0]["pattern_frequencies"] if f["name"]=="glow")
        self.assertEqual(glow["ordinary"]["unknown_count"],12)
        self.assertIsNone(glow["ordinary"]["present_fraction"])
        self.assertIsNone(glow["fraction_difference_high_minus_ordinary"])


if __name__=="__main__":
    unittest.main()
