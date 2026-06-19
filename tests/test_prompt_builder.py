import json
import unittest

from app.agent.prompt_builder import build_prompt, parse_llm_response
from app.models.conversation import Context


class TestPromptBuilder(unittest.TestCase):
    def test_build_prompt_includes_context(self):
        context = Context(intent="browse")
        data = {"daily_menu": [{"name": "Coffee", "price": 3.0}], "offers": []}
        prompt = build_prompt(context, "What do you have?", data)

        self.assertIn("Coffee", prompt)
        self.assertIn("3.0", prompt)
        self.assertIn("What do you have?", prompt)
        self.assertIn("browse", prompt)

    def test_build_prompt_includes_offers(self):
        context = Context(intent="order")
        data = {
            "daily_menu": [{"name": "Coffee", "price": 3.0}],
            "offers": [{"title": "Happy Hour", "discount_percent": 10}],
        }
        prompt = build_prompt(context, "I'll take a coffee", data)

        self.assertIn("Happy Hour", prompt)
        self.assertIn("10", prompt)

    def test_build_prompt_includes_rules(self):
        context = Context(intent="recommend")
        data = {"daily_menu": [], "offers": []}
        prompt = build_prompt(context, "What's good?", data)

        self.assertIn("Only suggest items from today", prompt)
        self.assertIn("Never invent menu items", prompt)

    def test_parse_llm_response_extracts_reply(self):
        raw = '{"reply": "Here is your coffee!", "actions": []}'
        reply, actions = parse_llm_response(raw)

        self.assertEqual(reply, "Here is your coffee!")
        self.assertEqual(actions, [])

    def test_parse_llm_response_extracts_actions(self):
        raw = json.dumps(
            {
                "reply": "Adding to your order.",
                "actions": [
                    {"type": "add_item", "menu_item_id": "abc", "quantity": 1},
                ],
            }
        )
        reply, actions = parse_llm_response(raw)

        self.assertEqual(reply, "Adding to your order.")
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["type"], "add_item")
        self.assertEqual(actions[0]["menu_item_id"], "abc")

    def test_parse_llm_response_handles_malformed_json(self):
        raw = "Sorry, I didn't understand that."
        reply, actions = parse_llm_response(raw)

        self.assertEqual(reply, raw)
        self.assertEqual(actions, [])

    def test_parse_llm_response_extracts_multiple_actions(self):
        raw = json.dumps(
            {
                "reply": "Order updated.",
                "actions": [
                    {"type": "add_item", "menu_item_id": "1", "quantity": 2},
                    {"type": "apply_offer", "offer_id": "offer-1"},
                ],
            }
        )
        reply, actions = parse_llm_response(raw)

        self.assertEqual(reply, "Order updated.")
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[1]["type"], "apply_offer")
