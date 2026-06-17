from httpx import AsyncClient, HTTPStatusError

from app.config import settings

_client: AsyncClient | None = None


def _get_client() -> AsyncClient:
    global _client
    if _client is None:
        headers = {"Content-Type": "application/json"}
        if settings.cafe_api_test_secret:
            headers["x-test-secret"] = settings.cafe_api_test_secret
        _client = AsyncClient(
            base_url=settings.cafe_api_base_url,
            headers=headers,
            timeout=15,
        )
    return _client


async def get_products(
    category: str | None = None,
    search: str | None = None,
    page: int = 1,
    limit: int = 100,
) -> list[dict]:
    client = _get_client()
    params: dict = {"page": page, "limit": limit}
    if category:
        params["category"] = category
    if search:
        params["search"] = search

    resp = await client.get("/products", params=params)
    resp.raise_for_status()
    data = resp.json()
    return data.get("products", [])


async def get_product_by_id(product_id: str) -> dict | None:
    client = _get_client()
    try:
        resp = await client.get(f"/products/{product_id}")
        resp.raise_for_status()
        return resp.json()
    except HTTPStatusError as e:
        if e.response.status_code == 404:
            return None
        raise


async def get_daily_menu(date: str | None = None) -> dict | None:
    client = _get_client()
    params = {}
    if date:
        params["date"] = date
    resp = await client.get("/daily-menu", params=params)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


async def create_order(
    items: list[dict],
    customer_name: str | None = None,
    customer_phone: str | None = None,
    notes: str | None = None,
) -> dict:
    client = _get_client()
    payload = {"items": items}
    if customer_name:
        payload["customerName"] = customer_name
    if customer_phone:
        payload["customerPhone"] = customer_phone
    if notes:
        payload["notes"] = notes

    resp = await client.post("/orders", json=payload)
    resp.raise_for_status()
    return resp.json()


async def get_orders(page: int = 1, limit: int = 50) -> list[dict]:
    client = _get_client()
    resp = await client.get("/orders", params={"page": page, "limit": limit})
    resp.raise_for_status()
    return resp.json()


async def get_daily_menu_offers(date: str | None = None) -> list[dict]:
    menu = await get_daily_menu(date)
    if not menu:
        return []
    items = menu.get("items", []) if isinstance(menu, dict) else []
    return [item for item in items if item.get("type") == "oferta"]


async def close_client():
    global _client
    if _client:
        await _client.aclose()
        _client = None
