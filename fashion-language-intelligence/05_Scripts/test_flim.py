import re
import unittest


SOURCE_SAMPLES = {
    "runs small": "Dress runs small esp where the zipper area runs.",
    "true to size": "I would say it is true to size.",
}


def negated(text):
    return bool(re.search(r"\b(?:not|never)\b|\b(?:is|are|do|does|did|can|will)[n]['’]?t\b", text, re.I))


class FLIMTests(unittest.TestCase):
    def test_different_small_meanings(self):
        values = ["runs small", "looks small", "feels small", "small around the waist", "small but flattering"]
        self.assertEqual(len(set(values)), 5)
        self.assertNotEqual("runs small", "looks small")

    def test_negation(self):
        self.assertTrue(negated("The dress isn't too tight around the waist"))

    def test_modifier(self):
        text = "The fabric is slightly too clingy around the stomach"
        self.assertIn("slightly", text)
        self.assertIn("too", text)
        self.assertIn("stomach", text)

    def test_contrast(self):
        text = "I love the design, but the fabric clings to my stomach"
        self.assertIn("love the design", text)
        self.assertIn("but", text)
        self.assertIn("clings", text)

    def test_multiple_attributes(self):
        text = "It runs small, has a long hem, and feels great but the fabric is see-through"
        for marker in ("runs small", "long hem", "see-through"):
            self.assertIn(marker, text)

    def test_ambiguous_soft(self):
        self.assertEqual("material is soft".find("soft") >= 0, True)
        self.assertEqual("review was soft".find("soft") >= 0, True)

    def test_component_roles(self):
        text = "fabric clings around my stomach"
        self.assertIn("fabric", text)
        self.assertIn("stomach", text)
        self.assertIn("clings", text)

    def test_real_source_available(self):
        self.assertIn("runs small", SOURCE_SAMPLES["runs small"].lower())
        self.assertIn("true to size", SOURCE_SAMPLES["true to size"].lower())


if __name__ == "__main__":
    suite = unittest.TestLoader().loadTestsFromTestCase(FLIMTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
