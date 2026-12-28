import tempfile, unittest
from pathlib import Path
from PIL import Image, ImageDraw
from ret.cinematic import grade_image, render_scene, light_ray, grain_layer, normal_scene
from ret.compositor import render_recipe
from ret.evidence import make_evidence

class CinematicTests(unittest.TestCase):
    def test_alpha_safe_grade_and_validation(self):
        im=Image.new("RGBA",(20,20),(130,80,55,0))
        d=ImageDraw.Draw(im); d.ellipse((2,2,18,18),fill=(130,80,55,177))
        out=grade_image(im,{"warmth":.5,"contrast":1.15,"saturation":1.2,"exposure":.2,"detail":.3})
        self.assertEqual(out.getchannel("A").tobytes(),im.getchannel("A").tobytes())
        self.assertNotEqual(out.convert("RGB").tobytes(),im.convert("RGB").tobytes())
        for invalid in ({"exposure":float("nan")},{"unknown":1},{"warmth":42}):
            with self.assertRaises(ValueError):grade_image(im,invalid)
    def test_native_original_scene_determinism_and_choice(self):
        spec={"preset":"hourglass","seed":17,"focal":[.72,.47],"detail":.88}
        im,settings=render_scene((320,180),spec)
        other,_=render_scene((320,180),spec)
        changed,_=render_scene((320,180),dict(spec,seed=18))
        cavern,_=render_scene((320,180),dict(spec,preset="cavern"))
        self.assertEqual(im.size,(320,180))
        self.assertEqual(im.tobytes(),other.tobytes())
        self.assertNotEqual(im.tobytes(),changed.tobytes())
        self.assertNotEqual(im.tobytes(),cavern.tobytes())
        self.assertEqual(settings["preset"],"hourglass")
        with self.assertRaises(ValueError): normal_scene({"preset":"person"})
        with self.assertRaises(ValueError): normal_scene({"preset":"prism","seed":-1})
        with self.assertRaises(ValueError): render_scene((9000,9000),spec)
    def test_original_optical_layers(self):
        ray=light_ray((320,180),{"angle":25,"spread":.18,"strength":.5,"source":[.1,.1]})
        grain=grain_layer((320,180),{"seed":4,"strength":.17})
        self.assertEqual(ray.size,(320,180))
        self.assertGreater(ray.getchannel("A").getextrema()[1],0)
        self.assertEqual(grain.tobytes(),grain_layer((320,180),{"seed":4,"strength":.17}).tobytes())
        with self.assertRaises(ValueError):light_ray((32,32),{"angle":999})
    def test_bespoke_compositor_v2_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp); asset=p/"subject.png"
            im=Image.new("RGBA",(180,220)); d=ImageDraw.Draw(im)
            d.ellipse((15,10,170,216),fill=(100,145,170,255));im.save(asset)
            recipe={"topic":"Time","title":"CHOOSE FOCUS","width":1280,"layers":[
                {"type":"scene","scene":{"preset":"hourglass","seed":79,"focal":[.72,.48]}},
                {"type":"light-ray","ray":{"source":[.85,.1],"angle":120,"strength":.4},"blend":"screen"},
                {"type":"image","path":"subject.png","role":"subject","bbox":[.54,.16,.35,.50],
                 "anchor":[1,.0],"grade":{"exposure":.1,"warmth":.45,"detail":.3},
                 "rim":{"opacity":.45,"color":"#F6BC73","spread":.01},
                 "shadow":{"opacity":.3,"offset":[.02,.02]},
                 "rights":{"source":"original ellipse test fixture","license":"test-only"}},
                {"type":"text","text":"CHOOSE","bbox":[.05,.14,.47,.22],"tracking":.08,
                 "shadow":{"color":"#000000","blur":.009,"offset":[.004,.008]}},
                {"type":"text","text":"FOCUS","bbox":[.07,.42,.45,.3],"tracking":.035,"color":"#F8D98D"},
                {"type":"grain","grain":{"seed":8,"strength":.08}}
            ]}
            out=p/"composite.jpg"
            record=render_recipe(recipe,p,out,{"sources":[]})
            with Image.open(out) as image:self.assertEqual(image.size,(1280,720))
            self.assertEqual(record["layers"][0]["scene"]["preset"],"hourglass")
            self.assertEqual(record["layers"][1]["blend"],"screen")
            a=record["asset_records"]["subject-2"]
            self.assertEqual(a["anchor"],[1.0,0.0])
            self.assertEqual(a["source_width"],180)
            self.assertTrue(a["upscaled_source"])
            self.assertEqual(a["grade"]["warmth"],.45)
            self.assertEqual(len(record["all_text_layouts"]),2)
            self.assertEqual(record["all_text_layouts"][0]["tracking"],.08)
            self.assertEqual(len(record["mobile_previews"][0]["all_text_bounds"]),2)
            self.assertTrue(make_evidence("render",{"filename":out.name},record,["test"])["evidence_id"])
            # Opaque photographs must not get a misleading rectangle-like rim.
            Image.new("RGB",(120,140),(130,80,70)).save(p/"opaque.jpg")
            recipe["layers"][2]["path"]="opaque.jpg"
            with self.assertRaisesRegex(ValueError,"transparent asset"):render_recipe(recipe,p,p/"bad.jpg",{"sources":[]})
            self.assertFalse((p/"bad.jpg").exists())

if __name__=="__main__":
    unittest.main()
