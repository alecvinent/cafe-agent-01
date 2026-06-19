import unittest
from unittest.mock import AsyncMock, patch

from app.agent.recommender import build_recommendation_context
from app.services.menu_service import get_all_menu_items


class TestRecommender(unittest.IsolatedAsyncioTestCase):
    async def test_get_all_menu_items_returns_list(self):
        with patch("app.services.menu_service.get_products") as mock_get:
            mock_get.return_value = [
                {"id": "1", "name": "Soup", "category": "soups", "price": 5.0},
                {"id": "2", "name": "Salad", "category": "salads", "price": 4.0},
            ]
            items = await get_all_menu_items()

        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["name"], "Soup")

    async def test_get_all_menu_items_filters_by_category(self):
        with patch("app.services.menu_service.get_products") as mock_get:
            mock_get.return_value = [
                {"id": "1", "name": "Soup", "category": "soups", "price": 5.0},
                {"id": "2", "name": "Salad", "category": "salads", "price": 4.0},
            ]
            items = await get_all_menu_items(category="soups")

        self.assertEqual(len(items), 2)
        mock_get.assert_called_once_with(category="soups", search=None)

    async def test_get_all_menu_items_filters_by_max_price(self):
        with patch("app.services.menu_service.get_products") as mock_get:
            mock_get.return_value = [
                {"id": "1", "name": "Soup", "category": "soups", "price": 5.0},
                {"id": "2", "name": "Steak", "category": "mains", "price": 15.0},
            ]
            items = await get_all_menu_items(max_price=10.0)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "Soup")

    async def test_build_recommendation_context_returns_items_and_offers(self):
        with (
            patch("app.agent.recommender.get_all_menu_items") as mock_items,
            patch("app.agent.recommender.get_offers_for_items") as mock_offers,
        ):
            mock_items.return_value = [
                {"_id": "1", "name": "Soup", "category": "soups", "price": 5.0, "tags": ["vegan"]},
            ]
            mock_offers.return_value = [
                {"productId": "1", "type": "oferta", "price": 4.0},
            ]
            result = await build_recommendation_context(dietary_prefs=["vegan"])

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["name"], "Soup")
        self.assertEqual(len(result["offers"]), 1)

    async def test_build_recommendation_context_filters_by_diet(self):
        with patch("app.agent.recommender.get_all_menu_items") as mock_items:
            mock_items.return_value = [
                {"_id": "1", "name": "Soup", "category": "soups", "price": 5.0, "tags": ["vegan"]},
                {"_id": "2", "name": "Steak", "category": "mains", "price": 15.0, "tags": ["meat"]},
            ]
            with patch("app.agent.recommender.get_offers_for_items", AsyncMock(return_value=[])):
                result = await build_recommendation_context(dietary_prefs=["vegan"])

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["name"], "Soup")

    async def test_build_recommendation_passes_budget_to_service(self):
        with patch("app.agent.recommender.get_all_menu_items") as mock_items:
            mock_items.return_value = [
                {"_id": "1", "name": "Soup", "category": "soups", "price": 5.0, "tags": []},
            ]
            with patch("app.agent.recommender.get_offers_for_items", AsyncMock(return_value=[])):
                result = await build_recommendation_context(budget_max=8.0)

        self.assertEqual(len(result["items"]), 1)
        mock_items.assert_called_once_with(max_price=8.0, category=None)
