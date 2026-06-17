import unittest

from app.agent.intent_classifier import (
    classify_intent,
    extract_budget,
    extract_dietary_prefs,
    extract_tags,
)


class TestIntentClassifier(unittest.TestCase):
    def test_classify_browse(self):
        self.assertEqual(classify_intent("What do you have?"), "browse")
        self.assertEqual(classify_intent("Show me the menu"), "browse")

    def test_classify_recommend(self):
        self.assertEqual(classify_intent("What's good?"), "recommend")
        self.assertEqual(classify_intent("I feel like soup"), "recommend")

    def test_classify_order(self):
        self.assertEqual(classify_intent("I'll take a coffee"), "order")
        self.assertEqual(classify_intent("Can I get a croissant"), "order")

    def test_classify_inquire(self):
        self.assertEqual(classify_intent("Where's my order?"), "inquire")
        self.assertEqual(classify_intent("How long will it take"), "inquire")

    def test_extract_vegan(self):
        self.assertIn("vegan", extract_dietary_prefs("I'm vegan"))

    def test_extract_gluten_free(self):
        self.assertIn("gluten-free", extract_dietary_prefs("gluten free options"))

    def test_extract_budget(self):
        self.assertEqual(extract_budget("under $10"), 10.0)

    def test_extract_tags_spicy(self):
        self.assertIn("spicy", extract_tags("I want something spicy"))
