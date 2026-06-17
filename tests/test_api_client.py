import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import HTTPStatusError, Request, Response

from app.services.api_client import (
    create_order,
    get_daily_menu,
    get_daily_menu_offers,
    get_product_by_id,
    get_products,
)


def _mock_response(status_code=200, json_data=None):
    resp = MagicMock(spec=Response)
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.raise_for_status = MagicMock()
    return resp


def _mock_async_client(get_return=None, post_return=None):
    client = AsyncMock()
    if get_return is not None:
        client.get.return_value = get_return
    if post_return is not None:
        client.post.return_value = post_return
    return client


class TestApiClient(unittest.IsolatedAsyncioTestCase):
    async def test_get_products_returns_list(self):
        json_data = {
            "products": [
                {"id": "1", "name": "Coffee", "price": 3.0},
                {"id": "2", "name": "Tea", "price": 2.5},
            ]
        }
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                get_return=_mock_response(json_data=json_data)
            )
            products = await get_products()

        self.assertEqual(len(products), 2)
        self.assertEqual(products[0]["name"], "Coffee")

    async def test_get_products_filters_by_category(self):
        with patch("app.services.api_client._get_client") as mock_factory:
            client = _mock_async_client(get_return=_mock_response(json_data={"products": []}))
            mock_factory.return_value = client
            await get_products(category="beverages")

        called_kwargs = client.get.call_args[1]
        self.assertEqual(called_kwargs["params"]["category"], "beverages")

    async def test_get_product_by_id_returns_item(self):
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                get_return=_mock_response(json_data={"id": "42", "name": "Espresso", "price": 2.0})
            )
            product = await get_product_by_id("42")

        self.assertEqual(product["name"], "Espresso")

    async def test_get_product_by_id_returns_none_on_404(self):
        with patch("app.services.api_client._get_client") as mock_factory:
            client = AsyncMock()
            resp = Response(404, request=Request("GET", "/products/999"))
            client.get.side_effect = HTTPStatusError(
                "Not found", request=resp.request, response=resp
            )
            mock_factory.return_value = client
            product = await get_product_by_id("999")

        self.assertIsNone(product)

    async def test_create_order_calls_api(self):
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                post_return=_mock_response(json_data={"id": "ord-1", "status": "pending"})
            )
            result = await create_order(
                items=[{"id": "1", "name": "Coffee", "quantity": 1, "price": 3.0}]
            )

        self.assertEqual(result["id"], "ord-1")

    async def test_get_daily_menu_returns_data(self):
        json_data = {
            "date": "2026-06-17",
            "items": [
                {"productId": "1", "type": "carta", "price": 5.0},
                {"productId": "2", "type": "oferta", "price": 4.0},
            ],
        }
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                get_return=_mock_response(json_data=json_data)
            )
            menu = await get_daily_menu("2026-06-17")

        self.assertEqual(menu["date"], "2026-06-17")
        self.assertEqual(len(menu["items"]), 2)

    async def test_get_daily_menu_offers_returns_only_oferta(self):
        json_data = {
            "items": [
                {"productId": "1", "type": "carta"},
                {"productId": "2", "type": "oferta"},
                {"productId": "3", "type": "carta"},
                {"productId": "4", "type": "oferta"},
            ],
        }
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                get_return=_mock_response(json_data=json_data)
            )
            offers = await get_daily_menu_offers()

        self.assertEqual(len(offers), 2)
        self.assertTrue(all(o["type"] == "oferta" for o in offers))

    async def test_get_daily_menu_offers_returns_empty_on_404(self):
        with patch("app.services.api_client._get_client") as mock_factory:
            mock_factory.return_value = _mock_async_client(
                get_return=_mock_response(status_code=404)
            )
            offers = await get_daily_menu_offers()

        self.assertEqual(offers, [])
