import unittest
from ret.evidence import make_evidence
from ret.semantics import summarize_tags

A="a"*64;B="b"*64
class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.parent=make_evidence("corpus",{}, {}, [])
        self.notes=[{"image_sha256":A,"regions":[{"category":"lighting","tags":["rim-light"]},{"category":"lighting","tags":["rim-light"]},{"category":"subject","tags":["bust"]}],"unknown":[]},
                    {"image_sha256":B,"regions":[{"category":"lighting","tags":["rim-light"]},{"category":"subject"}],"unknown":["font"]}]
        self.annotation=make_evidence("annotations",{},{"expected_image_count":3,"reviewed_image_count":2,"annotations":self.notes},[],[self.parent["evidence_id"]])
    def test_dedup_and_unknown(self):
        result=summarize_tags(self.annotation)
        first=result["tag_mentions"][0]
        self.assertEqual(first["mention_count"],2)
        self.assertAlmostEqual(first["share_of_all_eligible_lower_bound"],2/3)
        self.assertEqual(result["images_with_explicit_unknowns"],1)
    def test_group_binding(self):
        pattern=make_evidence("patterns",{},{"groups":[{"group_id":"family-01","member_sha256":[A]},{"group_id":"family-02","member_sha256":[B]}]},[],[self.parent["evidence_id"]])
        result=summarize_tags(self.annotation,pattern)
        self.assertEqual(len(result["tag_mentions"][0]["visual_families"]),2)
        other=make_evidence("patterns",{},{"groups":[]},[])
        with self.assertRaises(ValueError):summarize_tags(self.annotation,other)
    def test_wrong_operation(self):
        with self.assertRaises(ValueError):summarize_tags(self.parent)
