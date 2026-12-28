import tempfile
import unittest
from pathlib import Path

from PIL import Image

from ret.evidence import make_evidence
from ret.metrics import analyze_image
from ret.patterns import discover_patterns
from ret.quality import review_candidate


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.image("candidate.jpg",(24,50,160))

    def image(self,name,color,size=(1280,720)):
        path=self.root/name
        Image.new("RGB",size,color).save(path)
        return path

    def inspect(self,path):
        actual=analyze_image(path)
        return make_evidence("inspect",actual["source"],actual["observations"],actual["limitations"])

    def status(self, report,check):
        return next(c["status"] for c in report["technical_checks"] if c["check"]==check)

    def render(self,path,text=(120,120,450,300),asset_records=None,**overrides):
        sha=analyze_image(path)["source"]["sha256"]
        data={"width":1280,"height":720,"format":"JPEG",
              "text":{"bounds":list(text)},
              "mobile_previews":[{"width":w,"height":round(720*w/1280),
                                  "text_bounds":[round(v*w/1280) for v in text]} for w in (320,160)],
              "asset_records":asset_records or {}}
        data.update(overrides)
        return make_evidence("render",{"output_sha256":sha},data,[])

    def test_healthy_technical_no_reference_no_overclaim(self):
        report=review_candidate(self.path,[])
        self.assertEqual(report["technical_failure_count"],0)
        self.assertEqual(self.status(report,"exact_reference_bytes"),"unknown")
        self.assertEqual(report["reference_fit"]["status"],"no usable family summaries")
        self.assertTrue(all(x["status"]=="unknown" for x in report["manual_checks"]))

    def test_4k_actual_dimensions_and_render_binding(self):
        path=self.image("high.jpg","blue",(3840,2160))
        actual=analyze_image(path)
        bounds=[300,300,1350,900]
        metadata={"width":3840,"height":2160,"format":"JPEG","text":{"bounds":bounds},
                  "mobile_previews":[{"width":w,"height":round(2160*w/3840),
                                      "text_bounds":[round(v*w/3840) for v in bounds]} for w in (320,160)],
                  "asset_records":{}}
        render=make_evidence("render",{"output_sha256":actual["source"]["sha256"]},metadata,[])
        report=review_candidate(path,[],render)
        self.assertEqual(report["technical_failure_count"],0)
        self.assertEqual(self.status(report,"decoded_dimensions"),"pass")
        self.assertEqual(self.status(report,"render_declared_preview_bounds"),"pass")
        self.assertEqual(self.status(report,"render_output_binding"),"pass")
        self.assertIn("do not prove native artwork",report["limitations"][-1])
        metadata["width"],metadata["height"]=1280,720
        mislabeled=make_evidence("render",{"output_sha256":actual["source"]["sha256"]},metadata,[])
        report=review_candidate(path,[],mislabeled)
        self.assertEqual(self.status(report,"render_output_binding"),"pass")
        self.assertEqual(self.status(report,"render_declared_format_dimensions"),"fail")

    def test_unsupported_1080p_even_when_aspect_correct(self):
        path=self.image("fullhd.jpg","black",(1920,1080))
        report=review_candidate(path,[])
        self.assertEqual(self.status(report,"decoded_dimensions"),"fail")
        self.assertEqual(self.status(report,"preview_geometry"),"pass")

    def test_4k_badge_zone_scaled(self):
        path=self.image("badge.jpg","blue",(3840,2160))
        actual=analyze_image(path)
        bounds=[3300,1960,3750,2100]
        metadata={"width":3840,"height":2160,"format":"JPEG","text":{"bounds":bounds},"asset_records":{}}
        render=make_evidence("render",{"output_sha256":actual["source"]["sha256"]},metadata,[])
        report=review_candidate(path,[],render)
        self.assertEqual(self.status(report,"declared_badge_clearance"),"fail")

    def test_wrong_actual_dimensions_format_and_preview(self):
        path=self.image("wrong.png","red",(300,300))
        report=review_candidate(path,[])
        self.assertEqual(self.status(report,"decoded_dimensions"),"fail")
        self.assertEqual(self.status(report,"decoded_format"),"fail")
        self.assertEqual(self.status(report,"preview_geometry"),"fail")

    def test_byte_budget_and_actual_decoded_format(self):
        import numpy as np
        rng=np.random.default_rng(7)
        path=self.root/"large.jpg"
        pixels=rng.integers(0,256,size=(720,1280,3),dtype=np.uint8)
        Image.fromarray(pixels).save(path,quality=100,subsampling=0)
        self.assertGreater(path.stat().st_size,2*1024*1024)
        report=review_candidate(path,[])
        self.assertEqual(self.status(report,"byte_size"),"fail")
        self.assertEqual(self.status(report,"decoded_format"),"pass")
        disguised=self.root/"disguised.jpg"
        Image.new("RGB",(1280,720),"white").save(disguised,format="PNG")
        report=review_candidate(disguised,[])
        self.assertEqual(self.status(report,"filename_extension"),"pass")
        self.assertEqual(self.status(report,"decoded_format"),"fail")

    def test_exact_reference_and_asset_reuse(self):
        ref=self.inspect(self.path)
        other=self.image("other.jpg","white")
        other_ref=self.inspect(other)
        assets={"subject":{"sha256":other_ref["source"]["sha256"]}}
        report=review_candidate(self.path,[ref,other_ref],self.render(self.path,asset_records=assets))
        self.assertEqual(self.status(report,"exact_reference_bytes"),"fail")
        self.assertEqual(self.status(report,"declared_asset_hash_reuse"),"fail")
        self.assertEqual(self.status(report,"render_output_binding"),"pass")

    def test_bad_text_bounds_badge_and_preview(self):
        record=self.render(self.path,text=(1100,650,1281,720))
        report=review_candidate(self.path,[],record)
        self.assertEqual(self.status(report,"declared_text_bounds"),"fail")
        record=self.render(self.path,text=(1100,650,1270,719),mobile_previews=[])
        report=review_candidate(self.path,[],record)
        self.assertEqual(self.status(report,"declared_badge_clearance"),"fail")
        self.assertEqual(self.status(report,"render_declared_preview_bounds"),"fail")

    def test_multilayer_text_second_layer_hits_badge(self):
        first=[120,120,450,300]
        second=[1100,650,1200,710]
        record=self.render(self.path,text=first,
                           all_text_layouts=[{"bounds":first},{"bounds":second}])
        result=review_candidate(self.path,[],record)
        self.assertEqual(self.status(result,"declared_text_bounds"),"pass")
        self.assertEqual(self.status(result,"declared_badge_clearance"),"fail")
        self.assertEqual(self.status(result,"render_declared_preview_bounds"),"pass")
        badge=next(c for c in result["technical_checks"] if c["check"]=="declared_badge_clearance")
        self.assertFalse(badge["layers"][0]["overlaps_badge_zone"])
        self.assertTrue(badge["layers"][1]["overlaps_badge_zone"])
        self.assertEqual(next(c for c in result["manual_checks"] if c["check"]=="english_only_visible_text")["status"],"unknown")

    def test_multilayer_malformed_or_out_of_frame(self):
        first=[120,120,450,300]
        record=self.render(self.path,text=first,all_text_layouts=[{"bounds":first},{"bounds":[5,5,1300,50]}])
        report=review_candidate(self.path,[],record)
        self.assertEqual(self.status(report,"declared_text_bounds"),"fail")
        self.assertEqual(self.status(report,"declared_badge_clearance"),"unknown")
        record=self.render(self.path,text=first,all_text_layouts=[{"bounds":[5,5,100,50]}])
        report=review_candidate(self.path,[],record)
        self.assertEqual(self.status(report,"declared_all_text_layouts"),"fail")
        record=self.render(self.path,text=first,all_text_layouts={"bounds":first})
        report=review_candidate(self.path,[],record)
        self.assertEqual(self.status(report,"declared_all_text_layouts"),"fail")

    def test_mismatched_render_hash_does_not_trust_geometry(self):
        other=self.image("other.jpg","white")
        report=review_candidate(self.path,[],self.render(other))
        self.assertEqual(self.status(report,"render_output_binding"),"fail")
        self.assertEqual(self.status(report,"declared_text_bounds"),"unknown")
        self.assertEqual(self.status(report,"declared_asset_hash_reuse"),"unknown")

    def test_digest_validation(self):
        record=self.inspect(self.path)
        record["observations"]["brightness_mean_luma"]=999
        with self.assertRaisesRegex(ValueError,"digest"):
            review_candidate(self.path,[record])
        render=self.render(self.path)
        render["observations"]["width"]=4
        with self.assertRaisesRegex(ValueError,"verified render"):
            review_candidate(self.path,[],render)

    def test_family_distance_and_population(self):
        refs=[]
        for i,color in enumerate(("red","blue","white",(220,0,0),(0,0,220))):
            refs.append(self.inspect(self.image(f"r{i}.jpg",color)))
        patterns=discover_patterns(refs,3)
        evidence=make_evidence("patterns",{},patterns,[],[r["evidence_id"] for r in refs])
        result=review_candidate(self.path,[evidence])
        self.assertEqual(result["reference_fit"]["status"],"insufficient family sample")
        self.assertEqual(len(result["reference_fit"]["families"]),3)
        self.assertEqual(result["known_reference_sha256"],sorted(r["source"]["sha256"] for r in refs))
        closest=result["reference_fit"]["families"][0]
        self.assertIn("absolute_difference_from_median",closest["global_tone_differences"]["brightness_mean_luma"])
        self.assertEqual(len(closest["grid_edge_cell_differences"]),9)
        self.assertNotIn("score",closest)

    def test_malformed_family_summary_is_reported(self):
        ref=self.inspect(self.path)
        patterns=discover_patterns([ref],3)
        patterns["groups"][0]["feature_summary"]["brightness_mean_luma"]["median"]=999
        report=review_candidate(self.path,[make_evidence("patterns",{},patterns,[])])
        self.assertEqual(report["reference_fit"]["status"],"no usable family summaries")
        self.assertEqual(len(report["reference_fit"]["failures"]),1)

    def test_corpus_and_brief_sources(self):
        inspected=analyze_image(self.path)
        corpus=make_evidence("corpus",{},{"rows":[{"image_analysis":inspected}]},[])
        groups=discover_patterns([corpus],3)["groups"]
        brief=make_evidence("brief",{},{"sources":[{"source":inspected["source"]}],"pattern_groups":groups},[])
        report=review_candidate(self.path,[corpus,brief])
        self.assertEqual(self.status(report,"exact_reference_bytes"),"fail")
        self.assertEqual(report["reference_fit"]["origin"]["kind"],"brief")
        self.assertEqual(report["reference_fit"]["closest_numeric_family"],groups[0]["group_id"])


if __name__=="__main__":
    unittest.main()
