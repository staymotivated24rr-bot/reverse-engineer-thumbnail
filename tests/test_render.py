import tempfile
import unittest
from pathlib import Path
from hashlib import sha256

from PIL import Image
from ret.brief import build_brief
from ret.render import render_thumbnail
from ret.evidence import make_evidence


class RenderTests(unittest.TestCase):
    def test_three_distinct_real_jpg_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            brief=build_brief([],"Aristotle","Who are you?")
            digests=set()
            for variant in range(3):
                path=root/f"variant{variant}.jpg"
                result=render_thumbnail(path,"Aristotle","Who are you?",brief,variant=variant)
                with Image.open(path) as im:
                    self.assertEqual(im.size,(1280,720))
                    self.assertEqual(im.format,"JPEG")
                self.assertEqual(result["composition_recipe"]["source"], "original nonhuman geometry")
                self.assertTrue(make_evidence("render", {"filename":path.name}, result, ["manual preview needed"])["evidence_id"])
                self.assertEqual([p["width"] for p in result["mobile_previews"]],[320,160])
                self.assertTrue(all(p["manual_check_required"] for p in result["mobile_previews"]))
                digests.add(sha256(path.read_bytes()).hexdigest())
                with self.assertRaises(FileExistsError):
                    render_thumbnail(path,"Aristotle","Who are you?",brief,variant=variant)
            self.assertEqual(len(digests),3)

    def test_explicit_licensed_asset_and_palette(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            asset=root/"subject.png"
            Image.new("RGBA",(400,800),(185,110,30,255)).save(asset)
            output=root/"render.jpg"
            brief=build_brief([],"Ethics","What is virtue?")
            brief["palette_summary"]=[{"hex":"#9933FF","mean_image_share":1}]
            result=render_thumbnail(output,"Ethics","What is virtue?",brief,subject=asset)
            self.assertEqual(result["asset_records"]["subject"]["filename"],"subject.png")
            self.assertTrue(result["palette"]["uses_reference_palette_statistics"])
            self.assertEqual(result["composition_recipe"]["source"],"independently supplied asset")

    def test_native_4k_and_family_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            brief=build_brief([],"Ethics","Truth")
            brief["pattern_groups"]=[{"group_id":"family-a","palette_summary":[{"hex":"#18AACC"}],
                "annotation_layout":{"subject":{"horizontal_region":"right","median_size":[.4,.6],"image_count":4},
                    "text":{"median_center":[.2,.2],"image_count":4}},
                "annotation_image_count":4,"optical_literal_tag_images":{"softness":3,"glow":2},
                "feature_summary":{"contrast_luma_stddev":{"median":.4},"saturation_hsv_mean":{"median":.8}}}]
            result=render_thumbnail(root/"result.jpg","Ethics","Truth",brief,width=3840)
            with Image.open(root/"result.jpg") as im:
                self.assertEqual(im.size,(3840,2160))
            self.assertEqual(result["palette"]["source_group_id"],"family-a")
            self.assertEqual(result["composition_recipe"]["hero_placement"],"right")
            self.assertGreater(result["composition_recipe"]["lighting"]["background_blur_radius"],7)
            self.assertLess(result["composition_recipe"]["text_rect"][1],400)
            self.assertLessEqual(result["text"]["bounds"][2],3840)
            self.assertTrue(make_evidence("render",{"name":"test"},result,["test"])["evidence_id"])

    def test_reject_non_latin_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"output.jpg"
            with self.assertRaisesRegex(ValueError,"English|Latin"):
                render_thumbnail(p,"Philosophy","\u0938\u091a\u094d\u091a\u093e\u0908",build_brief([],"Philosophy","Truth"))
            self.assertFalse(p.exists())

    def test_reject_exact_reference_reuse_and_bad_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            asset=root/"reference.jpg"
            Image.new("RGB",(400,200),(50,40,100)).save(asset)
            brief=build_brief([],"Ethics","Truth")
            brief["sources"]=[{"source":{"sha256":sha256(asset.read_bytes()).hexdigest()}}]
            with self.assertRaises(ValueError):
                render_thumbnail(root/"result.jpg","Ethics","Truth",brief,subject=asset)
            with self.assertRaises(ValueError):
                render_thumbnail(root/"result.png","Ethics","Truth",brief)
            self.assertFalse((root/"result.jpg").exists())

if __name__=="__main__":
    unittest.main()
