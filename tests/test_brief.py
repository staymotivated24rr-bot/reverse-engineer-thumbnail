import unittest

from ret.brief import build_brief
from ret.evidence import make_evidence


def visual(value, hx="#203060", digest="a"*64):
    return make_evidence("inspect", {"filename": "source.png", "sha256": digest}, {
        "brightness_mean_luma": value, "contrast_luma_stddev": .2,
        "saturation_hsv_mean": .5, "edge_strength_mean": .1,
        "palette": [{"hex": hx, "share": .7}, {"hex": "#D0A030", "share": .3}],
        "grid_regions": [{"row": 1, "column": 1, "mean_luma": value,
                          "mean_edge_strength": .1}],
        "focal_edge_proxy": {"row": 1, "column": 1},
    }, ["pixel measures only"])


class BriefTests(unittest.TestCase):
    def test_measured_median_palette_and_hypotheses_separate(self):
        records = [visual(.2), visual(.6, "#203060", "b"*64)]
        brief = build_brief(records, "Plato", "What is real?")
        metric = next(t for t in brief["measured_trends"] if t["metric"] == "brightness_mean_luma")
        self.assertEqual(metric["sample_count"], 2)
        self.assertAlmostEqual(metric["median"], .4)
        self.assertAlmostEqual(brief["palette_summary"][0]["mean_image_share"], .7)
        self.assertEqual(brief["palette_summary"][0]["sample_count"], 2)
        self.assertEqual(brief["focal_edge_proxy_distribution"][0]["share"], 1)
        self.assertTrue(brief["reference_only"])
        self.assertEqual(len({c["layout"] for c in brief["concepts"]}), 3)
        self.assertTrue(all("No generated people" in " ".join(c["production_rules"]) for c in brief["concepts"]))
        self.assertTrue(all(c["mobile_verification"] for c in brief["concepts"]))
        self.assertIn("hypotheses", brief)
        self.assertTrue(any("No performance or CTR predictions" in s for s in brief["limitations"]))

    def test_sha_dedup_and_ignore_nonvisual_meta(self):
        record = visual(.2)
        duplicate = visual(.6)
        meta = make_evidence("video", {"filename":"meta"}, {"views": 1_000_000}, ["not CTR"])
        brief = build_brief([record, duplicate, meta], "Mind", "What if?")
        metric = next(t for t in brief["measured_trends"] if t["metric"] == "brightness_mean_luma")
        self.assertEqual(metric["sample_count"], 1)
        self.assertEqual(brief["palette_sample_count"], 1)
        self.assertFalse(any(t["metric"] == "views" for t in brief["measured_trends"]))

    def test_flat_region_annotations(self):
        record=visual(.3)
        note={"evidence_id": record["evidence_id"], "region":{"x":.1,"y":.1,"width":.2,"height":.3},
              "description":"A bright line and darker area"}
        self.assertEqual(build_brief([record],"Mind","Truth",[note])["supplied_visual_annotations"][0]["description"], note["description"])
        with self.assertRaises(ValueError):
            build_brief([record],"Mind","Truth",[dict(note,evidence_id="missing")])
        with self.assertRaises(ValueError):
            build_brief([record],"Mind","Truth",[dict(note,description="")])
        with self.assertRaises(ValueError):
            build_brief([record],"Mind","Truth",[dict(note,region={"x":.8,"y":.1,"width":.5,"height":.1})])

    def test_per_image_annotation_links_and_coverage(self):
        records=[visual(.2),visual(.7,digest="b"*64)]
        note={"image_sha256":"a"*64,"regions":[{"bbox":[.1,.1,.2,.3],"category":"lighting","literal_content":"Amber region beside a dark upper edge"}],"unknown":[]}
        brief=build_brief(records,"Mind","Truth",[note])
        self.assertEqual(brief["annotation_coverage"]["reviewed_image_count"],1)
        self.assertEqual(brief["annotation_coverage"]["expected_image_count"],2)
        self.assertEqual(brief["supplied_visual_annotations"][0]["evidence_ids"],[records[0]["evidence_id"]])
        self.assertFalse(brief["annotation_coverage"]["complete"])
        with self.assertRaises(ValueError):
            build_brief(records,"Mind","Truth",[dict(note,image_sha256="f"*64)])

    def test_corpus_expands_actual_per_image_records(self):
        rows=[]
        for val,hashval in ((.2,"a"*64),(.6,"b"*64)):
            record=visual(val,digest=hashval)
            rows.append({"image":"ref.png","image_analysis":{k:record[k] for k in ("source","observations","limitations")}})
        corpus=make_evidence("folder",{"name":"references"},{"rows":rows},["sample only"])
        brief=build_brief([corpus],"Mind","Truth")
        self.assertEqual(brief["evidence_count"],2)
        self.assertEqual(brief["palette_sample_count"],2)

    def test_normalized_corpus_notes_and_pattern_adaptation(self):
        from ret.annotations import validate_annotations
        rows=[]
        for idx,(val,hx) in enumerate(((.2,"#203060"),(.7,"#993300"),(.4,"#33AACC"))):
            record=visual(val,hx,digest=str(idx)*64)
            obs=dict(record["observations"])
            obs["grid_regions"]=[{"row":r,"column":c,"bounds_normalized":[c/3,r/3,(c+1)/3,(r+1)/3],
                                  "mean_luma":val,"mean_edge_strength":.1+(.4 if c==idx else 0)}
                                 for r in range(3) for c in range(3)]
            rows.append({"image":"ref.png","image_analysis":{"source":record["source"],"observations":obs,"limitations":record["limitations"]}})
        corpus=make_evidence("corpus",{"name":"references"},{"rows":rows,"row_count":len(rows)},["sample only"])
        raw_notes=[{"image_sha256":str(idx)*64,"regions":[{"bbox":[.7,.15,.2,.6],"category":"subject","literal_content":"Bust occupies right side"},
                   {"bbox":[.1,.2,.3,.3],"category":"effects","literal_content":"Soft blurred background with amber glow"}],"unknown":[]}
                   for idx in range(3)]
        checked=validate_annotations([corpus],raw_notes)
        brief=build_brief([corpus],"Mind","Truth",checked["annotations"])
        self.assertEqual(len(brief["pattern_groups"]),3)
        self.assertTrue(brief["annotation_coverage"]["complete"])
        self.assertEqual(brief["pattern_groups"][0]["annotation_layout"]["subject"]["horizontal_region"],"right")
        self.assertEqual(brief["pattern_groups"][0]["optical_literal_tag_images"]["softness"],1)
        self.assertEqual(len(set(c["reference_adaptation"]["group_id"] for c in brief["concepts"])),3)
        self.assertTrue(make_evidence("brief",{"name":"test"},brief,["test"])["evidence_id"])

    def test_empty_evidence_is_explicit(self):
        b=build_brief([],"Mind","Truth")
        self.assertEqual(b["measured_trends"],[])
        self.assertTrue(any("No reference evidence supplied" in s for s in b["limitations"]))
        with self.assertRaises(ValueError):
            build_brief([],"","Truth")
        with self.assertRaises(ValueError):
            build_brief([{}],"Mind","Truth")


    def test_v2_retrieval_uses_actual_topic_regions_and_distinct_mechanisms(self):
        records = [visual(.2 + i*.1, digest=chr(97+i)*64) for i in range(5)]
        notes = [
            {"image_sha256": "a"*64, "regions": [
                {"bbox":[.1,.1,.7,.8],"category":"subject","literal_content":"A hand closes a notification-filled phone at the desk to overcome distraction",
                 "tags":["phone-user","hand-action","notification-badges"]}], "unknown":[]},
            {"image_sha256": "b"*64, "regions": [
                {"bbox":[0,0,1,1],"category":"composition","literal_content":"Split screen comparison between two visual states",
                 "tags":["split-screen","comparison"]}], "unknown":[]},
            {"image_sha256": "c"*64, "regions": [
                {"bbox":[.3,.2,.4,.6],"category":"graphics","literal_content":"Tiny person inside huge labyrinth with a visible path",
                 "tags":["tiny-figure","maze","perspective-depth"]}], "unknown":[]},
            {"image_sha256": "d"*64, "regions": [
                {"bbox":[.2,.3,.6,.6],"category":"subject","literal_content":"Optical lens focuses scattered light into a single beam of attention",
                 "tags":["lens","light-rays","macro-object"]}], "unknown":[]},
            {"image_sha256": "e"*64, "regions": [
                {"bbox":[0,0,1,1],"category":"background","literal_content":"Dense busy crowd on a black background",
                 "tags":["crowd","dark-background"]}], "unknown":[]},
        ]
        brief = build_brief(records,"How to overcome distractions and stay disciplined","PROTECT YOUR ATTENTION",notes)
        self.assertEqual(brief["style_retrieval"]["theme"],"attention")
        self.assertEqual(brief["style_retrieval"]["annotated_images_available_for_retrieval"],5)
        self.assertEqual(len(brief["concepts"]),3)
        directions = brief["creative_directions"]
        self.assertGreaterEqual(len(directions),3)
        self.assertEqual(len({d["direction_id"] for d in directions}),len(directions))
        self.assertEqual(len({d["art_direction"]["story_event"] for d in directions}),len(directions))
        ids = {r["evidence_id"] for r in records}
        for direction in directions:
            self.assertLessEqual(len(direction["reference_hits"]),4)
            for hit in direction["reference_hits"]:
                self.assertIn(hit["evidence_id"],ids)
                self.assertIn(hit["image_sha256"],{r["source"]["sha256"] for r in records})
                self.assertLessEqual(len(hit["matched_regions"]),2)
                if hit["image_sha256"] == "b"*64:
                    self.assertNotIn("screen",hit["related_topic_terms"])
            self.assertIn("anti_generic",direction["art_direction"])
        doc = next(d for d in directions if d["direction_id"]=="documentary-action")
        self.assertEqual(doc["reference_hits"][0]["image_sha256"],"a"*64)
        self.assertIn("distraction",doc["reference_hits"][0]["direct_topic_terms"])
        self.assertNotIn("minimal-symbol",{d["direction_id"] for d in directions})
        self.assertTrue(all(d["reference_hits"] for d in directions))

    def test_v2_retrieval_changes_topic_and_marks_unmatched(self):
        record=visual(.2)
        note={"image_sha256":"a"*64,"regions":[{"category":"subject","bbox":[0,0,1,1],
              "literal_content":"A gold hourglass standing next to a luminous optical lens",
              "tags":["hourglass","lens","macro-object"]}],"unknown":[]}
        time_brief=build_brief([record],"Time and mortality","TIME RUNS OUT",[note])
        focus_brief=build_brief([record],"Attention and discipline","PROTECT YOUR ATTENTION",[note])
        t=next(d for d in time_brief["creative_directions"] if d["direction_id"]=="object-event")
        f=next(d for d in focus_brief["creative_directions"] if d["direction_id"]=="object-event")
        self.assertEqual(time_brief["style_retrieval"]["theme"],"time")
        self.assertEqual(focus_brief["style_retrieval"]["theme"],"attention")
        self.assertEqual(t["art_direction"]["scene_preset"],"hourglass")
        self.assertNotIn("scene_preset",f["art_direction"])
        self.assertNotEqual(t["art_direction"]["story_event"],f["art_direction"]["story_event"])
        fallback=build_brief([record],"Mystery","TRUTH")
        self.assertEqual(fallback["creative_directions"],[])
        self.assertTrue(all(c["reference_hits"]==[] and "no matched" in c["retrieval_status"]
                            for c in fallback["concepts"]))


    def test_v2_negated_object_does_not_count_as_positive_topic_hit(self):
        record = visual(.3)
        note = {"image_sha256":"a"*64,"regions":[
            {"category":"background","bbox":[0,0,1,1],
             "literal_content":"Pure white negative space field; no literal phone depicted.",
             "tags":["negative-space","no-phone"]}], "unknown":[]}
        b = build_brief([record],"Attention and distractions","FOCUS", [note])
        minimal = next(d for d in b["creative_directions"] if d["direction_id"]=="minimal-symbol")
        hit = minimal["reference_hits"][0]
        self.assertNotIn("phone",hit["related_topic_terms"])
        self.assertEqual(minimal["retrieval_status"],"visual mechanism only")
        self.assertIn("no literal phone",hit["matched_regions"][0]["literal_excerpt"])


if __name__=="__main__":
    unittest.main()
