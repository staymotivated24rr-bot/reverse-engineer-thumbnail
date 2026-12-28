import tempfile
import unittest
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timedelta,timezone

from PIL import Image, ImageDraw

from ret.batch_quality import review_batch
from ret.evidence import make_evidence
from ret.metrics import analyze_image, make_preview


class BatchQualityTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def candidate(self,i):
        path=self.root/f"art-{i}.jpg"
        im=Image.new("RGB",(1280,720),(10,15,25))
        d=ImageDraw.Draw(im)
        # Repeated declared text-left and smooth graphic-right geometry.
        d.rectangle((100,200,450,250),fill=(245,240,220))
        d.ellipse((800+i*5,220,1090+i*5,510),fill=(200,120+i*12,45))
        im.save(path,quality=94)
        sha=sha256(path.read_bytes()).hexdigest()
        bounds=[100,200,450,250]
        obs={"width":1280,"height":720,"format":"JPEG",
             "text":{"bounds":bounds},"all_text_layouts":[{"bounds":bounds}],
             "mobile_previews":[{"width":w,"height":round(720*w/1280),
                                 "text_bounds":[round(n*w/1280) for n in bounds]} for w in (320,160)],
             "asset_records":{}}
        record=make_evidence("render",{"output_sha256":sha},obs,[])
        a=make_preview(path,self.root/f"art-{i}-320.png",320)
        b=make_preview(path,self.root/f"art-{i}-160.png",160)
        return {"path":path,"preview_320":a,"preview_160":b,"creator_id":f"creator-{i}","render_record":record}

    def review(self,c,i,reviewer="independent-editor"):
        digest=lambda path:sha256(path.read_bytes()).hexdigest()
        # Synthetic claims exercise schema and disposition; these are not actual image-review proof.
        comments={
            "mobile_readability":f"Candidate {i} uses a distinct large cream rectangle readable at preview scale.",
            "english_text":f"Candidate {i} contains no non-English marks in this synthetic review fixture.",
            "story_and_title":f"Candidate {i} isolates a unique orange geometric object in an otherwise dark field.",
            "visual_hierarchy":f"Candidate {i} has separate text area and orange right focal area.",
            "material_and_detail":f"Candidate {i} intentionally uses a smooth circle shade variation and clear outline.",
            "originality":f"Candidate {i} contains locally made synthetic geometry without borrowed reference pixels.",
            "reference_fit":f"Candidate {i} has a deliberate sparse visual metaphor and contrasting palette.",
            "rights_and_identity":f"Candidate {i} fixture uses only locally generated geometry and no human subject.",
        }
        return {"candidate_sha256":digest(c["path"]),"preview_320_sha256":digest(c["preview_320"]),
                "preview_160_sha256":digest(c["preview_160"]),"reviewer_id":reviewer,
                "reviewed_at_utc":"2026-12-28T08:00:00Z",
                "checks":{k:{"status":"pass","observation":v} for k,v in comments.items()}}

    def reference(self):
        path=self.root/"reference.jpg"
        Image.new("RGB",(1280,720),(160,40,70)).save(path)
        data=analyze_image(path)
        return [make_evidence("inspect",data["source"],data["observations"],data["limitations"])]

    def batch_review(self,candidates,reviewer="batch-editor",risks=None):
        result={"candidate_sha256s":[sha256(c["path"].read_bytes()).hexdigest() for c in candidates],
                "reviewer_id":reviewer,"reviewed_at_utc":"2026-12-28T08:01:00Z",
                "checks":{
                    "concept_variety":{"status":"pass","observation":"These synthetic objects serve as deliberately distinct example concept declarations for testing."},
                    "composition_variety":{"status":"pass","observation":"The repeated layout is an intentionally controlled fixture for the mechanical alert."},
                    "material_variety":{"status":"pass","observation":"Color and smooth shape variations are sufficient for exercising declared review semantics."},
                }}
        if risks is not None:
            result["risk_resolutions"]={flag:{"candidate_sha256s":digests,"status":"accepted_intentional",
                "observation":f"The {flag} finding is expected in this controlled synthetic fixture, not an artistic quality assertion."}
                for flag,digests in risks.items()}
        return result

    def test_repeated_layout_and_low_detail_are_flags_not_aesthetic_scores(self):
        items=[self.candidate(i) for i in range(4)]
        report=review_batch(items,[])
        self.assertEqual(report["disposition"],"needs_review")
        self.assertEqual(report["decoded_candidate_count"],4)
        self.assertEqual(report["batch_metrics"]["low_detail_proxy_count"],4)
        self.assertIn("repeated_declared_text_alignment",report["batch_metrics"]["risk_flags"])
        self.assertIn("repeated_text_and_structure_layout",report["batch_metrics"]["risk_flags"])
        self.assertIn("frequent_low_detail_proxy",report["batch_metrics"]["risk_flags"])
        self.assertEqual(report["batch_metrics"]["dominant_declared_text_alignment"]["dominant"],"left")
        self.assertTrue(all(r["actual_preview_checks"]["160"]["status"]=="pass" for r in report["candidate_results"]))
        self.assertNotIn("score",report)

    def test_complete_observations_gate_even_if_deliberate_low_detail(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        refs=self.reference()
        initial=review_batch(items,refs)
        risk_map=initial["batch_metrics"]["risk_affected_candidate_sha256s"]
        report=review_batch(items,refs,reviews,self.batch_review(items,risks=risk_map))
        self.assertEqual(report["disposition"],"eligible_for_editorial_selection")
        self.assertEqual(report["candidate_results"][0]["visual_review"]["status"],"pass")
        self.assertEqual(report["batch_metrics"]["low_detail_proxy_count"],2)
        self.assertIn("does not prove", " ".join(report["limitations"]))

    def test_preview_content_wrong_even_when_dimensions_match(self):
        items=[self.candidate(i) for i in range(2)]
        wrong=self.root/"wrong.png"
        Image.new("RGB",(160,90),"black").save(wrong)
        items[1]["preview_160"]=wrong
        report=review_batch(items,[])
        self.assertEqual(report["disposition"],"blocked")
        self.assertEqual(report["candidate_results"][1]["actual_preview_checks"]["160"]["status"],"fail")

    def test_transparent_preview_not_replay(self):
        items=[self.candidate(i) for i in range(2)]
        hidden=self.root/"hidden.png"
        with Image.open(items[1]["preview_160"]) as src:
            rgba=src.convert("RGBA")
            rgba.putalpha(0)
            rgba.save(hidden)
        items[1]["preview_160"]=hidden
        report=review_batch(items,[])
        self.assertEqual(report["disposition"],"blocked")
        self.assertEqual(report["candidate_results"][1]["actual_preview_checks"]["160"]["status"],"fail")

    def test_stale_or_creator_review_cannot_pass(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        reviews[0]["preview_160_sha256"]="0"*64
        reviews[1]["reviewer_id"]=items[1]["creator_id"]
        report=review_batch(items,[],reviews,self.batch_review(items))
        self.assertEqual(report["disposition"],"blocked")
        self.assertEqual(report["candidate_results"][0]["visual_review"]["status"],"stale")
        self.assertEqual(report["candidate_results"][1]["visual_review"]["status"],"not_independent")

    def test_score_only_or_boilerplate_refused(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        reviews[0]["score"]=10
        with self.assertRaisesRegex(ValueError,"score"):
            review_batch(items,[],reviews)
        del reviews[0]["score"]
        reviews[0]["checks"]["mobile_readability"]={"status":"pass","observation":"Looks great"}
        with self.assertRaisesRegex(ValueError,"concrete observation"):
            review_batch(items,[],reviews)
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        reviews[1]["checks"]["story_and_title"]=reviews[0]["checks"]["story_and_title"]
        self.assertEqual(review_batch(items,[],reviews,self.batch_review(items))["disposition"],"blocked")

    def test_distinct_output_and_batch_binding(self):
        c=self.candidate(1)
        report=review_batch([c,c],[])
        self.assertEqual(report["disposition"],"blocked")
        self.assertEqual(report["distinct_candidate_count"],1)
        items=[self.candidate(i) for i in (2,3)]
        batch=self.batch_review(items)
        batch["candidate_sha256s"][0]="f"*64
        report=review_batch(items,[],[self.review(c,i) for i,c in enumerate(items)],batch)
        self.assertEqual(report["disposition"],"blocked")
        self.assertEqual(report["batch_visual_review"]["status"],"stale")

    def test_manual_fail_and_unknown(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        reviews[0]["checks"]["material_and_detail"]["status"]="unknown"
        self.assertEqual(review_batch(items,[],reviews,self.batch_review(items))["disposition"],"needs_review")
        reviews[0]["checks"]["material_and_detail"]["status"]="fail"
        self.assertEqual(review_batch(items,[],reviews,self.batch_review(items))["disposition"],"blocked")

    def test_reference_free_claims_cannot_clear_gate(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        initial=review_batch(items,[])
        batch=self.batch_review(items,risks=initial["batch_metrics"]["risk_affected_candidate_sha256s"])
        report=review_batch(items,[],reviews,batch)
        self.assertEqual(report["disposition"],"needs_review")
        self.assertEqual(report["reference_image_identity_count"],0)

    def test_measured_risks_need_specific_bound_resolutions(self):
        items=[self.candidate(i) for i in range(4)]
        refs=self.reference()
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        report=review_batch(items,refs,reviews,self.batch_review(items))
        self.assertEqual(report["disposition"],"needs_review")
        self.assertEqual(report["batch_visual_review"]["status"],"risks_unresolved")
        risk_map=report["batch_metrics"]["risk_affected_candidate_sha256s"]
        batch=self.batch_review(items,risks=risk_map)
        first=next(iter(risk_map))
        batch["risk_resolutions"][first]["candidate_sha256s"]=["a"*64]
        self.assertEqual(review_batch(items,refs,reviews,batch)["disposition"],"blocked")
        batch=self.batch_review(items,risks=risk_map)
        batch["risk_resolutions"][first]["status"]="needs_revision"
        self.assertEqual(review_batch(items,refs,reviews,batch)["disposition"],"blocked")

    def test_future_review_timestamp_refused(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        reviews[0]["reviewed_at_utc"]=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        with self.assertRaisesRegex(ValueError,"UTC"):
            review_batch(items,[],reviews)

    def test_noise_does_not_earn_artistic_pass(self):
        import numpy as np
        items=[self.candidate(i) for i in range(2)]
        noisy=self.root/"noise.jpg"
        rng=np.random.default_rng(22)
        Image.fromarray(rng.integers(0,256,(720,1280),dtype=np.uint8)).convert("RGB").save(noisy,quality=85)
        data=analyze_image(noisy)
        render=make_evidence("render",{"output_sha256":data["source"]["sha256"]},
            {"width":1280,"height":720,"format":"JPEG","text":None,"all_text_layouts":[],"asset_records":{}},[])
        items[0]={"path":noisy,"preview_320":make_preview(noisy,self.root/"noise-320.png",320),
                  "preview_160":make_preview(noisy,self.root/"noise-160.png",160),
                  "creator_id":"noise-fixture","render_record":render}
        report=review_batch(items,self.reference())
        self.assertFalse(report["candidate_results"][0]["measured_signals"]["low_detail_proxy_flag"])
        self.assertEqual(report["disposition"],"needs_review")

    def test_summary_only_reference_and_failed_corpus_cannot_clear_reference_fit(self):
        items=[self.candidate(i) for i in range(2)]
        reviews=[self.review(c,i) for i,c in enumerate(items)]
        fake=make_evidence("brief",{},{"sources":[{"source":{"sha256":"f"*64}}]},[])
        initial=review_batch(items,[fake])
        batch=self.batch_review(items,risks=initial["batch_metrics"]["risk_affected_candidate_sha256s"])
        result=review_batch(items,[fake],reviews,batch)
        self.assertEqual(result["reference_coverage"]["reference_image_identity_count"],0)
        self.assertEqual(result["disposition"],"needs_review")
        source=self.reference()[0]
        corpus=make_evidence("corpus",{},{"rows":[{"image_analysis":{"source":source["source"],
                    "observations":source["observations"]}}],"row_count":1,"failed_image_count":1,
                    "failures":[{"image":"missing.jpg","error":"missing"}]},[])
        result=review_batch(items,[corpus],reviews,batch)
        self.assertEqual(result["reference_coverage"]["reference_image_identity_count"],1)
        self.assertEqual(result["reference_coverage"]["reported_reference_failure_count"],1)
        self.assertEqual(result["disposition"],"needs_review")

    def test_optional_studio_binding_and_reused_direction(self):
        items=[self.candidate(i) for i in range(2)]
        refs=self.reference()
        result=review_batch(items,refs,require_studio=True)
        self.assertEqual(result["disposition"],"needs_review")
        self.assertTrue(all(c["studio_binding"]["status"]=="missing" for c in result["candidate_results"]))
        for item in items:
            previous=item["render_record"]
            obs=dict(previous["observations"])
            obs["topic"]="Focus"
            obs["studio_contract"]={"studio_plan_evidence_id":"1"*64,"direction_id":"single-path",
                    "reference_sha256s":[refs[0]["source"]["sha256"]]}
            item["render_record"]=make_evidence("render",previous["source"],obs,[])
        result=review_batch(items,refs,require_studio=True)
        self.assertTrue(all(c["studio_binding"]["status"]=="declared_valid" for c in result["candidate_results"]))
        self.assertIn("reused_studio_direction",result["batch_metrics"]["risk_flags"])
        self.assertEqual(len(result["batch_metrics"]["risk_affected_candidate_sha256s"]["reused_studio_direction"]),2)
        # Bad studio reference identity must not be silently accepted.
        previous=items[0]["render_record"]
        obs=dict(previous["observations"])
        obs["studio_contract"]=dict(obs["studio_contract"],reference_sha256s=["f"*64])
        items[0]["render_record"]=make_evidence("render",previous["source"],obs,[])
        result=review_batch(items,refs,require_studio=True)
        self.assertEqual(result["disposition"],"blocked")
        self.assertEqual(result["candidate_results"][0]["studio_binding"]["status"],"invalid")

    def test_direct_relative_traversal_is_denied_before_read(self):
        items=[self.candidate(i) for i in range(2)]
        items[0]["path"]=self.root/"unused"/".."/items[0]["path"].name
        result=review_batch(items,self.reference())
        self.assertEqual(result["disposition"],"blocked")
        self.assertEqual(result["decoded_candidate_count"],1)
        items=[self.candidate(i) for i in (3,4)]
        items[0]["preview_160"]=self.root/"unused"/".."/items[0]["preview_160"].name
        result=review_batch(items,self.reference())
        self.assertEqual(result["disposition"],"blocked")
        self.assertEqual(result["candidate_results"][0]["actual_preview_checks"]["160"]["status"],"fail")
