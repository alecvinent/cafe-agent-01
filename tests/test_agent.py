import os
import unittest

from app.agent.order_agent import chat, get_graph

_INTEGRATION = os.environ.get("TEST_INTEGRATION") == "1"


class TestAgentGraph(unittest.IsolatedAsyncioTestCase):
    async def test_graph_structure(self):
        graph = await get_graph()
        self.assertIsNotNone(graph)

    async def test_graph_node_names(self):
        graph = await get_graph()
        nodes = list(graph.nodes.keys())
        expected = [
            "load_conversation",
            "classify_intent",
            "fetch_data",
            "generate_response",
            "execute_actions",
            "persist_conversation",
        ]
        for name in expected:
            self.assertIn(name, nodes, f"Missing node: {name}")

    async def test_graph_edges(self):
        graph = await get_graph()
        edges = graph.builder.edges
        expected = [
            ("load_conversation", "classify_intent"),
            ("classify_intent", "fetch_data"),
            ("fetch_data", "generate_response"),
            ("generate_response", "execute_actions"),
            ("execute_actions", "persist_conversation"),
        ]
        for src, dst in expected:
            self.assertIn((src, dst), edges, f"Missing edge: {src} -> {dst}")

    @unittest.skipIf(not _INTEGRATION, "set TEST_INTEGRATION=1 to run")
    async def test_chat_returns_expected_keys(self):
        result = await chat(session_id="test-keys-1", message="What do you have?")
        self.assertIn("session_id", result)
        self.assertIn("reply", result)
        self.assertIn("actions", result)
        self.assertIn("context", result)

    @unittest.skipIf(not _INTEGRATION, "set TEST_INTEGRATION=1 to run")
    async def test_chat_reply_not_empty(self):
        result = await chat(session_id="test-reply-1", message="What's good?")
        self.assertTrue(len(result["reply"]) > 0)
