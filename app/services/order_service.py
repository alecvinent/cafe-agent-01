from httpx import HTTPStatusError, TimeoutException

from app.services.api_client import _get_client
from app.services.api_client import create_order as api_create
from app.services.api_client import get_orders as api_list


async def create_order(
    session_id: str,
    items: list,
    notes: str | None = None,
    applied_offer_id: str | None = None,
) -> dict:
    api_items = []
    for item in items:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        api_items.append(
            {
                "id": item["menu_item_id"],
                "name": item.get("name", ""),
                "quantity": item.get("quantity", 1),
                "price": item.get("unit_price", 0),
            }
        )

    result = await api_create(items=api_items, notes=notes)
    result["session_id"] = session_id
    if applied_offer_id:
        result["applied_offer_id"] = applied_offer_id
    return result


async def get_order_by_id(order_id: str) -> dict | None:
    orders = await api_list(limit=200)
    for order in orders:
        if order.get("id") == order_id:
            return order
    return None


async def get_orders_by_session(session_id: str) -> list[dict]:
    orders = await api_list(limit=200)
    return [o for o in orders if o.get("session_id") == session_id]


async def update_order_status(order_id: str, status: str) -> dict | None:
    client = _get_client()
    try:
        resp = await client.put(f"/orders/{order_id}", json={"status": status})
        resp.raise_for_status()
        return resp.json()
    except (HTTPStatusError, TimeoutException):
        return None
