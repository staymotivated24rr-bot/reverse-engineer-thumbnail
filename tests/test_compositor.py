import hashlib
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from ret.compositor import render_recipe


class CompositorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.asset = self.root / "subject.png"
        Image.new("RGBA",(100,200),(100,180,250,180)).save(self.asset)
        self.digest = hashlib.sha256(self.asset.read_bytes()).hexdigest()
        self.recipe = {"topic":"Justice","title":"HIDDEN TRUTH","width":1280,"base":"#101328",
                       "layers":[{"type":"gradient","mode":"radial","start":"#7A4388","end":"#121024"},
                                 {"type":"glow","bbox":[.36,.02,.6,.95],"color":"#619CDEBB"},
                                 {"type":"image","path":"subject.png","role":"subject","bbox":[.55,.05,.4,.9],
                                  "rights":{"source":"synthetic fixture","license":"test-only"}},
                                 {"type":"text","text":"HIDDEN TRUTH","bbox":[.08,.18,.42,.62],"size":.14,"min_size":.04,
                                  "color":"#F8EACF"},
                                 {"type":"vignette","opacity":.3}]}
    def tearDown(self):
        self.tmp.cleanup()
    def test_composite(self):
        output=self.root/"one.jpg"
        record=render_recipe(self.recipe,self.root,output,{"sources":[]})
        with Image.open(output) as im: self.assertEqual(im.size,(1280,720))
        self.assertEqual(record["asset_records"]["subject-2"]["sha256"],self.digest)
        self.assertEqual(record["text_layout"]["text"],"HIDDEN TRUTH")
        with self.assertRaises(ValueError):render_recipe(self.recipe,self.root,output,{"sources":[]})
    def test_reference_reuse(self):
        output=self.root/"one.jpg"
        with self.assertRaises(ValueError):
            render_recipe(self.recipe,self.root,output,{"sources":[{"source":{"sha256":self.digest}}]})
        self.assertFalse(output.exists())
    def test_traversal_and_rights(self):
        self.recipe["layers"][2]["path"]="../subject.png"
        with self.assertRaises(ValueError):render_recipe(self.recipe,self.root,self.root/"bad.jpg",{"sources":[]})
        self.recipe["layers"][2]["path"]="subject.png"
        del self.recipe["layers"][2]["rights"]
        with self.assertRaises(ValueError):render_recipe(self.recipe,self.root,self.root/"bad.jpg",{"sources":[]})
    def test_high_resolution(self):
        self.recipe["width"]=3840
        self.recipe["layers"]=[{"type":"gradient","start":"#1E2356","end":"#000011"},
                               {"type":"text","text":"HIDDEN TRUTH","bbox":[.1,.2,.8,.5],"align":"center","size":.15}]
        output=self.root/"large.jpg"
        result=render_recipe(self.recipe,self.root,output,{"sources":[]})
        self.assertEqual((result["width"],result["height"]),(3840,2160))
        with Image.open(output) as im:self.assertEqual(im.size,(3840,2160))
