import unittest
from ret.text_rules import validate_english_caption
class TextRulesTests(unittest.TestCase):
    def test_english(self):
        self.assertEqual(validate_english_caption("WHAT IS REAL?"),"WHAT IS REAL?")
        self.assertEqual(validate_english_caption("Plato’s 3 Questions"),"Plato’s 3 Questions")
    def test_nonlatin(self):
        for value in ("सच्चाई क्या है?", "real सत्य", "真実", "12345"," ","REAL? १२३","REA\u202eL?"):
            with self.assertRaises(ValueError):validate_english_caption(value)
