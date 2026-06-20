import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from app.agent.graph import AgentState, build_graph


def _initial_state() -> AgentState:
    return {
        "session_id": "test-pipeline",
        "message": "hello",
        "conversation": {},
        "context": {},
        "data": {},
        "raw_response": "",
        "reply": "",
        "actions": [],
    }


async def _run(initial: AgentState, message: str, db_return=None):
    """Run the graph with all service calls patched. Returns (final_state, mock_db)."""
    with ExitStack() as stack:
        mock_db = AsyncMock()
        mock_db.conversations.find_one.return_value = db_return
        stack.enter_context(patch("app.agent.graph.get_db", return_value=mock_db))
        stack.enter_context(patch("app.agent.graph.get_daily_menu_items", return_value=([], None)))
        stack.enter_context(patch("app.agent.graph.get_active_offers", return_value=[]))
        stack.enter_context(patch("app.agent.graph.get_orders_by_session", return_value=[]))
        stack.enter_context(patch("app.agent.recommender.get_all_menu_items"))
        stack.enter_context(patch("app.agent.recommender.get_offers_for_items"))
        state = dict(initial)
        state["message"] = message
        result = await build_graph().ainvoke(state)
        return result, mock_db


class TestGraphPipeline(unittest.IsolatedAsyncioTestCase):
    async def test_load_conversation_creates_new(self):
        result, _ = await _run(_initial_state(), "hello")
        self.assertEqual(result["conversation"]["session_id"], "test-pipeline")
        msgs = result["conversation"]["messages"]
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[0]["content"], "hello")
        self.assertEqual(msgs[1]["role"], "agent")
        self.assertTrue(len(msgs[1]["content"]) > 0)

    async def test_load_conversation_loads_existing(self):
        existing = {
            "session_id": "test-pipeline",
            "messages": [{"role": "user", "content": "hi"}],
            "context": {
                "intent": "order",
                "dietary_prefs": [],
                "budget_max": None,
                "selected_items": [],
                "current_order_items": [],
                "applied_offer_id": None,
            },
        }
        result, _ = await _run(_initial_state(), "hello", db_return=existing)
        self.assertEqual(result["conversation"]["session_id"], "test-pipeline")
        msgs = result["conversation"]["messages"]
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[0]["content"], "hi")
        self.assertEqual(msgs[1]["role"], "user")
        self.assertEqual(msgs[1]["content"], "hello")
        self.assertEqual(msgs[2]["role"], "agent")

    async def test_classify_intent(self):
        cases = [
            ("Show me the menu", "browse"),
            ("What's good today?", "recommend"),
            ("I'll take a coffee", "order"),
            ("Where's my order?", "inquire"),
        ]
        for message, expected_intent in cases:
            with self.subTest(message=message):
                result, _ = await _run(_initial_state(), message)
                self.assertEqual(result["context"]["intent"], expected_intent)

    async def test_classify_intent_extracts_dietary_prefs(self):
        result, _ = await _run(_initial_state(), "Anything vegan?")
        self.assertIn("vegan", result["context"]["dietary_prefs"])

    async def test_classify_intent_extracts_budget(self):
        result, _ = await _run(_initial_state(), "Something under $8")
        self.assertEqual(result["context"]["budget_max"], 8.0)

    async def test_classify_intent_extracts_tags(self):
        result, _ = await _run(_initial_state(), "I want something spicy")
        self.assertIn("spicy", result["context"]["tag_prefs"])

    async def test_classify_intent_extracts_cold_tags(self):
        result, _ = await _run(_initial_state(), "show me cold drinks")
        self.assertIn("cold", result["context"]["tag_prefs"])

    async def test_generate_response_produces_reply(self):
        result, _ = await _run(_initial_state(), "What's good?")
        self.assertTrue(len(result["reply"]) > 0)
        self.assertIsInstance(result["reply"], str)

    async def test_full_pipeline_persists_conversation(self):
        result, mock_db = await _run(_initial_state(), "Hi")
        self.assertTrue(mock_db.conversations.replace_one.called)
        self.assertEqual(result["session_id"], "test-pipeline")
        self.assertNotEqual(result["reply"], "")
